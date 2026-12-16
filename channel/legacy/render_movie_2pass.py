#!/usr/bin/env python3
"""Render a story's movie.json through the 2-pass MiniMax H3 ref2va workflow (user's request, 2026-11-21).

    python3 render_movie_2pass.py stories/<slug> [--comfy URL] [--from N | --clip N | --force]
                                  [--stitch | --stitch-only] [--timeout 7200]

Same movie.json, same outputs and the same resume rules as render_movie.py (clips/clip_NNN.mp4,
frames/clip_NNN_last.png, clips/film.mp4), but every clip is made by
comfyui/minimax_h3_2pass_ref2va.json (from VRGDG_MiniMaxH3_2Pass_MusicVideo_Shareable):

  pass 1   full model, no LoRA, res_multistep / simple, 25 steps, at half the final size
  upscale  learned 3D latent upscaler x2 (audio latent from pass 1 kept)
  pass 2   fl2v turbo 8-step 768p LoRA, 4 steps, denoise 0.35, at the final size
  output   1920x1080 (16:9) or 1080x1920 (9:16), 24 fps, H3's own audio

The previous clip's last frame is pinned as frame 0 on both passes (MiniMaxH3AddGuide) and stays a
reference image too (the "dual" lock of render_movie.py). The unlocked LoRA is never used (user's
rule): there is no loader for it, and the log says unlock=off for every clip.
"""
import argparse
import json
import re
from pathlib import Path

import config
from check_plan import load
from render_movie import (ANCHOR_NAME_RE, add_selection_args, check_selection, extract_last_frame,
                          fetch_output, needs_render, output_video, run_prompt, stitch, upload_file)

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "comfyui" / "minimax_h3_2pass_ref2va.json"
# aspect -> (pass-1 width, pass-1 height, final width, final height)
SIZES = {"16:9": (960, 544, 1920, 1080), "9:16": (544, 960, 1080, 1920)}
# TWOPASS_SAMPLE=WxH (landscape numbers, e.g. 1600x900) samples pass 2 at a smaller size so longer clips fit in
# VRAM (benchmark 2026-11-21: pass 2's attention runs out of memory at 1920x1080 above about 10-12 s); the output is
# still 1920x1080 / 1080x1920, upscaled by RTX Video Super Resolution in the final resize node.
_smp = __import__("os").environ.get("TWOPASS_SAMPLE", "")
UPSCALE = "lanczos"
if _smp:
    _W, _H = (int(x) for x in _smp.lower().split("x"))
    _w1, _h1 = round(_W / 2 / 32) * 32, round(_H / 2 / 32) * 32
    SIZES = {"16:9": (_w1, _h1, 1920, 1080), "9:16": (_h1, _w1, 1080, 1920)}
    UPSCALE = "nvidia_rtx_vsr"


def build_workflow(template: dict, clip: dict, project: dict, uploaded_refs: list[str],
                   anchor_name: str | None, seed_offset: int = 0) -> dict:
    wf = json.loads(json.dumps(template))
    wf.pop("_comment", None)
    lora = wf["207"]["inputs"]["lora_name"]
    if "unlock" in lora.lower():
        raise ValueError("the unlocked LoRA must never be used (user's rule)")
    refs = clip["inputs"]["reference_images"]
    if len(refs) > 9:
        raise ValueError(f"{clip['clip_id']}: {len(refs)} references, ref2va allows max 9")
    ref_images = {}
    for i in range(9):
        nid = str(100 + i)
        if i < len(refs):
            wf[nid]["inputs"]["image"] = uploaded_refs[i]
            ref_images[f"ref_image_{i}"] = [nid, 0]
        else:
            wf.pop(nid)
    aspect = project.get("aspect_ratio", "16:9")
    w1, h1, wf_, hf_ = SIZES[aspect]
    n = wf["136"]["inputs"]
    # V3 autogrow input: the API format needs flat "ref_images.ref_image_N" keys. A nested {"ref_images": {...}}
    # dict is silently dropped (found 2026-11-21: the H3 image node ignored its reference until the keys were flat).
    n.pop("ref_images", None)
    n.update({f"ref_images.{k}": v for k, v in ref_images.items()})
    n.update(prompt=clip["prompt"], width=w1, height=h1, length=clip["duration_frames"])
    wf["183"]["inputs"].update(width=wf_, height=hf_, upscale_method=UPSCALE)
    if anchor_name:
        wf["110"]["inputs"]["image"] = anchor_name
    else:
        for nid in ("110", "11", "12"):
            wf.pop(nid)
        wf["126"]["inputs"]["conditioning"] = ["136", 0]
        wf["193"]["inputs"]["conditioning"] = ["136", 0]
    seed = int(project["seed"]) + seed_offset
    wf["129"]["inputs"]["noise_seed"] = seed
    wf["211"]["inputs"]["noise_seed"] = seed + 1
    wf["142"]["inputs"]["filename_prefix"] = f"movie2p/{clip['clip_id']}"
    return wf


