"""ComfyUI API graphs, built in code.

h3()    the user's MiniMax H3 "2 pass, all modes" workflow
        (ComfyUI/user/default/workflows/minimax_h3_2pass_allmodes.json), node for node, with the same
        defaults: pass 1 res_multistep/simple with no CFG (BasicGuider); pass 2 = H3 3D latent upscaler,
        the same prompt and frames re-encoded at the new size, 4 steps at denoise 0.35 on the turbo LoRA.
        Only the branch for the shot's mode is built (no switch nodes, no dummy Load Image nodes).
qwen()  Qwen Image 2.1: TextEncodeQwenImage21 with up to 16 reference images (<image1>..), KSampler on an
        empty latent of the requested size (EmptyImage -> VAEEncode, the 64-channel latent).

Every model and LoRA comes from the caller; `missing_models()` checks the names against /object_info.
"""
from __future__ import annotations

SIZES = {  # pass-1 presets of the workflow, landscape (w, h); portrait swaps them
    "480p": (864, 480), "544p": (960, 544), "768p": (1344, 768),
}


def snap32(v: float) -> int:
    return max(32, int(round(v / 32)) * 32)


def pass1_size(render: dict) -> tuple[int, int]:
    res = render.get("pass1_resolution", "768p")
    if res == "custom":
        return snap32(render.get("custom_width", 1280)), snap32(render.get("custom_height", 720))
    w, h = SIZES.get(res, SIZES["768p"])
    if render.get("orientation") == "9:16":
        return h, w
    if render.get("orientation") == "custom":
        # custom aspect at about the preset's pixel count
        cw, ch = float(render.get("custom_width", 1280)), float(render.get("custom_height", 720))
        area = w * h
        scale = (area / (cw * ch)) ** 0.5
        return snap32(cw * scale), snap32(ch * scale)
    return w, h


def final_size(render: dict, pass2: bool | None = None) -> tuple[int, int]:
    w, h = pass1_size(render)
    on = render.get("pass2_enabled", True) if pass2 is None else pass2
    if on:
        s = float(render.get("pass2_scale", 1.0))
        return snap32(w * s), snap32(h * s)
    return w, h


def keyframe_size(render: dict) -> tuple[int, int]:
    mode = render.get("keyframe_size", "auto")
    if mode == "custom":
        return snap32(render.get("keyframe_width", 1344)), snap32(render.get("keyframe_height", 768))
    if mode == "pass1":
        return pass1_size(render)
    if mode == "final":
        return final_size(render)
    w, h = pass1_size(render)                      # auto: about 1 megapixel at the film's aspect
    scale = (1_048_576 / (w * h)) ** 0.5
    return snap32(w * scale), snap32(h * scale)


def output_size(render: dict) -> tuple[int, int]:
    """The film's size after the optional final resize."""
    w, h = final_size(render)
    target = {"1080p": 1080, "4k": 2160}.get(render.get("output_resize", "none"))
    if not target:
        return w, h
    short = min(w, h)
    scale = target / short
    return int(round(w * scale / 2) * 2), int(round(h * scale / 2) * 2)


class Graph:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.n = 0

    def add(self, class_type: str, title: str = "", **inputs) -> str:
        self.n += 1
        nid = str(self.n)
        self.nodes[nid] = {"class_type": class_type, "inputs": inputs, "_meta": {"title": title or class_type}}
        return nid


def _lora_chain(g: Graph, model, loras: list[dict], label: str):
    for i, l in enumerate(loras or []):
        if not l.get("enabled", True) or not l.get("name") or float(l.get("strength", 1.0)) == 0:
            continue
        nid = g.add("LoraLoaderModelOnly", f"{label} LoRA {i + 1}", model=model, lora_name=l["name"],
                    strength_model=float(l.get("strength", 1.0)))
        model = [nid, 0]
    return model


def _preview(g: Graph, model, previews: dict | None, label: str):
    if not previews or not previews.get("enabled"):
        return model, None
    nid = g.add("ModelPreviewOverrideKJ", f"Live preview ({label})", model=model,
                max_resolution=int(previews.get("max_resolution", 640)),
                jpeg_quality=int(previews.get("jpeg_quality", 80)), suppress_default_preview=True,
                preview_frames=int(previews.get("preview_frames", 8)), preview_fps=int(previews.get("preview_fps", 8)),
                tiny_vae=previews.get("tiny_vae", "taeh3.safetensors"))
    return [nid, 0], nid


