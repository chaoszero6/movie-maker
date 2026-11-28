#!/usr/bin/env python3
"""One-command film production for a story folder: images -> clips -> assembly.

A story folder holds everything for one film:

    stories/<slug>/
        story.txt     the story as the user wrote it
        movie.json    the production plan (movie.schema.json)
        refs/         reference images: user-supplied, or generated from plates[]
        frames/       clip_NNN_last.png anchors        (written by the pipeline)
        clips/        clip_NNN.mp4 and film.mp4        (written by the pipeline)

Stages:
  1. IMAGES     generate every plates[] image that is missing
                (make_plates.py, Qwen Image 2.1 on the local ComfyUI)
  2. CLIPS      render every clip with the keyframe chain
                (render_movie.py; with --direct: generate.py, MiniMax hosted API)
  3. ASSEMBLY   stitch the clips into clips/film.mp4

Every stage resumes: images and clips that already exist are kept.
Defaults for the ComfyUI URL and the render settings come from .env (config.py).

Usage:
  python3 make_film.py stories/<slug>                      # everything
  python3 make_film.py stories/<slug> --comfy-dir ~/ComfyUI   # auto-start ComfyUI if down
  python3 make_film.py stories/<slug> --only images        # stage 1 only
  python3 make_film.py stories/<slug> --only clips --only assemble
  python3 make_film.py stories/<slug> --from 4             # redo clip 4 onward, re-stitch
  python3 make_film.py stories/<slug> --force-images       # regenerate all plates
  python3 make_film.py stories/<slug> --direct             # clips via the MiniMax API
                                                           # (needs MINIMAX_API_KEY)

To run it detached with the GPU handed over from the LLM units, use
render_batch.sh instead.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import config
import make_plates
from check_plan import check, load, resolve

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "comfyui" / "minimax_h3_ref2va_generic.json"
RENDER = HERE / "render_movie.py"
# RENDERER=2pass (env) renders clips with render_movie_2pass.py, the 2-pass workflow (2026-11-21).
RENDER2 = HERE / "render_movie_2pass.py"
TWO_PASS = __import__("os").environ.get("RENDERER", "") == "2pass"
GENERATE = HERE / "generate.py"
FPS = 24


def log(msg: str) -> None:
    print(f"[film] {msg}", flush=True)


def die(msg: str) -> None:
    print(f"[film][error] {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd: list) -> None:
    log(" ".join(str(c) for c in cmd))
    rc = subprocess.call([str(c) for c in cmd])
    if rc:
        sys.exit(rc)  # the stage already printed its own error


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
def check_tools() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            die(f"{tool} not found on PATH — install ffmpeg")


def missing_references(movie: dict, story: Path) -> list[str]:
    """Reference files a clip needs that are not on disk (anchors excluded: made at render time)."""
    needed = set()
    for clip in movie["clips"]:
        for ref in clip["inputs"]["reference_images"]:
            if not (ref["role"] == "first_frame" and clip["index"] > 1):
                needed.add(ref["path"])
        for ref in clip["inputs"]["reference_audio"]:
            needed.add(ref["path"])
    return sorted(r for r in needed if not resolve(story, r).is_file())


def comfy_python(root: Path) -> str:
    """Interpreter that can import ComfyUI's deps: its venv if it has one, else ours."""
    # Don't resolve(): the venv's python is a symlink to the system one, and
    # following it drops the venv's site-packages (that's where comfy_aimdo lives).
    for rel in (".venv/bin/python", "../.venv/bin/python", "venv/bin/python"):
        cand = root / rel
        if cand.exists() and os.access(cand, os.X_OK):
            return str(cand)
    return sys.executable