def main():
    if config.first_frame_lock() == "fl2va":
        raise SystemExit("[2pass] fl2va plans (FIRST_FRAME_LOCK=fl2va) pin every clip's generated "
                         "start image as its first AND last frame; this renderer only supports "
                         "the chain mode. Unset RENDERER (or set it to anything but '2pass') so "
                         "make_film.py runs render_movie.py.")
    ap = argparse.ArgumentParser()
    ap.add_argument("movie", type=Path)
    ap.add_argument("--comfy", default=config.get("COMFY_URL"))
    ap.add_argument("--template", type=Path, default=TEMPLATE)
    ap.add_argument("--timeout", type=int, default=7200)
    add_selection_args(ap)
    ap.add_argument("--stitch", action="store_true")
    ap.add_argument("--stitch-only", action="store_true")
    args = ap.parse_args()

    movie, story = load(args.movie)
    clips = sorted(movie["clips"], key=lambda c: c["index"])
    check_selection(args, clips)
    comfy = args.comfy.rstrip("/")
    out_dir, frames_dir = story / "clips", story / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    def resolve(ref_path: str, role: str) -> Path:
        if role == "first_frame" and ANCHOR_NAME_RE.search(ref_path):
            return frames_dir / Path(ref_path).name
        p = Path(ref_path)
        return p if p.is_absolute() else story / p

    def upload(ref_path: str, role: str = "") -> str:
        name = f"{story.name}__" + re.sub(r"[^\w.-]+", "_", ref_path).strip("_")
        return upload_file(comfy, resolve(ref_path, role), name)

    if not args.stitch_only:
        project = movie["project"]
        template = json.loads(args.template.read_text())
        chain_changed = False
        for clip in clips:
            cid = clip["clip_id"]
            video = out_dir / f"{cid}.mp4"
            last_frame = frames_dir / f"clip_{clip['index']:03d}_last.png"
            if not needs_render(clip, video, args, chain_changed):
                if video.is_file() and not last_frame.is_file():
                    extract_last_frame(video, last_frame)
                if video.is_file():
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
                if anchor_name is None and ff:
                    anchor_name = upload(ff, "first_frame")
                print(f"[{cid}] 2pass: {len(uploaded)} refs, length={clip['duration_frames']}f, "
                      f"aspect={project.get('aspect_ratio')} pass1={SIZES[project.get('aspect_ratio', '16:9')][0]}x{SIZES[project.get('aspect_ratio', '16:9')][1]} out={SIZES[project.get('aspect_ratio', '16:9')][2]}x{SIZES[project.get('aspect_ratio', '16:9')][3]}, lock={'dual' if anchor_name else 'none'}, "
                      f"pass1=25 steps no LoRA, pass2=fl2v turbo 4 steps d0.35, lora=on, unlock=off, "
                      f"rendering...", flush=True)
                wf = build_workflow(template, clip, project, uploaded, anchor_name)
                entry = run_prompt(comfy, wf, args.timeout)
                fetch_output(comfy, output_video(entry, cid), video)
            except (RuntimeError, ValueError, OSError) as exc:
                raise SystemExit(f"[{cid}] FAILED: {exc}") from None
            extract_last_frame(video, last_frame)
            chain_changed = True
            print(f"[{cid}] done -> {video}", flush=True)
        print("All clips rendered.", flush=True)

    if args.stitch or args.stitch_only:
        files = [(c, out_dir / f"{c['clip_id']}.mp4") for c in clips]
        missing = [str(p) for _, p in files if not p.is_file()]
        if missing:
            raise SystemExit(f"cannot stitch, missing clips: {', '.join(missing)}")
        stitch(files, out_dir / "film.mp4", locked=True)
        print(f"stitched -> {out_dir / 'film.mp4'}", flush=True)


if __name__ == "__main__":
    main()
