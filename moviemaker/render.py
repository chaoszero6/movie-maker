"""MiniMax H3 2-pass clip jobs."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

from . import workflows
from .comfy import Comfy
from .keyframes import GraphRefused
from .schema import Plan, Scene, Shot


def clip_mode(plan: Plan, scene: Scene, shot: Shot, policy: str) -> str:
    """The shot's mode: its own override, else the project policy; 'auto' is the hybrid rule
    (fl2va into the next shot's keyframe when the shot is continuous, i2va otherwise)."""
    mode = shot.overrides.mode or policy or "auto"
    if mode == "auto":
        idx = scene.shots.index(shot)
        return "fl2va" if shot.continuous_with_next and idx < len(scene.shots) - 1 else "i2va"
    if mode == "fl2va" and next_shot(plan, shot) is None:
        return "i2va"
    return mode


def shot_start(scene: Scene, shot: Shot, keyframe_mode: str) -> str:
    """How a shot begins: 'keyframe' (a painted first frame), 'continue' (from the previous clip's last frames) or
    'cut' (a new camera angle on the previous clip's last frame). With a keyframe for every shot, always 'keyframe';
    the first shot of a scene is always a keyframe."""
    if keyframe_mode != "scene" or scene.shots[0].id == shot.id:
        return "keyframe"
    return shot.start


def next_shot(plan: Plan, shot: Shot) -> Shot | None:
    shots = [s for _, s in plan.shots()]
    i = shots.index(shot)
    return shots[i + 1] if i + 1 < len(shots) else None


def video_cast_prompt(plan: Plan, shot: Shot, rev: int = 2, face_only: bool = False) -> str:
    """Who is in the shot (with a stable speaker id per person, in cast order) and where each starts, so the video
    model keeps ages, heights, voices, seats and held things from shot to shot. With face sheets (no body or outfit in the
    pictures) it also says what everyone wears, even someone without a blocking entry."""
    from .keyframes import _attire, blocking_text, face_sheet
    ids = [c.id for c in plan.characters]
    people = []
    for cid in shot.characters:
        c = plan.character(cid)
        if not c:
            continue
        bits = ", ".join(x for x in (f"{c.age}-year-old" if c.age is not None and not c.creature else "",
                                     f"{c.height_cm} cm" if c.height_cm else "", c.body) if x)
        voice = f"; voice: {c.voice}" if c.voice else ""
        people.append(f"{c.name} (S{ids.index(cid) + 1}){f', {bits}' if bits else ''}{voice}")
    if not people:
        return ""
    lines = ["Cast: " + ". ".join(people) + "."]
    starts = []
    for b in shot.blocking:
        c = plan.character(b.character)
        if not c:
            continue
        worn = _attire(c, b, rev, face_only)
        text = ", ".join(x for x in (blocking_text(b), f"wearing {worn}" if worn else "") if x)
        if text:
            starts.append(f"{c.name} {text}")
    placed = {b.character for b in shot.blocking}
    for cid in shot.characters:
        c = plan.character(cid)
        if face_sheet(c, face_only) and cid not in placed:
            starts.append(f"{c.name} wearing {_attire(c, None, rev, face_only)}")
    if starts:
        lines.append("At the start: " + "; ".join(starts) + ".")
    begin = {b.character: b for b in shot.blocking}
    ends = []
    for b in shot.blocking_end:          # only what changes: where each person must be in the last frame
        c = plan.character(b.character)
        a = begin.get(b.character)
        if not c or (a is not None and a.model_dump() == b.model_dump()):
            continue
        worn = _attire(c, b, rev) if b.attire.strip() else ""
        text = ", ".join(x for x in (blocking_text(b), f"wearing {worn}" if worn else "") if x)
        if text:
            ends.append(f"{c.name} {text}")
    if ends:
        lines.append("At the end: " + "; ".join(ends) + ".")
    return "\n".join(lines)


def voice_prompt(names: list[str], text: str) -> str:
    """Bind each voice sample to its speaker: <Audio N> carries the timbre, never its words."""
    if not names:
        return text
    lines = " ".join(f"<Audio {i}> is the voice of {n}: {n} speaks every line in this voice (its timbre only, "
                     f"not its words)." for i, n in enumerate(names, 1))
    return f"{lines}\n{text}"


def ref2va_prompt(labels: list[str], text: str) -> str:
    names = " ".join(f"<Picture {i}> is {lbl}." for i, lbl in enumerate(labels, 1))
    return f"{names}\n{text}" if names else text


def clip_job(comfy: Comfy, *, mode: str, prompt: str, frames: int, size: tuple[int, int], first: Path | None,
             last: Path | None, refs: list[Path], p1: dict, p2: dict, render: dict, seed: int, seed2: int,
             previews: dict | None, out: Path, label: str, on_event: Callable[[str, dict], None],
             check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 7200,
             tail: Path | None = None, mids: list[tuple[Path, int]] | None = None,
             audios: list[Path] | None = None) -> tuple[Path, dict]:
    up_audios = [comfy.upload_image(pth, subfolder) for pth in audios or []]
    up_mids = [(comfy.upload_image(pth, subfolder), i) for pth, i in mids or []]
    up_first = comfy.upload_image(first, subfolder) if first else None
    # LoadVideo only lists files in the input folder's root, so a tail clip is uploaded there (content-addressed)
    up_tail = comfy.upload_image(tail, "" if str(tail).lower().endswith(".mp4") else subfolder) if tail else None
    up_last = comfy.upload_image(last, subfolder) if last else None
    up_refs = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save, labels = workflows.h3(mode=mode, prompt=prompt, frames=frames, width=size[0], height=size[1],
                                       first=up_first, last=up_last, refs=up_refs, p1=p1, p2=p2, render=render,
                                       seed=seed, seed2=seed2, previews=previews, prefix=f"{subfolder}/clip",
                                       tail=up_tail, mids=up_mids, audios=up_audios)
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))

    def relay(kind: str, data: dict) -> None:
        if kind in ("preview", "progress") and str(data.get("node")) in labels:
            data = dict(data, pass_label=labels[str(data.get("node"))])
        on_event(kind, data)

    entry = comfy.run(graph, relay, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no video")
    path = comfy.download(files[0], out)
    return path, graph


def poster(video: Path, out: Path, at: str = "middle") -> Path | None:
    """A JPEG still of the clip (for the dashboard)."""
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "default=nw=1:nk=1", str(video)], capture_output=True, text=True,
                                   timeout=60).stdout.strip() or 0)
        t = dur / 2 if at == "middle" else 0
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale='min(640,iw)':-2", "-q:v", "4", str(out)], check=True, timeout=120)
        return out
    except (subprocess.SubprocessError, ValueError):
        return None