def ensure_comfy(comfy: str, comfy_dir: str, start_timeout: int) -> None:
    url = comfy.rstrip("/")
    try:
        with urllib.request.urlopen(f"{url}/system_stats", timeout=5) as r:
            ok = json.loads(r.read())
        log(f"ComfyUI reachable at {url} (v{ok.get('comfyui_version', '?')})")
        return
    except Exception:
        pass
    if not comfy_dir:
        die(f"ComfyUI not reachable at {url}.\n"
            "  start it (python main.py --listen --port 8188),\n"
            "  pass --comfy-dir /path/to/ComfyUI so this script starts it,\n"
            "  or run through render_batch.sh, which starts comfyui.service.")
    port = urllib.parse.urlsplit(url).port or 8188
    root = Path(comfy_dir)
    if not (root / "main.py").is_file():
        die(f"--comfy-dir {root} does not look like a ComfyUI checkout (main.py missing)")
    python = comfy_python(root)
    log(f"starting ComfyUI: {python} main.py --listen 0.0.0.0 --port {port} (cwd {root})")
    # Detach ComfyUI from our stdin/stdout/stderr: it outlives this script, and
    # tqdm writes progress to stderr during sampling — if the calling job's pipe
    # closes, that hits BrokenPipeError and kills the sampler mid-render.
    comfy_log = root / "comfyui_film.log"
    log_file = open(comfy_log, "ab")
    try:
        proc = subprocess.Popen(
            [python, "main.py", "--listen", "0.0.0.0", "--port", str(port)],
            cwd=root, stdin=subprocess.DEVNULL, stdout=log_file, stderr=log_file,
            start_new_session=True)
    finally:
        log_file.close()
    log(f"ComfyUI output -> {comfy_log}")
    deadline = time.time() + start_timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            die(f"ComfyUI process exited early (code {proc.returncode})")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/system_stats", timeout=5)
            log(f"ComfyUI is up on port {port} (pid {proc.pid}, keeps running)")
            return
        except Exception:
            time.sleep(2)
    die(f"ComfyUI did not come up within {start_timeout}s")


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story", type=Path, help="story folder (or its movie.json)")
    ap.add_argument("--only", choices=["images", "clips", "assemble"],
                    action="append", help="run only these stage(s); default: all three")
    ap.add_argument("--direct", action="store_true",
                    help="render clips through the MiniMax hosted API (generate.py) instead of ComfyUI")
    ap.add_argument("--force-images", action="store_true", help="regenerate plates that already exist")
    ap.add_argument("--from", dest="start", type=int, metavar="N",
                    help="re-render clip N and every clip after it")
    ap.add_argument("--clip", type=int, metavar="N", help="re-render only clip N")
    ap.add_argument("--force", action="store_true", help="re-render every clip")
    ap.add_argument("--comfy", default=config.get("COMFY_URL"))
    ap.add_argument("--comfy-dir", default=config.get("COMFY_DIR"), help="local ComfyUI checkout to start if the server is down")
    ap.add_argument("--start-timeout", type=int, default=config.get_int("COMFY_START_TIMEOUT"))
    ap.add_argument("--lock", choices=["dual", "guide-only", "off"], default=config.get("VIDEO_LOCK"))
    ap.add_argument("--ref-size", choices=["match", "max"], default=config.get("VIDEO_REF_SIZE"))
    ap.add_argument("--steps", type=int, default=config.get_int("VIDEO_STEPS"),
                    help="sampling steps for the video clips")
    ap.add_argument("--timeout", type=int, default=config.get_int("CLIP_TIMEOUT"),
                    help="seconds to wait for one clip")
    args = ap.parse_args()

    stages = set(args.only) if args.only else {"images", "clips", "assemble"}
    movie, story = load(args.story)
    errors = check(movie, story)
    if errors:
        die(f"{story.name}: the plan has {len(errors)} problem(s):\n  - " + "\n  - ".join(errors))
    total = sum(c["duration_frames"] for c in movie["clips"])
    log(f"{story.name}: {len(movie['clips'])} clips, {total} frames ({total / FPS:.2f}s)")

    todo_images = make_plates.missing_plates(movie, story, args.force_images) if "images" in stages else []
    comfy_clips = "clips" in stages and not args.direct
    if stages & {"clips", "assemble"}:
        check_tools()
    if comfy_clips and not TEMPLATE.is_file():
        die(f"ComfyUI workflow template missing: {TEMPLATE}")
    if todo_images or comfy_clips:
        ensure_comfy(args.comfy, args.comfy_dir, args.start_timeout)

    if "images" in stages:
        make_plates.generate(movie, story, args.comfy, args.force_images)

    if "clips" in stages:
        missing = missing_references(movie, story)
        if missing:
            die("reference files are missing (run the images stage, or add the files):\n  "
                + "\n  ".join(missing))
        selection = (["--from", args.start] if args.start is not None else []) \
            + (["--clip", args.clip] if args.clip is not None else []) \
            + (["--force"] if args.force else [])
        if args.direct:
            run([sys.executable, GENERATE, story, *selection])
        elif TWO_PASS:
            run([sys.executable, RENDER2, story, "--comfy", args.comfy, "--timeout", args.timeout, *selection])
        else:
            run([sys.executable, RENDER, story, "--comfy", args.comfy, "--lock", args.lock,
                 "--ref-size", args.ref_size, "--steps", args.steps,
                 "--timeout", args.timeout, *selection])

    if "assemble" in stages:
        # The hosted API has no first-frame lock, so its clips have no duplicated frame 0 to drop.
        if TWO_PASS:
            run([sys.executable, RENDER2, story, "--stitch-only"])
            log(f"done. film: {story / 'clips' / 'film.mp4'}")
            return
        run([sys.executable, RENDER, story, "--stitch-only",
             "--lock", "off" if args.direct else args.lock])
        log(f"done. film: {story / 'clips' / 'film.mp4'}")
    else:
        log("done.")


if __name__ == "__main__":
    main()
