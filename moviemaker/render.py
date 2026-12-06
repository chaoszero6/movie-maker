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


def next_shot(plan: Plan, shot: Shot) -> Shot | None:
    shots = [s for _, s in plan.shots()]
    i = shots.index(shot)
    return shots[i + 1] if i + 1 < len(shots) else None


def ref2va_prompt(labels: list[str], text: str) -> str:
    names = " ".join(f"<Picture {i}> is {lbl}." for i, lbl in enumerate(labels, 1))
    return f"{names}\n{text}" if names else text


def clip_job(comfy: Comfy, *, mode: str, prompt: str, frames: int, size: tuple[int, int], first: Path | None,
             last: Path | None, refs: list[Path], p1: dict, p2: dict, render: dict, seed: int, seed2: int,
             previews: dict | None, out: Path, label: str, on_event: Callable[[str, dict], None],
             check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 7200
             ) -> tuple[Path, dict]:
    up_first = comfy.upload_image(first, subfolder) if first else None
    up_last = comfy.upload_image(last, subfolder) if last else None
    up_refs = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save, labels = workflows.h3(mode=mode, prompt=prompt, frames=frames, width=size[0], height=size[1],
                                       first=up_first, last=up_last, refs=up_refs, p1=p1, p2=p2, render=render,
                                       seed=seed, seed2=seed2, previews=previews, prefix=f"{subfolder}/clip")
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