def qwen(*, models: dict, prompt: str, negative: str, refs: list[str], width: int, height: int, steps: int,
         cfg: float, sampler: str, scheduler: str, seed: int, ref_resolution: int, prefix: str,
         extra_loras: list[dict] | None = None) -> tuple[dict, str]:
    """(graph, save node id). `refs` are LoadImage names (uploaded), in <image1>.. order."""
    g = Graph()
    unet = g.add("UNETLoader", "Qwen Image 2.1", unet_name=models["unet"], weight_dtype="default")
    clip = g.add("CLIPLoader", "Text encoder", clip_name=models["clip"], type=models.get("clip_type", "qwen_image"),
                 device="default")
    vae = g.add("VAELoader", "VAE", vae_name=models["vae"])
    model = _lora_chain(g, [unet, 0], list(extra_loras or []) + list(models.get("loras") or []), "image")
    enc_inputs = {"clip": [clip, 0], "prompt": prompt, "negative_prompt": negative, "vae": [vae, 0],
                  "resolution": int(ref_resolution)}
    for i, name in enumerate(refs[:16], 1):
        li = g.add("LoadImage", f"<image{i}>", image=name)
        enc_inputs[f"images.image_{i}"] = [li, 0]
    enc = g.add("TextEncodeQwenImage21", "Prompt", **enc_inputs)
    canvas = g.add("EmptyImage", "Canvas", width=snap32(width), height=snap32(height), batch_size=1, color=0)
    latent = g.add("VAEEncode", "Empty latent", pixels=[canvas, 0], vae=[vae, 0])
    ks = g.add("KSampler", "Sampler", model=model, seed=int(seed) % (2 ** 63), steps=int(steps), cfg=float(cfg),
               sampler_name=sampler, scheduler=scheduler, positive=[enc, 0], negative=[enc, 1],
               latent_image=[latent, 0], denoise=1.0)
    dec = g.add("VAEDecode", "Decode", samples=[ks, 0], vae=[vae, 0])
    save = g.add("SaveImage", "Save", images=[dec, 0], filename_prefix=prefix)
    return g.nodes, save