def patch_job(comfy: Comfy, *, clip: Path, a: int, b: int, prompt: str, keep: str, spec: dict, render: dict,
              previews: dict | None, out: Path, work: Path, label: str, on_event: Callable[[str, dict], None],
              check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 7200
              ) -> tuple[Path, dict]:
    """Regenerate frames a..b of `clip` and splice them in.

    The stretch is widened to a valid H3 length (5 + 17n frames, at least 22) and rendered as fl2va with the
    clip's own frames at both ends pinned, so it joins the untouched frames on either side."""
    from . import assemble as asm
    import math

    n = asm.probe(clip)["frames"]
    length = 5 + 17 * max(1, math.ceil((max(b - a + 1, 22) - 5) / 17))   # never shorter than the selection
    if length > n:
        raise RuntimeError(f"{label}: the stretch ({length} frames) is longer than the clip ({n}); reshoot the "
                           f"shot instead")
    b2 = a + length - 1
    if b2 > n - 1:
        a, b2 = n - length, n - 1
    work.mkdir(parents=True, exist_ok=True)
    first = asm.extract_frame(clip, a, work / f"{out.stem}-first.png")
    last = asm.extract_frame(clip, b2, work / f"{out.stem}-last.png")
    seg_out = work / f"{out.stem}-segment.mp4"
    segment, _ = clip_job(comfy, mode="fl2va", prompt=prompt, frames=length, size=spec["size"], first=first,
                          last=last, refs=[], p1=spec["p1"], p2=spec["p2"], render=render, seed=spec["seed"] + 101,
                          seed2=spec["seed2"] + 101, previews=previews, out=seg_out, label=label,
                          on_event=on_event, check_graph=check_graph, subfolder=subfolder, timeout=timeout)
    asm.splice(clip, a, b2, out, segment=segment, keep=keep)
    return out, {"a": a, "b": b2, "frames": length}
