#!/usr/bin/env python3
"""Render every clip of a story's movie.json through the generic MiniMax-H3 ref2va workflow.

Usage:
    python3 render_movie.py stories/<slug> [--comfy http://127.0.0.1:8188]
                            [--megapixels 0.4] [--steps 8] [--lock dual|guide-only|off]
                            [--ref-size match|max] [--turbo-lora NAME] [--turbo-strength 1.0]
                            [--unlock-lora NAME] [--unlock-strength 1.0]
                            [--from N | --clip N | --force] [--timeout 7200]
                            [--stitch | --stitch-only]

The argument is a story folder (or its movie.json). Outputs go into that folder:
clips/clip_NNN.mp4, frames/clip_NNN_last.png and, with --stitch, clips/film.mp4.

Flow per clip: upload reference images/audio -> build workflow from template ->
POST /prompt -> poll history -> download video -> ffmpeg exact last frame ->
frames/clip_NNN_last.png feeds the next clip. One film-wide seed (project.seed)
is used for every clip. Stdlib only (plus ffmpeg/ffprobe on PATH). Defaults for
--comfy, --megapixels, --steps, --lock, --ref-size, --turbo-lora, --unlock-lora and
--timeout come from .env (config.py). The unlock LoRA (node 7) is chained after the
turbo LoRA (node 6); either name left empty drops that loader.

Resume
------
A clip whose video already exists is skipped, so re-running after a crash
continues where it stopped. Once a clip is rendered, every later clip is
re-rendered too, because the anchor frame it starts from has changed.

    --from N    re-render clip N and everything after it
    --clip N    re-render only clip N (later clips keep their old anchors)
    --force     re-render everything

First-frame lock (--lock)
-------------------------
Clip N>=2 lists the previous clip's last frame as a "first_frame" reference.
As a plain ref2va reference that frame is only a soft hint, so the shot drifts.
The template therefore also wires it through MiniMaxH3AddGuide at frame 0, which
adds a keyframe latent that the model re-injects on every sampling step:

    dual        anchor stays in ref_images (text encoder + ref tokens see it, so
                the prompt's <Picture K> declaration is valid) AND is pinned as
                the frame-0 keyframe.  Default.
    guide-only  anchor is pinned as the frame-0 keyframe only; it is removed from
                ref_images and the prompt's <Picture K> mentions are rewritten.
    off         previous behaviour: anchor is just another reference image.

The locked frame 0 duplicates the previous clip's last frame, so --stitch drops
frame 0 (and 1/24 s of audio) from every anchored clip after the first.

Clean anchors (2026-11-28)
--------------------------
Each anchor used to be cut from the H.264 clip, so every hop added one round of
compression on top of the VAE round trip, and colour drifted towards orange over a
long chain (mazhai-murivu: blue mean 59 -> ~14 by clip 20). Two fixes, in this
script only (render_movie_2pass.py keeps using extract_last_frame unchanged):

    lossless last frame  the workflow gets two extra nodes (ImageFromBatch -1 ->
                         SaveImage) and frames/clip_NNN_last.png is the decoded
                         frame itself, never the mp4. ffmpeg stays as a fallback.
    colour match         before an anchor is uploaded, its LAB colour (a/b mean and
                         spread, L spread; brightness is left alone) is pulled
                         towards the first clip's last frame by --color-match
                         (VIDEO_COLOR_MATCH, default 0.5; 0 = off). The corrected copy
                         is frames/clip_NNN_last_cm.png; clip_NNN_last.png stays the
                         true last frame.
"""
import argparse
import json
import mimetypes
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import config
from check_plan import load

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "comfyui" / "minimax_h3_ref2va_generic.json"
FPS = 24
ANCHOR_NAME_RE = re.compile(r"clip_\d+_last\.png$")
# project.aspect_ratio -> ResolutionSelector option
ASPECT_LABELS = {
    "16:9": "16:9 (Widescreen)",
    "9:16": "9:16 (Portrait Widescreen)",
    "1:1": "1:1 (Square)",
    "4:3": "4:3 (Standard)",
    "3:4": "3:4 (Portrait Standard)",
}


