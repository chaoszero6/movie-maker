#!/usr/bin/env python3
"""Qwen Image 2.1: reference images -> image, using ComfyUI as a library (no server, no workflow JSON).

    /opt/comfyui/.venv/bin/python /root/temp/chat/qwen21_ref2i.py -r person.jpg -r outfit.jpg \
        -p "The person in <image1> wearing the outfit in <image2>, ..." -o out.png

By default this runs the omni turbo LoRA at 8 steps, CFG 1 (about 4.5x faster sampling than 30
steps at CFG 4). --lora-strength 0 with --steps 30 --cfg 4 gives the plain base model instead.
References are <image1>, <image2>, ... in the order given (up to 16). Without -r it does text-to-image.
By default the output takes the first reference's shape at about --resolution squared pixels; -W/-H override it.
Existing files are never overwritten. Arguments this script does not know are passed on to ComfyUI.
"""
import argparse
import os
import sys
import time

COMFY = "/opt/comfyui/ComfyUI"
MODELS = "/opt/comfyui/models"

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
ap.add_argument("-r", "--ref", action="append", default=[], help="reference image, repeatable")
ap.add_argument("-p", "--prompt", required=True)
ap.add_argument("--negative", default="blurry face, deformed face, asymmetric eyes, extra fingers, plastic skin, low quality, watermark, text")
ap.add_argument("-o", "--out", default="out.png", help="with --count > 1 the seed is added to the name")
ap.add_argument("-R", "--resolution", type=int, default=1024, help="references are resized to about this squared; 0 keeps their size")
ap.add_argument("-W", "--width", type=int, default=0)
ap.add_argument("-H", "--height", type=int, default=0)
ap.add_argument("-s", "--seed", type=int, default=42)
ap.add_argument("-n", "--count", type=int, default=1, help="images to make, seeds count up from --seed")
ap.add_argument("--steps", type=int, default=8)
ap.add_argument("--cfg", type=float, default=1.0)
ap.add_argument("--unet", default=f"{MODELS}/diffusion_models/qwen-image-2.1-UC-int8_convrot.safetensors")
ap.add_argument("--clip", default=f"{MODELS}/text_encoders/qwen3vl_8b_int8_convrot.safetensors")
ap.add_argument("--vae", default=f"{MODELS}/vae/qwen_image_2.1_vae_bf16.safetensors")
ap.add_argument("--lora", default="qwen-image-2.1/chatrlabs-omni-turbo-8step-fp32.safetensors",
                help="diffusion-model LoRA, a path or a name relative to models/loras; '' disables")
ap.add_argument("--lora-strength", type=float, default=1.0, help="diffusion-model LoRA strength; 0 skips it")
opt, comfy_args = ap.parse_known_args()
if bool(opt.width) != bool(opt.height):
    ap.error("give both --width and --height, or neither")
if opt.width % 32 or opt.height % 32 or opt.resolution % 32:
    ap.error("width, height and resolution must be multiples of 32")
if len(opt.ref) > 16:
    ap.error("at most 16 references")
if opt.lora and not os.path.isfile(opt.lora):
    named = os.path.join(MODELS, "loras", opt.lora)
    if os.path.isfile(named):
        opt.lora = named
for path in [*opt.ref, opt.unet, opt.clip, opt.vae, *([opt.lora] if opt.lora else [])]:
    if not os.path.isfile(path):
        ap.error(f"no such file: {path}")

sys.argv = [sys.argv[0], *comfy_args]
sys.path.insert(0, COMFY)
import comfy.options
comfy.options.enable_args_parsing()

import logging
logging.basicConfig(level=logging.INFO, format="%(message)s")
import numpy as np
import torch
from PIL import Image, ImageOps
import comfy.model_management
import comfy.sd
import comfy.utils
import nodes
from comfy_extras.nodes_qwen import TextEncodeQwenImage21

T0 = time.time()


def log(msg):
    peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0
    print(f"[{time.time() - T0:6.1f}s, peak {peak:.1f} GiB] {msg}", flush=True)


def load_image(path):
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return torch.from_numpy(np.array(img).astype(np.float32) / 255)[None]


def free_path(path):
    stem, ext = os.path.splitext(path)
    ext = ext or ".png"
    candidate, i = stem + ext, 1
    while os.path.exists(candidate):
        candidate, i = f"{stem}_{i}{ext}", i + 1
    return candidate


with torch.inference_mode():
    clip = comfy.sd.load_clip([opt.clip], clip_type=comfy.sd.CLIPType.QWEN_IMAGE)
    sd, meta = comfy.utils.load_torch_file(opt.vae, return_metadata=True)
    vae = comfy.sd.VAE(sd=sd, metadata=meta)
    del sd
    log("text encoder and VAE loaded")

    images = {f"image_{i}": load_image(p) for i, p in enumerate(opt.ref, 1)}
    positive, negative, latent = TextEncodeQwenImage21.execute(
        clip=clip, prompt=opt.prompt, negative_prompt=opt.negative, vae=vae,
        resolution=opt.resolution, images=images).result
    if opt.width:
        latent = {"samples": torch.zeros([1, 64, opt.height // 16, opt.width // 16],
                                         device=comfy.model_management.intermediate_device())}
    del clip
    log("prompt and references encoded")

    model = comfy.sd.load_diffusion_model(opt.unet)
    log("transformer loaded")
    if opt.lora and opt.lora_strength != 0:
        lora, lora_meta = comfy.utils.load_torch_file(opt.lora, safe_load=True, return_metadata=True)
        model, _ = comfy.sd.load_lora_for_models(model, None, lora, opt.lora_strength, 0, lora_metadata=lora_meta)
        del lora
        log(f"lora applied at {opt.lora_strength:g}: {opt.lora}")

    for seed in range(opt.seed, opt.seed + opt.count):
        out = nodes.common_ksampler(model, seed, opt.steps, opt.cfg, "euler", "simple", positive, negative, latent)[0]
        log(f"seed {seed} sampled")
        px = vae.decode(out["samples"])
        px = px.reshape(-1, *px.shape[-3:])[0][..., :3]  # the 2.1 VAE decodes RGBA
        stem, ext = os.path.splitext(opt.out)
        path = free_path(f"{stem}_s{seed}{ext}" if opt.count > 1 else opt.out)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        Image.fromarray((px.float().clamp(0, 1) * 255).round().byte().cpu().numpy()).save(path)
        log(f"saved {path}")

    del model, vae
    comfy.model_management.unload_all_models()
