#!/usr/bin/env python3
"""Render every clip of a story's movie.json through the generic MiniMax-H3 ref2va workflow.

Usage:
    python3 render_movie.py stories/<slug> [--comfy http://127.0.0.1:8188]
                            [--megapixels 0.4] [--steps 8] [--lock dual|guide-only|off]
                            [--ref-size match|max] [--turbo-lora NAME] [--turbo-strength 1.0]
                            [--unlock-lora NAME] [--unlock-strength 1.0]
                            [--from N | --clip N | --force] [--timeout 7200]
                            [--stitch | --stitch-only | --keyframes-only]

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

Frame-lock modes (.env FIRST_FRAME_LOCK; must match the plan's mode)
------------------------------------------------------------------
The plan mode decides WHAT is pinned; --lock above decides HOW it is pinned.

    first    clips 2+ anchor on the previous clip's last frame (the chain above).
             Rendering one clip makes every later clip stale, so a re-render
             cascades.
    prompt   no anchor images: nothing is pinned, clips are independent.
    fl2va    the STATE CHAIN: the script first generates one image per clip's END
             state (frames/clip_NNN_end.png, from the clip's end_image_prompt) plus
             the film's opening image (frames/clip_001_start.png, from clip 1's
             start_image_prompt — or a user-supplied opening image), one image-model
             load for the whole film. Clip N then renders fl2va: its FIRST frame is
             pinned to the previous image in the chain (two chained
             MiniMaxH3AddGuide nodes, frame 0 and frame -1, stacked with the
             character references) and its LAST frame to its own end image — the
             clip visibly moves from its start state to its end state, and clip
             N+1 opens on exactly the image clip N closed on, so every cut is a
             seamless match (the stitch drops the duplicated frame 0 of clips 2+).
             The state images are ref2i, following comfyui/qwen21_ref2i.py (this
             repo's local copy of the reference script):
             Qwen Image 2.1 (START_REF2I_UNET, default the UC int8-convrot DiT)
             sees every present character's face plate as an <imageN> reference,
             with an identity-lock preamble composed in front of the prompt
             (quality default: no LoRA, 30 steps, CFG 4; the chatrlabs omni turbo
             LoRA is the fast alternative). A clip with no present characters
             falls back to plain text-to-image (the plates engine). Rendering a
             clip never re-renders the others; regenerating a state image (delete
             it, then --keyframes-only) re-renders only the clips it touches.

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
T2I_TEMPLATE = HERE / "comfyui" / "qwen_image_t2i_generic.json"
REF2I_TEMPLATE = HERE / "comfyui" / "qwen21_ref2i_generic.json"
FPS = 24
ANCHOR_NAME_RE = re.compile(r"clip_\d+_last\.png$")
START_NAME_RE = re.compile(r"clip_\d+_start\.png$")
END_NAME_RE = re.compile(r"clip_\d+_end\.png$")
FL2VA_GUIDE_NODE = "12"  # second AddGuide: the same image pinned at the clip's LAST frame
START_TIMEOUT = 1800     # seconds allowed for one start image (Qwen Image 2.1)
# Used when the plan's master.negative_prompt is empty (shared with make_plates.py).
NEGATIVE = ("text, watermark, logo, extra fingers, extra limbs, deformed hands, "
            "blurry, low quality, oversaturated")
# Same, for the ref2i keyframes (from comfyui/qwen21_ref2i.py).
REF2I_NEGATIVE = ("blurry face, deformed face, asymmetric eyes, extra fingers, "
                  "plastic skin, low quality, watermark, text")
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


def drop_anchor_picture(prompt: str, label: str, word: str = "the opening frame") -> str:
    """guide-only: a frame anchor is no longer a <Picture>, so remove/reword its mentions."""
    tag = f"<{label}>"
    lines = [ln for ln in prompt.split("\n") if not ln.lstrip().startswith(tag + " (")]
    return "\n".join(lines).replace(tag, word)


def last_frame_index(clip: dict):
    """Index of the last_frame-role entry in reference_images, or None."""
    for i, r in enumerate(clip["inputs"]["reference_images"]):
        if r.get("role") == "last_frame":
            return i
    return None


def start_graph(template: dict, clip: dict, movie: dict, prefix: str,
                prompt_text: str = "") -> dict:
    """A state-image graph for one clip (fl2va plans): the film's aspect ratio, the
    given prompt text (default: the clip's start_image_prompt), one film-wide seed."""
    wf = json.loads(json.dumps(template))  # deep copy
    wf.pop("_comment", None)
    wf["4"]["inputs"]["aspect_ratio"] = ASPECT_LABELS[movie["project"].get("aspect_ratio", "16:9")]
    wf["7"]["inputs"]["prompt"] = prompt_text or clip["start_image_prompt"]
    wf["7"]["inputs"]["negative_prompt"] = movie["master"]["negative_prompt"] or NEGATIVE
    wf["8"]["inputs"]["seed"] = int(movie["project"]["seed"])
    wf["10"]["inputs"]["filename_prefix"] = prefix
    return wf


def start_image_faces(clip: dict, movie: dict) -> list[str]:
    """The face-plate paths of every present character, in characters_present order.

    These become the ref2i <image1..N> references for the clip's start image."""
    chars = {c["id"]: c for c in movie["characters"]}
    faces = []
    for cid in clip.get("characters_present") or []:
        c = chars.get(cid)
        if isinstance(c, dict) and c.get("reference_images"):
            faces.append(c["reference_images"][0])
    return faces


def ref2i_prompt(clip: dict, movie: dict, prompt_text: str = "") -> str:
    """The composed keyframe prompt: an identity-lock preamble mapping every present
    character to its <imageN> face reference, then the given prompt text
    (a state-chain clip's start_image_prompt / end_image_prompt).

    The mapping is pipeline-owned so the plan's start_image_prompt stays self-contained
    prose (the prompt-writing style of comfyui/prompts/qwen21_ref2i_2faces_enhancer.md:
    cite the reference, lock the identity, never re-describe facial features)."""
    chars = {c["id"]: c for c in movie["characters"]}
    lines = []
    for n, cid in enumerate(clip.get("characters_present") or [], 1):
        c = chars.get(cid)
        if isinstance(c, dict):
            lines.append(f"<image{n}> is the face of {c['name']} ({c['label']}).")
    lines += ["Keep each person's exact face, facial identity, hairstyle and skin tone from "
              "their own reference image; do not blend or swap their faces. Faces come only "
              "from the reference images; the scene below decides wardrobe, pose, composition "
              "and lighting.", ""]
    return "\n".join(lines) + str(prompt_text or clip.get("start_image_prompt") or "").strip()


def ref2i_graph(template: dict, clip: dict, movie: dict, prefix: str,
                uploaded_faces: list[str], lora: str = "", lora_strength: float = 1.0,
                steps: int = 8, cfg: float = 1.0, unet: str = "",
                prompt_text: str = "") -> dict:
    """A state-image graph for one clip: Qwen Image 2.1 ref2i with the
    present characters' face plates as <image1..N> references, at the film's aspect ratio.

    uploaded_faces: the served ComfyUI names of the face plates, already uploaded.
    unet: the DiT checkpoint as ComfyUI lists it (START_REF2I_UNET; empty = the template's
    default). The sampling latent is EmptyLatentImage at the film's aspect ratio (the keyframe must
    match the video canvas), the same -W/-H override comfyui/qwen21_ref2i.py makes.
    """
    if not 1 <= len(uploaded_faces) <= 16:
        raise ValueError(f"{clip['clip_id']}: {len(uploaded_faces)} face references; "
                         "Qwen ref2i allows 1 to 16")
    wf = json.loads(json.dumps(template))  # deep copy
    wf.pop("_comment", None)
    if unet:
        wf["1"]["inputs"]["unet_name"] = unet
    wf["4"]["inputs"]["aspect_ratio"] = ASPECT_LABELS[movie["project"].get("aspect_ratio", "16:9")]
    wf["7"]["inputs"]["prompt"] = ref2i_prompt(clip, movie, prompt_text)
    wf["7"]["inputs"]["negative_prompt"] = movie["master"]["negative_prompt"] or REF2I_NEGATIVE
    wf["8"]["inputs"]["seed"] = int(movie["project"]["seed"])
    wf["8"]["inputs"]["steps"] = steps
    wf["8"]["inputs"]["cfg"] = cfg
    wf["10"]["inputs"]["filename_prefix"] = prefix
    # <image1..N> in characters_present order: flat autogrow keys (a nested dict is
    # silently dropped), one LoadImage per face plate, ids 100.. like the video template.
    wf["7"]["inputs"].pop("images", None)
    for i, name in enumerate(uploaded_faces, 1):
        node_id = str(99 + i)
        wf[node_id] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf["7"]["inputs"][f"images.image_{i}"] = [node_id, 0]
    if lora:
        wf["6"]["inputs"]["lora_name"] = lora
        wf["6"]["inputs"]["strength_model"] = lora_strength
        upstream = "6"
    else:
        wf.pop("6", None)
        upstream = "1"
    wf["5"]["inputs"]["model"] = [upstream, 0]
    return wf


def start_image_graph(clip: dict, movie: dict, prefix: str, uploaded_faces: list[str] = (),
                      lora: str = "", lora_strength: float = 1.0,
                      steps: int = 8, cfg: float = 1.0, unet: str = "",
                      prompt_text: str = "") -> dict:
    """The state-image workflow for one clip: ref2i when the clip has present
    characters (their uploaded face plates as references), plain t2i otherwise."""
    template = REF2I_TEMPLATE if uploaded_faces else T2I_TEMPLATE
    if uploaded_faces:
        return ref2i_graph(json.loads(template.read_text()), clip, movie, prefix,
                           uploaded_faces, lora=lora, lora_strength=lora_strength,
                           steps=steps, cfg=cfg, unet=unet, prompt_text=prompt_text)
    return start_graph(json.loads(template.read_text()), clip, movie, prefix,
                       prompt_text=prompt_text)


def generate_start_image(comfy: str, movie: dict, clip: dict, dest: Path,
                         uploaded_faces: list[str] = (), lora: str = "",
                         lora_strength: float = 1.0, steps: int = 8, cfg: float = 1.0,
                         unet: str = "", prompt_field: str = "start_image_prompt",
                         timeout: int = START_TIMEOUT) -> None:
    """Render one fl2va state image from the clip's prompt field to dest.

    prompt_field: "start_image_prompt" (the film's opening image) or "end_image_prompt"
    (a clip's end image). uploaded_faces: the served ComfyUI names of the present
    characters' face plates. With faces it is ref2i (Qwen Image 2.1, START_REF2I_UNET,
    an identity-lock preamble composed in front of the prompt); without faces it is
    the plain text-to-image plates engine.
    """
    prompt_text = str(clip.get(prompt_field) or "").strip()
    if not prompt_text:
        raise ValueError(f"{clip['clip_id']}: the plan has no {prompt_field}; re-write the "
                         "plan in fl2va mode (FIRST_FRAME_LOCK=fl2va)")
    entry = run_prompt(comfy, start_image_graph(clip, movie, f"movie-maker/{dest.stem}",
                                                uploaded_faces, lora=lora,
                                                lora_strength=lora_strength,
                                                steps=steps, cfg=cfg, unet=unet,
                                                prompt_text=prompt_text), timeout)
    images = [img for out in entry.get("outputs", {}).values() for img in out.get("images", [])]
    if not images:
        raise RuntimeError("the start-image workflow returned no image")
    fetch_output(comfy, images[0], dest)


def build_workflow(template: dict, clip: dict, project: dict, steps: int,
                   uploaded_refs: list[str], lock: str = "dual",
                   ref_size: str = "match", anchor_name: str | None = None,
                   uploaded_audio: list[str] = (), lora: str = "",
                   lora_strength: float = 1.0, unlock_lora: str = "",
                   unlock_strength: float = 1.0, megapixels: float = 0.6,
                   last_frame_name: str | None = None) -> dict:
    wf = json.loads(json.dumps(template))  # deep copy
    wf.pop("_comment", None)
    refs = list(clip["inputs"]["reference_images"])
    names = list(uploaded_refs)
    prompt = clip["prompt"]
    use_lock = lock != "off" and anchor_name is not None

    ai, li = anchor_index(clip), last_frame_index(clip)
    if use_lock and lock == "guide-only" and (ai is not None or li is not None):
        if ai is not None and ai != len(refs) - (2 if li is not None else 1):
            raise ValueError(f"{clip['clip_id']}: guide-only needs the first-frame anchor "
                             "just before the last-frame anchor, at the end of the list")
        if li is not None and li != len(refs) - 1:
            raise ValueError(f"{clip['clip_id']}: guide-only needs the last-frame anchor "
                             "to be the last reference")
        for idx, word in ((li, "the final frame"), (ai, "the opening frame")):
            if idx is not None:
                prompt = drop_anchor_picture(prompt, refs[idx]["label"], word)
        for idx in sorted((i for i in (ai, li) if i is not None), reverse=True):
            del refs[idx], names[idx]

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
        wf["110"]["inputs"]["image"] = anchor_name  # first frame (AddGuide, node 11)
        if last_frame_name:
            # fl2va state chain: a SECOND image is pinned as the clip's LAST frame —
            # its own LoadImage (node 111) feeds a second AddGuide (frame_idx -1)
            # chained on the first; the guider reads its output.
            wf["111"] = {"class_type": "LoadImage", "inputs": {"image": last_frame_name}}
            wf[FL2VA_GUIDE_NODE] = {
                "class_type": "MiniMaxH3AddGuide",
                "inputs": {"positive": ["11", 0], "vae": ["3", 0], "latent": ["10", 1],
                           "image": ["111", 0], "frame_idx": -1}}
            wf["21"]["inputs"]["conditioning"] = [FL2VA_GUIDE_NODE, 0]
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
    """Concatenate clips; when locked, drop the duplicated frame 0 (+ its audio) of
    clips anchored on the previous clip's ending: a chain plan (first_frame is the
    previous decoded last frame) or a state-chain plan (first_frame is exactly the
    image the previous clip was pinned to close on). A clip that opens on its own
    image keeps frame 0."""
    inputs, chains, labels = [], [], []
    drop = 1 / FPS
    for k, (clip, mp4) in enumerate(clips):
        inputs += ["-i", str(mp4)]
        ff = clip["inputs"].get("first_frame") or ""
        prev_last = clips[k - 1][0]["inputs"].get("last_frame") or ""
        if locked and k > 0 and (ANCHOR_NAME_RE.search(ff) or (ff and ff == prev_last)):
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
    ap.add_argument("--keyframes-only", action="store_true",
                    help="fl2va: (re)generate every missing start image (keyframe) and stop — no "
                         "clips, no stitch; judge the keyframes before spending GPU time on videos")
    args = ap.parse_args()

    movie, story = load(args.movie)
    clips = sorted(movie["clips"], key=lambda c: c["index"])
    check_selection(args, clips)
    mode = config.first_frame_lock()  # the plan's frame-lock mode: first | prompt | fl2va
    if args.keyframes_only and (mode != "fl2va" or args.stitch_only):
        raise SystemExit("--keyframes-only applies to fl2va plans and renders nothing else "
                         "(drop --stitch-only; set FIRST_FRAME_LOCK=fl2va)")
    comfy = args.comfy.rstrip("/")
    out_dir = args.out or story / "clips"
    frames_dir = args.frames or story / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    def resolve(ref_path: str, role: str) -> Path:
        # Chain anchors and fl2va state images are pipeline outputs: read them from
        # --frames so variants don't collide.
        if role in ("first_frame", "last_frame") and (
                ANCHOR_NAME_RE.search(ref_path) or START_NAME_RE.search(ref_path)
                or END_NAME_RE.search(ref_path)):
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
        # fl2va keyframes: Qwen Image 2.1 ref2i settings (model and LoRA per
        # comfyui/qwen21_ref2i_generic.json, from comfyui/qwen21_ref2i.py).
        start_lora = config.get("START_REF2I_LORA")
        start_lora_strength = config.get_float("START_REF2I_STRENGTH")
        start_steps = config.get_int("START_REF2I_STEPS")
        start_cfg = config.get_float("START_REF2I_CFG")
        start_unet = config.get("START_REF2I_UNET")

        # Only a chain anchor makes later clips stale: in prompt and fl2va plans
        # every clip is an independent render.
        chain_changed, cascade = False, mode == "first"

        # fl2va state chain: render every missing state image BEFORE the clips — the
        # film's opening image plus every clip's end image — so the image model loads
        # once and the video models keep the GPU afterwards. Each image is ref2i (the
        # clip's characters' face plates as <image1..N> references) when the clip has
        # characters, plain t2i when it does not.
        stale: set[int] = set()
        if mode == "fl2va":
            todo = clips if args.keyframes_only else [
                c for c in clips if needs_render(c, out_dir / f"{c['clip_id']}.mp4", args, False)]
            for clip in todo:
                cid, n = clip["clip_id"], clip["index"]
                ff, lf = clip["inputs"].get("first_frame") or "", clip["inputs"].get("last_frame") or ""
                jobs = ([("opening", frames_dir / f"clip_{n:03d}_start.png", "start_image_prompt")]
                        if START_NAME_RE.search(ff) else [])
                jobs += ([("end", frames_dir / f"clip_{n:03d}_end.png", "end_image_prompt")]
                         if END_NAME_RE.search(lf) else [])
                for what, dest, field in jobs:
                    if dest.is_file():
                        continue
                    faces = start_image_faces(clip, movie)
                    try:
                        uploaded_faces = [upload(path) for path in faces]
                        how = f"ref2i, {len(uploaded_faces)} face ref(s)" if uploaded_faces else "t2i, no faces"
                        print(f"[{cid}] fl2va: rendering the {what} image ({how}) first...", flush=True)
                        generate_start_image(comfy, movie, clip, dest,
                                             uploaded_faces, lora=start_lora,
                                             lora_strength=start_lora_strength,
                                             steps=start_steps, cfg=start_cfg,
                                             unet=start_unet, prompt_field=field)
                        print(f"[{cid}] {what} image -> {dest}", flush=True)
                    except (RuntimeError, ValueError, OSError) as exc:
                        raise SystemExit(f"[{cid}] {what} image FAILED: {exc}") from None
                    # A (re)generated image makes the clips it touches stale: clip N
                    # closes on clip_NNN_end, and clip N+1 opens on it.
                    stale.add(n)
                    if what == "end":
                        stale.add(n + 1)
            if args.keyframes_only:
                print("All state images rendered. (--keyframes-only: no clips were rendered)",
                      flush=True)
                return

        for clip in clips:
            cid = clip["clip_id"]
            video = out_dir / f"{cid}.mp4"
            # decoded last frame of this clip (kept for inspection and legacy chains)
            last_frame = frames_dir / f"clip_{clip['index']:03d}_last.png"
            if clip["index"] not in stale and \
                    not needs_render(clip, video, args, chain_changed and cascade):
                if video.is_file():
                    if not last_frame.is_file():
                        extract_last_frame(video, last_frame)
                    print(f"[{cid}] already rendered, skipping", flush=True)
                continue
            try:
                uploaded, anchor_name, last_name = [], None, None
                for ref in clip["inputs"]["reference_images"]:
                    name = upload(ref["path"], ref.get("role", ""))
                    uploaded.append(name)
                    if ref.get("role") == "first_frame":
                        anchor_name = name
                    elif ref.get("role") == "last_frame":
                        last_name = name
                ff = clip["inputs"].get("first_frame")
                if anchor_name is None and ff:  # first_frame set but not listed as a reference
                    anchor_name = upload(ff, "first_frame")
                lf = clip["inputs"].get("last_frame")
                if last_name is None and lf:    # last_frame set but not listed as a reference
                    last_name = upload(lf, "last_frame")
                audio = [upload(a["path"]) for a in clip["inputs"].get("reference_audio", [])]
                locked = args.lock != "off" and anchor_name is not None
                chained = mode == "fl2va" and locked and last_name is not None
                print(f"[{cid}] {len(uploaded)} refs + {len(audio)} audio uploaded, "
                      f"length={clip['duration_frames']}f, "
                      f"{args.megapixels} MP, lock={args.lock if locked else 'none'}"
                      + (", fl2va: first -> last frame pinned" if chained else "")
                      + f", lora={'on' if args.turbo_lora else 'off'}, "
                      f"unlock={'on' if args.unlock_lora else 'off'}, rendering...", flush=True)
                wf = build_workflow(template, clip, project, args.steps, uploaded,
                                    lock=args.lock, ref_size=args.ref_size,
                                    anchor_name=anchor_name, uploaded_audio=audio,
                                    lora=args.turbo_lora, lora_strength=args.turbo_strength,
                                    unlock_lora=args.unlock_lora,
                                    unlock_strength=args.unlock_strength,
                                    megapixels=args.megapixels,
                                    last_frame_name=last_name)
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