# ---------------------------------------------------------------------------
# ComfyUI client (shared with make_plates.py)
# ---------------------------------------------------------------------------
def http_json(url, payload=None, timeout=120):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:  # e.g. a 400 from /prompt carrying node_errors
        body = exc.read().decode(errors="replace")[:2000]
        raise RuntimeError(f"{url} -> HTTP {exc.code}: {body}") from None


def upload_file(comfy, path: Path, name: str) -> str:
    """Upload a local image/audio file to ComfyUI's input dir as `name`; returns the served filename."""
    if not path.is_file():
        raise RuntimeError(f"input file not found: {path}")
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
        f"filename=\"{name}\"\r\nContent-Type: {mime}\r\n\r\n"
    ).encode() + path.read_bytes() + (
        f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue"
        f"\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(
        f"{comfy}/upload/image", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["name"]


def run_prompt(comfy, workflow, timeout=7200) -> dict:
    """Queue a workflow and wait for its history entry.

    Raises RuntimeError on a ComfyUI error, a server that stays unreachable, or a timeout.
    """
    pid = http_json(f"{comfy}/prompt", {"prompt": workflow})["prompt_id"]
    deadline = time.time() + timeout
    down_since = None
    while time.time() < deadline:
        try:
            hist = http_json(f"{comfy}/history/{pid}")
            down_since = None
        except OSError as exc:  # connection refused/reset: ComfyUI restarting or dead
            down_since = down_since or time.time()
            if time.time() - down_since > 60:
                raise RuntimeError(f"ComfyUI unreachable for 60s during the render: {exc}") from None
            time.sleep(2)
            continue
        entry = hist.get(pid)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error" or entry.get("node_errors"):
                raise RuntimeError(f"ComfyUI error: {json.dumps(entry)[:2000]}")
            if status.get("completed"):
                return entry
        time.sleep(2)
    raise RuntimeError(f"render did not finish within {timeout}s (prompt {pid})")


def fetch_output(comfy, desc: dict, dest: Path):
    """Download one ComfyUI output file to dest (via a .part file, so dest is never truncated)."""
    q = urllib.parse.urlencode({"filename": desc["filename"],
                                "subfolder": desc.get("subfolder", "") or "",
                                "type": desc.get("type", "output")})
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(f"{comfy}/view?{q}", timeout=3600) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


# ---------------------------------------------------------------------------
# Workflow
# ---------------------------------------------------------------------------
def anchor_index(clip: dict):
    """Index of the first_frame-role entry in reference_images, or None."""
    for i, r in enumerate(clip["inputs"]["reference_images"]):
        if r.get("role") == "first_frame":
            return i
    return None


def drop_anchor_picture(prompt: str, label: str) -> str:
    """guide-only: the anchor is no longer a <Picture>, so remove/reword its mentions."""
    tag = f"<{label}>"
    lines = [ln for ln in prompt.split("\n") if not ln.lstrip().startswith(tag + " (")]
    return "\n".join(lines).replace(tag, "the opening frame")


def build_workflow(template: dict, clip: dict, project: dict, steps: int,
                   uploaded_refs: list[str], lock: str = "dual",
                   ref_size: str = "match", anchor_name: str | None = None,
                   uploaded_audio: list[str] = (), lora: str = "",
                   lora_strength: float = 1.0, unlock_lora: str = "",
                   unlock_strength: float = 1.0, megapixels: float = 0.6) -> dict:
    wf = json.loads(json.dumps(template))  # deep copy
    wf.pop("_comment", None)
    refs = list(clip["inputs"]["reference_images"])
    names = list(uploaded_refs)
    prompt = clip["prompt"]
    use_lock = lock != "off" and anchor_name is not None

    ai = anchor_index(clip)
    if use_lock and lock == "guide-only" and ai is not None:
        if ai != len(refs) - 1:
            raise ValueError(f"{clip['clip_id']}: guide-only needs the anchor to be the last reference")
        prompt = drop_anchor_picture(prompt, refs[ai]["label"])
        del refs[ai], names[ai]

    if len(refs) > 9:
        raise ValueError(f"{clip['clip_id']}: {len(refs)} references, ref2va allows max 9")
    # Picture 1..N maps to ref_images.ref_image_0..N-1. The node reads that dict;
    # a bare ref_image_N input is rejected as an unexpected keyword.
    ref_images = {}
    for i in range(9):
        node_id = str(100 + i)
        key = f"ref_image_{i}"
        if i < len(refs):
            wf[node_id]["inputs"]["image"] = names[i]
            ref_images[key] = [node_id, 0]
        else:
            wf.pop(node_id, None)
    # V3 autogrow input: flat "ref_images.ref_image_N" keys; a nested dict is silently dropped (2026-11-22 fix).
    wf["10"]["inputs"].pop("ref_images", None)
    wf["10"]["inputs"].update({f"ref_images.{k}": v for k, v in ref_images.items()})
    wf["10"]["inputs"]["ref_image_size"] = ref_size
    wf["10"]["inputs"]["prompt"] = prompt
    wf["10"]["inputs"]["length"] = clip["duration_frames"]  # 17n+5

    # Audio 1..N maps to ref_audios.ref_audio_0..N-1 (voice timbre / music / ambience references).
    if len(uploaded_audio) > 3:
        raise ValueError(f"{clip['clip_id']}: {len(uploaded_audio)} reference audio files, ref2va allows max 3")
    if uploaded_audio:
        ref_audios = {}
        for i, name in enumerate(uploaded_audio):
            node_id = str(120 + i)
            wf[node_id] = {"class_type": "LoadAudio", "inputs": {"audio": name}}
            ref_audios[f"ref_audio_{i}"] = [node_id, 0]
        wf["10"]["inputs"]["ref_audios"] = ref_audios

    wf["5"]["inputs"]["aspect_ratio"] = ASPECT_LABELS[project.get("aspect_ratio", "16:9")]
    wf["5"]["inputs"]["megapixels"] = megapixels  # from .env, not from the plan

    if use_lock:
        wf["110"]["inputs"]["image"] = anchor_name  # frame-0 keyframe (AddGuide, node 11)
    else:
        wf.pop("110", None)
        wf.pop("11", None)
        wf["21"]["inputs"]["conditioning"] = ["10", 0]

    # LoRA chain on the DiT, ahead of the sigma shift: node 1 -> 6 (turbo) -> 7 (unlock) -> 20.
    # An empty name drops that loader and the next node reads whatever is still upstream.
    if lora:
        wf["6"]["inputs"]["lora_name"] = lora
        wf["6"]["inputs"]["strength_model"] = lora_strength
        upstream = "6"
    else:
        wf.pop("6", None)
        upstream = "1"
    if unlock_lora:
        wf["7"]["inputs"]["model"] = [upstream, 0]
        wf["7"]["inputs"]["lora_name"] = unlock_lora
        wf["7"]["inputs"]["strength_model"] = unlock_strength
        upstream = "7"
    else:
        wf.pop("7", None)
    wf["20"]["inputs"]["model"] = [upstream, 0]

    wf["22"]["inputs"]["noise_seed"] = int(project["seed"])
    wf["24"]["inputs"]["steps"] = steps
    wf["33"]["inputs"]["filename_prefix"] = f"movie/{clip['clip_id']}"
    return wf


def output_video(entry: dict, clip_id: str) -> dict:
    outs = entry.get("outputs", {})
    videos = [v for node_out in outs.values() for v in node_out.get("videos", [])]
    if not videos:  # older builds report gifs
        videos = [v for node_out in outs.values() for v in node_out.get("gifs", [])]
    if not videos:  # current SaveVideo reports the mp4 under images
        videos = [
            v for node_out in outs.values()
            for v in node_out.get("images", [])
            if str(v.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov"))
            or (v.get("metadata") or {}).get("kind") == "video"
        ]
    if not videos:
        raise RuntimeError(f"{clip_id}: no video in outputs: {json.dumps(outs)[:1000]}")
    return videos[0]


# ---------------------------------------------------------------------------
# ffmpeg
# ---------------------------------------------------------------------------
def ffmpeg(*args):
    res = subprocess.run(["ffmpeg", "-y", *args], capture_output=True, text=True)
    if res.returncode:
        raise SystemExit(f"ffmpeg failed (exit {res.returncode}):\n{res.stderr[-1500:]}")


def count_frames(video: Path) -> int:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(video)],
        check=True, capture_output=True, text=True)
    return int(res.stdout.strip().splitlines()[0])


