#!/usr/bin/env python3
"""Generate a story's reference images (plates) on the local ComfyUI.

Usage:
    python3 make_plates.py stories/<slug> [--comfy http://127.0.0.1:8188] [--force]

Renders every entry of movie.json plates[] whose file does not exist yet, with
Qwen Image 2.1 through comfyui/qwen_image_t2i_generic.json, and saves it at the
plate's path inside the story folder. Existing files (user-supplied images, or
plates from an earlier run) are kept unless --force is given.

Each plate's prompt is used verbatim. Character plates are square; environment
and style plates use the film's aspect ratio. The seed is project.seed, so a
plate re-renders identically.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import config
from check_plan import load, resolve
from render_movie import ASPECT_LABELS, fetch_output, run_prompt

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "comfyui" / "qwen_image_t2i_generic.json"
# Used when the plan's master.negative_prompt is empty.
NEGATIVE = ("text, watermark, logo, extra fingers, extra limbs, deformed hands, "
            "blurry, low quality, oversaturated")


def missing_plates(movie: dict, story: Path, force: bool = False) -> list[dict]:
    return [p for p in movie["plates"] if force or not resolve(story, p["path"]).is_file()]


def plate_graph(template: dict, plate: dict, movie: dict, prefix: str) -> dict:
    wf = json.loads(json.dumps(template))  # deep copy
    wf.pop("_comment", None)
    ratio = "1:1" if plate["kind"] == "character" else movie["project"]["aspect_ratio"]
    wf["4"]["inputs"]["aspect_ratio"] = ASPECT_LABELS[ratio]
    wf["7"]["inputs"]["prompt"] = plate["prompt"]
    wf["7"]["inputs"]["negative_prompt"] = movie["master"]["negative_prompt"] or NEGATIVE
    wf["8"]["inputs"]["seed"] = int(movie["project"]["seed"])
    wf["10"]["inputs"]["filename_prefix"] = prefix
    return wf


def generate(movie: dict, story: Path, comfy: str, force: bool = False, timeout: int = 1800) -> None:
    comfy = comfy.rstrip("/")
    todo = missing_plates(movie, story, force)
    template = json.loads(TEMPLATE.read_text()) if todo else None
    for plate in todo:
        dest = resolve(story, plate["path"])
        print(f"[plates] {plate['path']} ({plate['kind']}): rendering...", flush=True)
        try:
            entry = run_prompt(comfy, plate_graph(
                template, plate, movie, f"movie-maker/{story.name}/{dest.stem}"), timeout)
        except (RuntimeError, OSError) as exc:
            raise SystemExit(f"[plates] {plate['path']} FAILED: {exc}") from None
        images = [img for out in entry.get("outputs", {}).values() for img in out.get("images", [])]
        if not images:
            raise SystemExit(f"[plates] {plate['path']}: ComfyUI returned no image")
        fetch_output(comfy, images[0], dest)
        print(f"[plates] saved {dest}", flush=True)
    print(f"[plates] {len(todo)} generated, {len(movie['plates']) - len(todo)} already present",
          flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story", type=Path, help="story folder (or its movie.json)")
    ap.add_argument("--comfy", default=config.get("COMFY_URL"))
    ap.add_argument("--force", action="store_true", help="regenerate plates that already exist")
    args = ap.parse_args()
    movie, story = load(args.story)
    generate(movie, story, args.comfy, args.force)


if __name__ == "__main__":
    main()
