#!/usr/bin/env python3
"""Render a story's clips through MiniMax's hosted H3 API instead of the local ComfyUI.

Usage:
    export MINIMAX_API_KEY=...
    python3 generate.py stories/<slug> [--from N | --clip N | --force]

Reads the same movie.json and writes the same outputs as render_movie.py
(clips/clip_NNN.mp4, frames/clip_NNN_last.png), with the same resume rules.
Two things differ, because the hosted API works differently from the workflow:

  * No first-frame lock. The API does not accept a first_frame image together
    with reference images, so the previous clip's last frame is sent as one
    more reference image (it stays the prompt's <Picture K>). Continuity is a
    soft hint, like render_movie.py --lock off, and the film must be stitched
    with --lock off (make_film.py --direct does that).
  * Whole-second durations, 4-15 s. Each clip's duration is rounded up, so
    clips run slightly longer than the plan's 17n+5 frame grid (a 15.79 s clip
    is capped at 15 s).

API reference (v2 create / query):
    https://platform.minimax.io/docs/api-reference/video-generation-v2-create
    https://platform.minimax.io/docs/api-reference/video-generation-v2-query
Written against that reference; it has not been run against the live API yet.

Settings (.env, or the environment):
    MINIMAX_API_KEY    required
    MINIMAX_API_BASE   default https://api.minimax.io
    H3_MODEL           default MiniMax-H3
    H3_RESOLUTION      default 768P  (480P | 768P | 2K)
"""
from __future__ import annotations

import argparse
import base64
import math
import os
import sys
import time
from pathlib import Path

import requests

import config  # loads .env into os.environ
from check_plan import load
from render_movie import (add_selection_args, check_selection, extract_last_frame,
                          needs_render)

API_BASE = (os.environ.get("MINIMAX_API_BASE") or "https://api.minimax.io").rstrip("/")
API_KEY = os.environ.get("MINIMAX_API_KEY", "")
MODEL = os.environ.get("H3_MODEL") or "MiniMax-H3"
RESOLUTION = os.environ.get("H3_RESOLUTION") or "768P"

CREATE_PATH = "/v2/video_generation"
QUERY_PATH = "/v2/query/video_generation/{task_id}"
MAX_PROMPT_CHARS = 7000
POLL_INTERVAL_SECONDS = 10
POLL_TIMEOUT_SECONDS = 30 * 60


def die(msg: str) -> None:
    print(f"[error] {msg}", file=sys.stderr)
    sys.exit(1)


def api(method: str, path: str, **kwargs) -> dict:
    r = requests.request(method, f"{API_BASE}{path}", timeout=120,
                         headers={"Authorization": f"Bearer {API_KEY}"}, **kwargs)
    if r.status_code >= 400:
        die(f"{method} {path} -> HTTP {r.status_code}: {r.text[:800]}")
    return r.json()


def data_uri(path: Path, kind: str) -> str:
    """kind is 'image' or 'audio'; the API takes data:<kind>/<format>;base64,..."""
    if not path.is_file():
        die(f"input file not found: {path}")
    fmt = path.suffix.lower().lstrip(".").replace("jpg", "jpeg")
    return f"data:{kind}/{fmt};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def build_payload(clip: dict, project: dict, story: Path, frames_dir: Path) -> dict:
    if len(clip["prompt"]) > MAX_PROMPT_CHARS:
        die(f"{clip['clip_id']}: prompt is {len(clip['prompt'])} characters; "
            f"the API allows {MAX_PROMPT_CHARS}")

    def resolve(ref: dict) -> Path:
        if ref.get("role") == "first_frame" and ref["path"].startswith("frames/"):
            return frames_dir / Path(ref["path"]).name  # pipeline output
        p = Path(ref["path"])
        return p if p.is_absolute() else story / p

    content = [{"type": "text", "text": clip["prompt"]}]
    # List order is <Picture 1..N>; the anchor keeps its place as a plain reference image.
    for ref in clip["inputs"]["reference_images"]:
        content.append({"type": "image_url", "role": "reference_image",
                        "image_url": {"url": data_uri(resolve(ref), "image")}})
    for ref in clip["inputs"].get("reference_audio", []):
        content.append({"type": "audio_url", "role": "reference_audio",
                        "audio_url": {"url": data_uri(resolve(ref), "audio")}})
    return {
        "model": MODEL,
        "content": content,
        "resolution": RESOLUTION,
        "duration": min(15, max(4, math.ceil(clip["duration_seconds"]))),
        "ratio": project["aspect_ratio"],
    }


def wait_for_video(task_id: str) -> str:
    """Poll until the task finishes; return the (time-limited) video URL."""
    deadline = time.time() + POLL_TIMEOUT_SECONDS
    while time.time() < deadline:
        data = api("GET", QUERY_PATH.format(task_id=task_id))
        task = data.get("task", data)
        status = task.get("status")
        print(f"[poll] task {task_id} status={status}", flush=True)
        if status == "succeeded":
            return task["content"]["url"]
        if status in ("failed", "cancelled"):
            die(f"task {task_id} {status}: {task.get('error')}")
        time.sleep(POLL_INTERVAL_SECONDS)
    die(f"task {task_id} timed out after {POLL_TIMEOUT_SECONDS}s")


def download(url: str, dest: Path) -> None:
    tmp = dest.with_name(dest.name + ".part")
    with requests.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.replace(dest)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story", type=Path, help="story folder (or its movie.json)")
    add_selection_args(ap)
    args = ap.parse_args()

    if not API_KEY:
        die("set the MINIMAX_API_KEY environment variable")
    if config.first_frame_lock() == "fl2va":
        die("fl2va plans (FIRST_FRAME_LOCK=fl2va) pin every clip's generated start image as its "
            "first AND last frame, which the hosted API cannot do; render on the local ComfyUI "
            "(make_film.py without --direct)")
    movie, story = load(args.story)
    clips = sorted(movie["clips"], key=lambda c: c["index"])
    check_selection(args, clips)
    out_dir, frames_dir = story / "clips", story / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    chain_changed = False
    for clip in clips:
        cid = clip["clip_id"]
        video = out_dir / f"{cid}.mp4"
        last_frame = frames_dir / f"clip_{clip['index']:03d}_last.png"
        if not needs_render(clip, video, args, chain_changed):
            if video.is_file():
                if not last_frame.is_file():
                    extract_last_frame(video, last_frame)
                print(f"[{cid}] already rendered, skipping", flush=True)
            continue
        payload = build_payload(clip, movie["project"], story, frames_dir)
        print(f"[{cid}] {payload['duration']}s, {len(payload['content']) - 1} reference(s) "
              f"-> {MODEL} {RESOLUTION}", flush=True)
        task_id = api("POST", CREATE_PATH, json=payload)["task_id"]
        download(wait_for_video(task_id), video)
        extract_last_frame(video, last_frame)
        chain_changed = True
        print(f"[{cid}] done -> {video}", flush=True)
    print("All clips rendered.", flush=True)


if __name__ == "__main__":
    main()