def extract_last_frame(video: Path, frame_path: Path):
    """Write the exact final frame of `video` as a lossless PNG."""
    frame_path.parent.mkdir(parents=True, exist_ok=True)
    n = count_frames(video)
    ffmpeg("-i", str(video), "-vf", f"select=eq(n\\,{n - 1})",
           "-fps_mode", "passthrough", "-frames:v", "1", str(frame_path))


# ---------------------------------------------------------------------------
# Clean anchors (used by main() only; render_movie_2pass.py does not call these)
# ---------------------------------------------------------------------------
LAST_PICK_NODE, LAST_SAVE_NODE = "40", "41"


def add_last_frame_output(wf: dict, clip_id: str) -> dict:
    """Save the final decoded frame (VAEDecode node 30) as a lossless PNG next to the video."""
    wf[LAST_PICK_NODE] = {"class_type": "ImageFromBatch",
                          "inputs": {"image": ["30", 0], "batch_index": -1, "length": 1}}
    wf[LAST_SAVE_NODE] = {"class_type": "SaveImage",
                          "inputs": {"images": [LAST_PICK_NODE, 0],
                                     "filename_prefix": f"movie/{clip_id}_last"}}
    return wf


def output_last_frame(entry: dict) -> dict | None:
    images = (entry.get("outputs", {}).get(LAST_SAVE_NODE) or {}).get("images") or []
    return images[0] if images else None