def qwen_edit(*, models: dict, kind: str, source: str, mask: str | None, refs: list[str], prompt: str, negative: str,
              src_size: tuple[int, int], steps: int, cfg: float, sampler: str, scheduler: str, seed: int,
              ref_resolution: int, strength: float, grow: int, feather: int, zoom: float, prefix: str,
              extra_loras: list[dict] | None = None, erase: bool = False,
              box: list[float] | None = None) -> tuple[dict, str]:
    """(graph, save node id): change part of a picture with the Qwen Image 2.1 model already used for keyframes.

    inpaint   the white part of `mask` is redone, the rest of the picture is copied back unchanged
    zoom_out  the picture is shrunk into the middle and the new border is painted (`zoom` > 1 = how much wider)
    zoom_in   a centred crop is scaled back up and redrawn at `strength` (same camera, closer)
    `refs` are LoadImage names for <image2>.. (<image1> is the picture being changed).
    erase (inpaint only): the painted area is smeared away (shrunk and enlarged = only soft colour is left) in the
    picture the model sees and starts from, so it cannot copy what was there; needed to remove things."""
    if kind not in ("inpaint", "zoom_out", "zoom_in"):
        raise ValueError(f"unknown edit {kind}")
    sw, sh = src_size
    w, h = snap32(sw), snap32(sh)
    g = Graph()
    unet = g.add("UNETLoader", "Qwen Image 2.1", unet_name=models["unet"], weight_dtype="default")
    clip = g.add("CLIPLoader", "Text encoder", clip_name=models["clip"], type=models.get("clip_type", "qwen_image"),
                 device="default")
    vae = g.add("VAELoader", "VAE", vae_name=models["vae"])
    model = _lora_chain(g, [unet, 0], list(extra_loras or []) + list(models.get("loras") or []), "image")
    src = g.add("LoadImage", "Picture to change", image=source)
    image, m, original = [src, 0], None, None
    if kind == "inpaint":
        if not mask:
            raise ValueError("inpaint needs a mask")
        lm = g.add("LoadImageMask", "Painted area", image=mask, channel="red")
        mi = g.add("MaskToImage", "Mask as image", mask=[lm, 0])
        ms = g.add("ImageScale", "Mask size", image=[mi, 0], upscale_method="bilinear", width=w, height=h,
                   crop="disabled")
        m = [g.add("ImageToMask", "Mask", image=[ms, 0], channel="red"), 0]
        if grow:
            m = [g.add("GrowMask", "Grow", mask=m, expand=int(grow), tapered_corners=True), 0]
        if feather:
            f = int(feather)
            m = [g.add("FeatherMask", "Feather", mask=m, left=f, top=f, right=f, bottom=f), 0]
        image = [g.add("ImageScale", "Picture size", image=image, upscale_method="lanczos", width=w, height=h,
                       crop="disabled"), 0]
        original = image
        if erase:
            small = g.add("ImageScale", "Smear (shrink)", image=image, upscale_method="area", width=max(8, w // 24),
                          height=max(8, h // 24), crop="disabled")
            smear = g.add("ImageScale", "Smear (enlarge)", image=[small, 0], upscale_method="bilinear", width=w,
                          height=h, crop="disabled")
            image = [g.add("ImageCompositeMasked", "Painted area smeared away", destination=image, source=[smear, 0],
                           x=0, y=0, resize_source=False, mask=m), 0]
    elif kind == "zoom_out":
        px, py = round(sw * (zoom - 1) / 2), round(sh * (zoom - 1) / 2)
        pad = g.add("ImagePadForOutpaint", "Add border", image=image, left=px, top=py, right=px, bottom=py,
                    feathering=int(feather))
        image = [g.add("ImageScale", "Picture size", image=[pad, 0], upscale_method="lanczos", width=w, height=h,
                       crop="disabled"), 0]
        mi = g.add("MaskToImage", "Border as image", mask=[pad, 1])
        ms = g.add("ImageScale", "Border size", image=[mi, 0], upscale_method="bilinear", width=w, height=h,
                   crop="disabled")
        m = [g.add("ImageToMask", "Border mask", image=[ms, 0], channel="red"), 0]
    else:       # zoom_in: a box (fractions x, y, w, h) or the centre at `zoom`
        if box:
            bx, by_, bw, bh = (float(v) for v in box)
            cw, ch = max(32, round(sw * bw)), max(32, round(sh * bh))
            cx, cy = min(max(0, round(sw * bx)), sw - cw), min(max(0, round(sh * by_)), sh - ch)
        else:
            cw, ch = max(32, round(sw / zoom)), max(32, round(sh / zoom))
            cx, cy = (sw - cw) // 2, (sh - ch) // 2
        crop = g.add("ImageCrop", "Closer crop", image=image, width=cw, height=ch, x=cx, y=cy)
        image = [g.add("ImageScale", "Picture size", image=[crop, 0], upscale_method="lanczos", width=w, height=h,
                       crop="disabled"), 0]
    enc_inputs = {"clip": [clip, 0], "prompt": prompt, "negative_prompt": negative, "vae": [vae, 0],
                  "resolution": int(ref_resolution), "images.image_1": image}
    for i, name in enumerate(refs[:15], 2):
        enc_inputs[f"images.image_{i}"] = [g.add("LoadImage", f"<image{i}>", image=name), 0]
    enc = g.add("TextEncodeQwenImage21", "Prompt", **enc_inputs)
    latent = g.add("VAEEncode", "Picture latent", pixels=image, vae=[vae, 0])
    lat = [latent, 0]
    denoise = 1.0 if kind == "zoom_out" else float(strength)
    if m is not None:
        model = [g.add("DifferentialDiffusion", "Soft edges", model=model), 0]
        lat = [g.add("SetLatentNoiseMask", "Only the marked area", samples=lat, mask=m), 0]
    ks = g.add("KSampler", "Sampler", model=model, seed=int(seed) % (2 ** 63), steps=int(steps), cfg=float(cfg),
               sampler_name=sampler, scheduler=scheduler, positive=[enc, 0], negative=[enc, 1], latent_image=lat,
               denoise=denoise)
    dec = [g.add("VAEDecode", "Decode", samples=[ks, 0], vae=[vae, 0]), 0]
    if m is not None:      # everything outside the marked area is the original picture again
        dec = [g.add("ImageCompositeMasked", "Keep the rest", destination=original if kind == "inpaint" else image,
                     source=dec, x=0, y=0,
                     resize_source=False, mask=m), 0]
    save = g.add("SaveImage", "Save", images=dec, filename_prefix=prefix)
    return g.nodes, save


IDEOGRAM_KINDS = ("inpaint", "instruct", "zoom_out", "zoom_in", "refine")


def ideogram_caption(text: str, keep: str = "") -> str:
    """An Ideogram 4.6 edit caption written by us instead of the magic prompt (the DiT only reads this JSON)."""
    import json
    keep = keep or "every person's face, identity, body, clothing and pose, the place, the light and the framing"
    cap = {"instruction_caption": {
        "high_level_instruction": text,
        "content_change_instructions": [{"type": "obj", "desc": text}],
        "content_that_stay_the_same": [{"type": "obj", "desc": f"Everything not named in the instruction: {keep}."}],
        "style_change_instructions": [],
        "style_that_stay_the_same": [{"type": "style", "desc": "The same rendering style, colours, lighting and "
                                                                "camera as the original picture."}]}}
    return json.dumps(cap, ensure_ascii=False, separators=(",", ":"))


def ideogram_edit(*, models: dict, kind: str, source: str, mask: str | None, refs: list[str], prompt: str,
                  src_size: tuple[int, int], seed: int, prefix: str, steps: int = 12, magic: bool = True,
                  strength: float = 1.0, grow: int = 16, feather: int = 12, zoom: float = 1.3,
                  box: list[float] | None = None, snapback: bool = True,
                  extra_loras: list[dict] | None = None) -> tuple[dict, str, str | None]:
    """(graph, save node id, caption node id | None): edit a picture with Ideogram 4.6 Dev (ComfyUI core nodes, the
    official 'Image Edit' / 'Inpaint' templates node for node).

    The picture (and `refs`, e.g. a character sheet) go both to the magic prompt (Qwen3-VL + its LoRA, which turns
    the instruction into the JSON edit caption) and to ReferenceMultiLatent. `magic=False` sends ideogram_caption().
    inpaint   only the white part of `mask` is redrawn (SetLatentNoiseMask), snapback keeps the rest
    instruct  no mask: the model changes what the instruction names; snapback restores every pixel it left alone
    zoom_out  the picture is shrunk into the middle and the new border is painted
    zoom_in   a crop (`box` = [x, y, w, h] as fractions, else the centre at `zoom`) is scaled up and redrawn
    refine    the whole picture is redrawn at `strength` (sharpen a blurry capture, an upscaled crop)"""
    if kind not in IDEOGRAM_KINDS:
        raise ValueError(f"unknown edit {kind}")
    sw, sh = src_size
    w, h = snap32(sw), snap32(sh)
    g = Graph()
    unet = g.add("UNETLoader", "Ideogram 4.6", unet_name=models["unet"], weight_dtype="default")
    clip = g.add("CLIPLoader", "Qwen3-VL text encoder", clip_name=models["clip"],
                 type=models.get("clip_type", "ideogram4"), device="default")
    vae = g.add("VAELoader", "VAE", vae_name=models["vae"])
    model = _lora_chain(g, [unet, 0], list(extra_loras or []) + list(models.get("loras") or []), "edit")
    src = g.add("LoadImage", "Picture to change", image=source)
    original = [g.add("ImageScale", "Picture size", image=[src, 0], upscale_method="lanczos", width=w, height=h,
                      crop="disabled"), 0]
    image, m = original, None
    if kind == "inpaint":
        if not mask:
            raise ValueError("inpaint needs a mask")
        lm = g.add("LoadImageMask", "Painted area", image=mask, channel="red")
        mi = g.add("MaskToImage", "Mask as image", mask=[lm, 0])
        ms = g.add("ImageScale", "Mask size", image=[mi, 0], upscale_method="bilinear", width=w, height=h,
                   crop="disabled")
        m = [g.add("ImageToMask", "Mask", image=[ms, 0], channel="red"), 0]
        if grow:
            m = [g.add("GrowMask", "Grow", mask=m, expand=int(grow), tapered_corners=True), 0]
        if feather:
            f = int(feather)
            m = [g.add("FeatherMask", "Feather", mask=m, left=f, top=f, right=f, bottom=f), 0]
    elif kind == "zoom_out":
        px, py = round(sw * (zoom - 1) / 2), round(sh * (zoom - 1) / 2)
        pad = g.add("ImagePadForOutpaint", "Add border", image=[src, 0], left=px, top=py, right=px, bottom=py,
                    feathering=int(feather))
        image = original = [g.add("ImageScale", "Padded size", image=[pad, 0], upscale_method="lanczos", width=w,
                                  height=h, crop="disabled"), 0]
        mi = g.add("MaskToImage", "Border as image", mask=[pad, 1])
        ms = g.add("ImageScale", "Border size", image=[mi, 0], upscale_method="bilinear", width=w, height=h,
                   crop="disabled")
        m = [g.add("ImageToMask", "Border mask", image=[ms, 0], channel="red"), 0]
        if grow:          # repaint a strip of the old edge too, so the join leaves no line
            m = [g.add("GrowMask", "Grow into the picture", mask=m, expand=int(grow) * 2, tapered_corners=True), 0]
    elif kind == "zoom_in":
        if box:
            bx, by_, bw, bh = (float(v) for v in box)
            cw, ch = max(32, round(sw * bw)), max(32, round(sh * bh))
            cx, cy = min(max(0, round(sw * bx)), sw - cw), min(max(0, round(sh * by_)), sh - ch)
        else:
            cw, ch = max(32, round(sw / zoom)), max(32, round(sh / zoom))
            cx, cy = (sw - cw) // 2, (sh - ch) // 2
        crop = g.add("ImageCrop", "Closer crop", image=[src, 0], width=cw, height=ch, x=cx, y=cy)
        image = original = [g.add("ImageScale", "Crop enlarged", image=[crop, 0], upscale_method="lanczos", width=w,
                                  height=h, crop="disabled"), 0]
    pictures = [image] + [[g.add("LoadImage", f"reference {i}", image=name), 0] for i, name in enumerate(refs[:4], 2)]
    caption = None
    if magic:
        lora = g.add("LoraLoader", "Magic prompt LoRA", model=[unet, 0], clip=[clip, 0],
                     lora_name=models["magic_lora"], strength_model=0.0, strength_clip=1.0)
        size = g.add("GetImageSize", "Size", image=image)
        mp = {"clip": [lora, 1], "prompt": prompt, "seed": int(seed) % (2 ** 63), "max_length": 8192,
              "temperature": 0.7, "top_k": 20, "top_p": 0.8, "width": [size, 0], "height": [size, 1]}
        for i, pic in enumerate(pictures, 1):
            mp[f"images.image{i}"] = pic
        magic_node = g.add("Ideogram46MagicPrompt", "Magic prompt (edit caption)", **mp)
        caption = g.add("PreviewAny", "Caption", source=[magic_node, 0])
        text = [magic_node, 0]
    else:
        text = ideogram_caption(prompt)
    enc = g.add("CLIPTextEncode", "Caption (no LoRA)", clip=[clip, 0], text=text)
    rl = {"positive": [enc, 0], "vae": [vae, 0], "resolution": "keep resolution"}
    for i, pic in enumerate(pictures):
        rl[f"images.image{i}"] = pic
    ref = g.add("ReferenceMultiLatent", "Reference latents", **rl)
    sigmas = [g.add("Ideogram4Scheduler", "Ideogram 4.6 schedule", steps=int(steps), width=w, height=h, mu=1.25,
                    std=2.25, alpha=0.25), 0]
    if kind == "instruct":
        latent = [ref, 2]
    else:
        latent = [g.add("VAEEncode", "Picture latent", pixels=image, vae=[vae, 0]), 0]
        if m is not None:
            latent = [g.add("SetLatentNoiseMask", "Only the marked area", samples=latent, mask=m), 0]
        elif float(strength) < 1.0:
            sigmas = [g.add("SplitSigmasDenoise", "Redraw strength", sigmas=sigmas, denoise=float(strength)), 1]
    guider = g.add("BasicGuider", "Guider", model=model, conditioning=[ref, 0])
    sampler = g.add("KSamplerSelect", "Sampler", sampler_name="euler")
    noise = g.add("RandomNoise", "Noise", noise_seed=int(seed) % (2 ** 63))
    ks = g.add("SamplerCustomAdvanced", "Sample", noise=[noise, 0], guider=[guider, 0], sampler=[sampler, 0],
               sigmas=sigmas, latent_image=latent)
    out = [g.add("VAEDecode", "Decode", samples=[ks, 0], vae=[vae, 0]), 0]
    if snapback and kind in ("inpaint", "instruct", "zoom_out"):
        sb = {"image": out, "reference": original, "change_threshold": 15.0, "blur": 8.0, "feather": 60.0,
              "shade_match": True}
        if m is not None:
            sb["mask"] = m
        out = [g.add("Ideogram46Snapback", "Snapback (unchanged pixels stay)", **sb), 0]
    save = g.add("SaveImage", "Save", images=out, filename_prefix=prefix)
    return g.nodes, save, caption


def h3(*, mode: str, prompt: str, frames: int, width: int, height: int, first: str | None, last: str | None,
       refs: list[str], p1: dict, p2: dict, render: dict, seed: int, seed2: int, previews: dict | None,
       prefix: str, fps: int = 24, tail: str | None = None,
       mids: list[tuple[str, int]] | None = None, audios: list[str] | None = None) -> tuple[dict, str, dict]:
    """(graph, save node id, {preview node id: 'pass 1' | 'pass 2'}).

    `audios` (up to 3) are voice samples, <Audio 1>.. in the prompt: each speaker keeps their voice from clip to clip.

    mode 'chain' continues the previous clip: `tail` is its last frames (an uploaded .mp4 with its sound, or a
    still image), pinned at frame 0 of this clip; `refs` are character sheets for people new to the shot.
    Any mode may also carry `refs` (character sheets) next to its first frame."""
    if mode not in ("t2va", "i2va", "fl2va", "ref2va", "chain"):
        raise ValueError(f"unknown mode {mode}")
    g = Graph()
    labels: dict[str, str] = {}
    unet1 = g.add("UNETLoader", "Load MiniMax H3 model", unet_name=p1["unet"], weight_dtype="default")
    clip = g.add("CLIPLoader", "Load text encoder", clip_name=p1["clip"], type=p1.get("clip_type", "minimax"),
                 device="default")
    vae = g.add("VAELoader", "Load video VAE", vae_name=p1["vae"])
    avae = g.add("VAELoader", "Load audio VAE", vae_name=p1["audio_vae"])
    chain1 = _lora_chain(g, [unet1, 0], p1.get("loras"), "pass 1")
    model1, pv1 = _preview(g, chain1, previews, "pass 1")
    if pv1:
        labels[pv1] = "pass 1"

    img_first = g.add("LoadImage", "First frame", image=first) if mode in ("i2va", "fl2va") else None
    img_last = g.add("LoadImage", "Last frame", image=last) if mode == "fl2va" or (mode == "chain" and last) else None
    ref_nodes = [g.add("LoadImage", f"Reference picture {i + 1}", image=r) for i, r in enumerate(refs[:9])]
    mid_nodes = [(g.add("LoadImage", f"Frame at {i}", image=m), i) for m, i in mids or []]
    audio_nodes = [g.add("LoadAudio", f"Voice sample {i + 1}", audio=a) for i, a in enumerate((audios or [])[:3])]
    tail_images = tail_audio = None
    if mode == "chain":
        if not tail:
            raise ValueError("chain needs the previous clip's tail")
        if tail.lower().endswith((".mp4", ".webm", ".mov", ".mkv")):
            lv = g.add("LoadVideo", "Previous clip (last frames)", file=tail)
            comp = g.add("GetVideoComponents", "Tail frames and sound", video=[lv, 0])
            tail_images, tail_audio = [comp, 0], [comp, 1]
        else:
            tail_images = [g.add("LoadImage", "Previous clip (last frame)", image=tail), 0]
    if mode in ("i2va", "fl2va") and not first:
        raise ValueError(f"{mode} needs a first frame")
    if mode == "fl2va" and not last:
        raise ValueError("fl2va needs a last frame")

    def encode(w: int, h: int, title: str):
        inputs = {"clip": [clip, 0], "vae": [vae, 0], "audio_vae": [avae, 0], "prompt": prompt, "width": w,
                  "height": h, "length": int(frames), "ref_image_size": render.get("ref_image_size", "match")}
        for i, rn in enumerate(ref_nodes):
            inputs[f"ref_images.ref_image_{i}"] = [rn, 0]
        for i, an in enumerate(audio_nodes):
            inputs[f"ref_audios.ref_audio_{i}"] = [an, 0]
        enc = g.add("MiniMaxH3ReferenceToVideo", title, **inputs)
        positive = [enc, 0]
        if tail_images:
            guide = {"positive": positive, "latent": [enc, 1], "vae": [vae, 0], "audio_vae": [avae, 0],
                     "image": tail_images, "frame_idx": 0}
            if tail_audio:
                guide["audio"] = tail_audio
            positive = [g.add("MiniMaxH3AddGuide", f"Continue from the previous clip ({title})", **guide), 0]
        if img_first:
            positive = [g.add("MiniMaxH3AddGuide", f"Pin first frame ({title})", positive=positive,
                              latent=[enc, 1], vae=[vae, 0], audio_vae=[avae, 0], image=[img_first, 0],
                              frame_idx=0), 0]
        for node, idx in mid_nodes:
            positive = [g.add("MiniMaxH3AddGuide", f"Pin frame {idx} ({title})", positive=positive,
                              latent=[enc, 1], vae=[vae, 0], audio_vae=[avae, 0], image=[node, 0],
                              frame_idx=int(idx)), 0]
        if img_last:
            positive = [g.add("MiniMaxH3AddGuide", f"Pin last frame ({title})", positive=positive,
                              latent=[enc, 1], vae=[vae, 0], audio_vae=[avae, 0], image=[img_last, 0],
                              frame_idx=-1), 0]
        return positive, [enc, 1]

    positive1, latent1 = encode(width, height, "Prompt (pass 1)")
    sampler = g.add("KSamplerSelect", "Sampler", sampler_name=render.get("sampler", "res_multistep"))
    guider1 = g.add("BasicGuider", "Guider (pass 1)", model=model1, conditioning=positive1)
    sched1 = g.add("BasicScheduler", "Schedule (pass 1)", model=model1, scheduler=render.get("scheduler", "simple"),
                   steps=int(render.get("pass1_steps", 20)), denoise=1.0)
    noise1 = g.add("RandomNoise", "Noise (pass 1)", noise_seed=int(seed) % (2 ** 63))
    sample1 = g.add("SamplerCustomAdvanced", "Sample (pass 1)", noise=[noise1, 0], guider=[guider1, 0],
                    sampler=[sampler, 0], sigmas=[sched1, 0], latent_image=latent1)
    out_latent = [sample1, 0]

    if p2.get("enabled"):
        w2, h2 = snap32(width * float(p2.get("scale", 1.0))), snap32(height * float(p2.get("scale", 1.0)))
        if p2.get("unet") and p2["unet"] != p1["unet"]:
            base2 = [g.add("UNETLoader", "Load MiniMax H3 model (pass 2)", unet_name=p2["unet"],
                           weight_dtype="default"), 0]
            base2 = _lora_chain(g, base2, p1.get("loras") if p2.get("inherit_loras", True) else [], "pass 2 (from 1)")
        else:
            base2 = chain1 if p2.get("inherit_loras", True) else [unet1, 0]
        chain2 = _lora_chain(g, base2, p2.get("loras"), "pass 2")
        model2, pv2 = _preview(g, chain2, previews, "pass 2")
        if pv2:
            labels[pv2] = "pass 2"
        up_model = g.add("LatentUpscaleModelLoader", "Load latent upscaler", model_name=p2["upscaler"])
        up = g.add("MiniMaxH3LatentUpscaleWithModel", "Upscale latent", model=[up_model, 0], samples=out_latent,
                   width=w2, height=h2)
        positive2, _ = encode(w2, h2, "Prompt (pass 2)")
        guider2 = g.add("BasicGuider", "Guider (pass 2)", model=model2, conditioning=positive2)
        sched2 = g.add("BasicScheduler", "Refine schedule (pass 2)", model=model2,
                       scheduler=render.get("scheduler", "simple"), steps=int(p2.get("steps", 4)),
                       denoise=float(p2.get("denoise", 0.35)))
        noise2 = g.add("RandomNoise", "Noise (pass 2)", noise_seed=int(seed2) % (2 ** 63))
        sample2 = g.add("SamplerCustomAdvanced", "Refine (pass 2)", noise=[noise2, 0], guider=[guider2, 0],
                        sampler=[sampler, 0], sigmas=[sched2, 0], latent_image=[up, 0])
        out_latent = [sample2, 0]

    dec = g.add("VAEDecode", "Decode video", samples=out_latent, vae=[vae, 0])
    adec = g.add("VAEDecodeAudio", "Decode audio", samples=out_latent, vae=[avae, 0])
    video = g.add("CreateVideo", "Create video", images=[dec, 0], audio=[adec, 0], fps=float(fps),
                  bit_depth="auto", color_space="sRGB", chroma_subsampling="auto", codec="none")
    save = g.add("SaveVideo", "Save video", video=[video, 0], filename_prefix=prefix, format="auto",
                 **{"format.codec": "auto"})
    return g.nodes, save, labels


# --------------------------------------------------------------------------------------------- validation
_CHECKED = {  # class_type -> inputs that name a model file
    "UNETLoader": ("unet_name",), "CLIPLoader": ("clip_name",), "VAELoader": ("vae_name",),
    "LoraLoaderModelOnly": ("lora_name",), "LoraLoader": ("lora_name",), "LatentUpscaleModelLoader": ("model_name",),
    "ModelPreviewOverrideKJ": ("tiny_vae",),
}


def missing_models(graph: dict, object_info: dict) -> list[str]:
    """'<title>: <name>' for every model file the graph names that ComfyUI doesn't list (empty = all present),
    plus node types ComfyUI doesn't have."""
    out = []
    for node in graph.values():
        ct = node["class_type"]
        if ct not in object_info:
            out.append(f"node type {ct} is not installed in ComfyUI")
            continue
        spec = object_info[ct]["input"]
        for field in _CHECKED.get(ct, ()):
            value = node["inputs"].get(field)
            allowed = None
            for sect in ("required", "optional"):
                v = spec.get(sect, {}).get(field)
                if v:
                    allowed = v[0] if isinstance(v[0], list) else (v[1].get("options") if v[0] == "COMBO" else None)
            if allowed is not None and value not in allowed:
                out.append(f"{node['_meta']['title']}: {value} is not in ComfyUI's list")
    return out


# ============================================================================================ sound
def separate(*, audio: str, model: str, prefix: str) -> tuple[dict, str, str]:
    """Split a sound into voices and everything else (MelBandRoFormer). (graph, voices save id, rest save id)."""
    g = Graph()
    src = g.add("LoadAudio", "Clip sound", audio=audio)
    m = g.add("MelBandRoFormerModelLoader", "Separator", model_name=model)
    sep = g.add("MelBandRoFormerSampler", "Separate voices", model=[m, 0], audio=[src, 0])
    v = g.add("SaveAudio", "Voices", audio=[sep, 0], filename_prefix=f"{prefix}_voices")
    r = g.add("SaveAudio", "Without voices", audio=[sep, 1], filename_prefix=f"{prefix}_rest")
    return g.nodes, v, r


def tts(*, text: str, seed: int, prefix: str, voice: dict | None = None, reference: str | None = None,
        lang: str = "Auto", speed: float = 1.0, steps: int = 32) -> tuple[dict, str]:
    """Narration with OmniVoice (TTS-Audio-Suite). voice["kind"]:
      design  a new voice from gender / age / pitch / style / accent and free words (age 'child' works);
      clone   the voice of `reference` (an uploaded audio file), whose words are voice["ref_text"];
      library one of the suite's example voices (voice["library"])."""
    v = voice or {}
    kind = v.get("kind", "design")
    g = Graph()
    engine = dict(model_variant="OmniVoice", device="auto", language=lang or "Auto", num_step=int(steps),
                  guidance_scale=2.0, t_shift=0.1, speed=float(speed), duration=0.0, dtype="auto",
                  denoise=True, preprocess_prompt=True, postprocess_output=True,
                  mode="Voice Design" if kind == "design" else "Text to Speech")
    eng = g.add("OmniVoiceEngineNode", "OmniVoice", **engine)
    if kind == "design":
        # voice design runs through the suite's Voice Designer node: it speaks `text` in the described voice
        b = g.add("OmniVoiceInstructionBuilderNode", "Voice description",
                  **{k: v.get(k) or "None" for k in ("gender", "age", "pitch", "style", "accent")},
                  dialect="None", output_language="English", instruct_text="")   # OmniVoice takes only its listed words
        gen = g.add("UnifiedVoiceDesignerNode", "Narration (designed voice)", TTS_engine=[eng, 0], reference_text=text,
                    seed=int(seed), voice_instruction=[b, 0])
        save = g.add("SaveAudio", "Save narration", audio=[gen, 1], filename_prefix=prefix)
        return g.nodes, save
    inputs = dict(TTS_engine=[eng, 0], text=text, narrator_voice="none", seed=int(seed), enable_chunking=True,
                  max_chars_per_chunk=400, chunk_combination_method="auto", silence_between_chunks_ms=100,
                  enable_audio_cache=False, batch_size=0)
    if kind == "clone" and reference:
        ref = g.add("LoadAudio", "Voice reference", audio=reference)
        cv = g.add("CharacterVoicesNode", "Voice to copy", voice_name="none", reference_text=v.get("ref_text", ""),
                   trim_start=0.0, trim_end=0.0, customized=False, opt_audio_input=[ref, 0])
        inputs["opt_narrator"] = [cv, 0]
    elif kind == "library" and v.get("library"):
        inputs["narrator_voice"] = v["library"]
    gen = g.add("UnifiedTTSTextNode", "Narration", **inputs)
    save = g.add("SaveAudio", "Save narration", audio=[gen, 0], filename_prefix=prefix)
    return g.nodes, save


# MMAudio's Synchformer needs 16 frames at 25 fps (0.64 s). A shorter request leaves it no segment and the job dies
# with "cannot reshape tensor of 0 elements". We generate at least this much; the mix cuts it to the wanted length.
SFX_MIN_S = 0.7


def sfx(*, prompt: str, negative: str, duration: float, models: dict, seed: int, prefix: str,
        video: str | None = None) -> tuple[dict, str]:
    """A sound effect from a prompt (MMAudio); with `video` (an uploaded clip) it follows the picture.
    The sound is at least SFX_MIN_S long, and `video` must be too (MMAudio shortens the sound to the picture)."""
    duration = max(float(duration), SFX_MIN_S)
    g = Graph()
    model = g.add("MMAudioModelLoader", "MMAudio", mmaudio_model=models["sfx_model"], base_precision="fp16")
    feats = g.add("MMAudioFeatureUtilsLoader", "MMAudio features", vae_model=models["sfx_vae"],
                  synchformer_model=models["sfx_synchformer"], clip_model=models["sfx_clip"], mode="44k",
                  precision="fp16")
    inputs = dict(mmaudio_model=[model, 0], feature_utils=[feats, 0], duration=float(duration),
                  steps=int(models.get("sfx_steps", 25)), cfg=float(models.get("sfx_cfg", 4.5)), seed=int(seed),
                  prompt=prompt, negative_prompt=negative, mask_away_clip=video is None, force_offload=True)
    if video:
        frames = g.add("VHS_LoadVideo", "Picture", video=video, force_rate=25, custom_width=0, custom_height=0,
                       frame_load_cap=0, skip_first_frames=0, select_every_nth=1, format="None")
        inputs["images"] = [frames, 0]
    gen = g.add("MMAudioSampler", "Sound effect", **inputs)
    save = g.add("SaveAudio", "Save sound effect", audio=[gen, 0], filename_prefix=prefix)
    return g.nodes, save


def revoice(*, source: str, reference: str, passes: int, prefix: str, engine: dict | None = None
            ) -> tuple[dict, str]:
    """Voice conversion (ChatterBox VC): `source` speech keeps its words and timing, takes `reference`'s voice."""
    e = engine or {}
    g = Graph()
    src = g.add("LoadAudio", "Speech to convert", audio=source)
    ref = g.add("LoadAudio", "Voice reference", audio=reference)
    eng = g.add("ChatterBoxEngineNode", "ChatterBox", language=e.get("language", "English"), device="auto",
                exaggeration=float(e.get("exaggeration", 0.5)), temperature=float(e.get("temperature", 0.8)),
                cfg_weight=float(e.get("cfg_weight", 0.5)), crash_protection_template="hmm ,, {seg} hmm ,,")
    vc = g.add("UnifiedVoiceChangerNode", "Re-voice", TTS_engine=[eng, 0], source_audio=[src, 0],
               narrator_target=[ref, 0], refinement_passes=int(passes), max_chunk_duration=30, chunk_method="smart")
    save = g.add("SaveAudio", "Save re-voiced speech", audio=[vc, 0], filename_prefix=prefix)
    return g.nodes, save