def color_match(src: Path, ref: Path, dst: Path, strength: float) -> str:
    """Write src with its colour pulled towards ref (LAB: a/b mean+std, L std; L mean kept)."""
    import cv2  # lazy: only the single-pass render needs it
    import numpy as np
    s = cv2.imread(str(src), cv2.IMREAD_COLOR)
    r = cv2.imread(str(ref), cv2.IMREAD_COLOR)
    if s is None or r is None:
        raise RuntimeError(f"colour match: cannot read {src if s is None else ref}")
    sl = cv2.cvtColor(s, cv2.COLOR_BGR2LAB).astype(np.float32)
    rl = cv2.cvtColor(r, cv2.COLOR_BGR2LAB).astype(np.float32)
    out = sl.copy()
    notes = []
    # Shadows keep their own tint: a uniform a/b shift turns near-black areas blue.
    shade = np.clip(sl[..., 0] / 110.0, 0.0, 1.0)
    for ch, name, keep_mean in ((0, "L", True), (1, "a", False), (2, "b", False)):
        sm, ss = sl[..., ch].mean(), sl[..., ch].std() + 1e-6
        rm, rs = rl[..., ch].mean(), rl[..., ch].std() + 1e-6
        tm = sm if keep_mean else sm + strength * (rm - sm)
        ts = ss + strength * (rs - ss)
        if keep_mean:
            out[..., ch] = (sl[..., ch] - sm) * (ts / ss) + tm
        else:
            out[..., ch] = (sl[..., ch] - sm) * (ts / ss) + sm + (tm - sm) * shade
        notes.append(f"{name} {sm:.0f}/{ss:.0f}->{tm:.0f}/{ts:.0f}")
    res = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dst), res):
        raise RuntimeError(f"colour match: cannot write {dst}")
    return ", ".join(notes)


def stitch(clips: list[tuple[dict, Path]], out_path: Path, locked: bool):
    """Concatenate clips; when locked, drop the duplicated frame 0 (+ its audio) of anchored clips 2+."""
    inputs, chains, labels = [], [], []
    drop = 1 / FPS
    for k, (clip, mp4) in enumerate(clips):
        inputs += ["-i", str(mp4)]
        if locked and k > 0 and clip["inputs"].get("first_frame"):
            v = f"[{k}:v]trim=start_frame=1,setpts=PTS-STARTPTS[v{k}]"
            a = f"[{k}:a]atrim=start={drop:.6f},asetpts=PTS-STARTPTS[a{k}]"
        else:
            v = f"[{k}:v]setpts=PTS-STARTPTS[v{k}]"
            a = f"[{k}:a]asetpts=PTS-STARTPTS[a{k}]"
        chains += [v, a]
        labels.append(f"[v{k}][a{k}]")
    graph = ";".join(chains) + ";" + "".join(labels) + f"concat=n={len(clips)}:v=1:a=1[v][a]"
    ffmpeg(*inputs, "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out_path))


# ---------------------------------------------------------------------------
# Clip selection (shared with generate.py)
# ---------------------------------------------------------------------------
def add_selection_args(ap: argparse.ArgumentParser):
    ap.add_argument("--from", dest="start", type=int, metavar="N",
                    help="re-render clip N and every clip after it")
    ap.add_argument("--clip", type=int, metavar="N", help="re-render only clip N")
    ap.add_argument("--force", action="store_true", help="re-render every clip")


def check_selection(args, clips: list[dict]):
    for n in (args.start, args.clip):
        if n is not None and n not in {c["index"] for c in clips}:
            raise SystemExit(f"clip {n} is not in the plan (1..{len(clips)})")


def needs_render(clip: dict, video: Path, args, chain_changed: bool) -> bool:
    """chain_changed: an earlier clip was rendered in this run, so this clip's anchor is new."""
    n = clip["index"]
    if args.clip is not None:
        return n == args.clip
    return (args.force or chain_changed or not video.is_file()
            or (args.start is not None and n >= args.start))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("movie", type=Path, help="story folder (or its movie.json)")
    ap.add_argument("--comfy", default=config.get("COMFY_URL"))
    ap.add_argument("--out", type=Path, default=None, help="default: <story>/clips")
    ap.add_argument("--frames", type=Path, default=None,
                    help="where clip_NNN_last.png anchors are written/read (default: <story>/frames); "
                         "use a separate dir (and --out) per variant when A/B testing")
    ap.add_argument("--megapixels", type=float, default=config.get_float("VIDEO_RESOLUTION_MP"),
                    help="video resolution for the ResolutionSelector, in megapixels")
    ap.add_argument("--steps", type=int, default=config.get_int("VIDEO_STEPS"))
    ap.add_argument("--template", type=Path, default=TEMPLATE)
    ap.add_argument("--lock", choices=["dual", "guide-only", "off"], default=config.get("VIDEO_LOCK"),
                    help="first-frame lock mode (see module docstring)")
    ap.add_argument("--ref-size", choices=["match", "max"], default=config.get("VIDEO_REF_SIZE"),
                    help="ref image sizing; 'max' = better identity fidelity, slower")
    ap.add_argument("--turbo-lora", default=config.get("VIDEO_TURBO_LORA"), metavar="NAME",
                    help="turbo LoRA applied to the video model, as ComfyUI lists it; '' = none")
    ap.add_argument("--turbo-strength", type=float, default=config.get_float("VIDEO_TURBO_STRENGTH"))
    ap.add_argument("--unlock-lora", default=config.get("VIDEO_UNLOCK_LORA"), metavar="NAME",
                    help="second LoRA chained after the turbo LoRA; '' = none")
    ap.add_argument("--unlock-strength", type=float, default=config.get_float("VIDEO_UNLOCK_STRENGTH"))
    ap.add_argument("--color-match", type=float,
                    default=float(config.get("VIDEO_COLOR_MATCH") or 0.5), metavar="0..1",
                    help="pull each anchor's colour towards the first clip's last frame; 0 = off")
    ap.add_argument("--timeout", type=int, default=config.get_int("CLIP_TIMEOUT"),
                    help="seconds to wait for one clip")
    add_selection_args(ap)
    ap.add_argument("--stitch", action="store_true", help="concatenate clips into <out>/film.mp4 after rendering")
    ap.add_argument("--stitch-only", action="store_true", help="skip rendering; stitch existing clips")
    args = ap.parse_args()

    movie, story = load(args.movie)
    clips = sorted(movie["clips"], key=lambda c: c["index"])
    check_selection(args, clips)
    comfy = args.comfy.rstrip("/")
    out_dir = args.out or story / "clips"
    frames_dir = args.frames or story / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    def resolve(ref_path: str, role: str) -> Path:
        # Anchors are pipeline outputs: read them from --frames so variants don't collide.
        if role == "first_frame" and ANCHOR_NAME_RE.search(ref_path):
            return frames_dir / Path(ref_path).name
        p = Path(ref_path)
        return p if p.is_absolute() else story / p

    # Colour reference for anchors: the first clip's last frame (one hop, no inherited drift).
    color_ref = frames_dir / f"clip_{clips[0]['index']:03d}_last.png"

    def upload(ref_path: str, role: str = "") -> str:
        # Prefix with the story name: ComfyUI's input dir is shared by every story.
        name = f"{story.name}__" + re.sub(r"[^\w.-]+", "_", ref_path).strip("_")
        path = resolve(ref_path, role)
        if (role == "first_frame" and ANCHOR_NAME_RE.search(ref_path) and args.color_match > 0
                and color_ref.is_file() and path.resolve() != color_ref.resolve()):
            matched = path.with_name(path.stem + "_cm.png")
            note = color_match(path, color_ref, matched, args.color_match)
            print(f"  colour match {path.name} -> {matched.name} "
                  f"(strength {args.color_match}): {note}", flush=True)
            path = matched
        return upload_file(comfy, path, name)

    if not args.stitch_only:
        project = movie["project"]
        try:
            int(project["seed"])  # one film-wide seed for every clip
        except (KeyError, TypeError, ValueError) as exc:
            raise SystemExit(
                "movie.json project.seed is missing or not an integer. "
                "The schema requires one film-wide seed; generate one with: "
                "python3 -c \"import secrets; print(secrets.randbelow(2**63))\""
            ) from exc
        template = json.loads(args.template.read_text())

        chain_changed = False
        for clip in clips:
            cid = clip["clip_id"]
            video = out_dir / f"{cid}.mp4"
            # last frame of this clip = anchor of the next
            last_frame = frames_dir / f"clip_{clip['index']:03d}_last.png"
            if not needs_render(clip, video, args, chain_changed):
                if video.is_file():
                    if not last_frame.is_file():
                        extract_last_frame(video, last_frame)
                    print(f"[{cid}] already rendered, skipping", flush=True)
                continue
            try:
                uploaded, anchor_name = [], None
                for ref in clip["inputs"]["reference_images"]:
                    name = upload(ref["path"], ref.get("role", ""))
                    uploaded.append(name)
                    if ref.get("role") == "first_frame":
                        anchor_name = name
                ff = clip["inputs"].get("first_frame")
                if anchor_name is None and ff:  # first_frame set but not listed as a reference
                    anchor_name = upload(ff, "first_frame")
                audio = [upload(a["path"]) for a in clip["inputs"].get("reference_audio", [])]
                locked = args.lock != "off" and anchor_name is not None
                print(f"[{cid}] {len(uploaded)} refs + {len(audio)} audio uploaded, "
                      f"length={clip['duration_frames']}f, "
                      f"{args.megapixels} MP, lock={args.lock if locked else 'none'}, "
                      f"lora={'on' if args.turbo_lora else 'off'}, "
                      f"unlock={'on' if args.unlock_lora else 'off'}, rendering...", flush=True)
                wf = build_workflow(template, clip, project, args.steps, uploaded,
                                    lock=args.lock, ref_size=args.ref_size,
                                    anchor_name=anchor_name, uploaded_audio=audio,
                                    lora=args.turbo_lora, lora_strength=args.turbo_strength,
                                    unlock_lora=args.unlock_lora,
                                    unlock_strength=args.unlock_strength,
                                    megapixels=args.megapixels)
                add_last_frame_output(wf, cid)
                entry = run_prompt(comfy, wf, args.timeout)
                fetch_output(comfy, output_video(entry, cid), video)
            except (RuntimeError, ValueError, OSError) as exc:
                raise SystemExit(f"[{cid}] FAILED: {exc}") from None
            png = output_last_frame(entry)
            try:
                if png is None:
                    raise RuntimeError("workflow returned no last-frame PNG")
                fetch_output(comfy, png, last_frame)
                print(f"[{cid}] last frame saved losslessly from the decoder", flush=True)
            except (RuntimeError, OSError) as exc:
                print(f"[{cid}] lossless last frame unavailable ({exc}); cutting it from the mp4",
                      flush=True)
                extract_last_frame(video, last_frame)
            chain_changed = True
            print(f"[{cid}] done -> {video} (+ {last_frame})", flush=True)
        print("All clips rendered.", flush=True)

    if args.stitch or args.stitch_only:
        files = [(c, out_dir / f"{c['clip_id']}.mp4") for c in clips]
        missing = [str(p) for _, p in files if not p.is_file()]
        if missing:
            raise SystemExit(f"cannot stitch, missing clips: {', '.join(missing)}")
        out = out_dir / "film.mp4"
        stitch(files, out, locked=args.lock != "off")
        print(f"stitched -> {out}", flush=True)


if __name__ == "__main__":
    main()
