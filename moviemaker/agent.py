"""The agent: story or hint -> plan -> refs -> keyframes (+ review) -> clips -> '<Film Title>.mp4'.

Every output carries a signature of everything that made it (prompt, models, LoRAs, sizes, seeds, the
signatures of its inputs). A stage redoes exactly the outputs whose signature changed, so editing a shot, a
setting or a model redoes only what depends on it, and `impact()` can say what a change will redo before it
is applied. Pinned outputs (approved, uploaded by the user, or made by a one-off redo) are kept unless their
size changes. Old versions are never overwritten: every output file carries its signature in its name.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import queue
import random
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import guides as G
from . import assemble as asm
from . import config, dialogue, poses, rating, resources, series as SR, sound, subtitles, workflows
from .comfy import Cancelled, Comfy, ComfyError
from .gpu import GPUBusy, Manager, session
from .keyframes import (GraphRefused, edit_job, edit_prompt, ideogram_job, ideogram_prompt, blocking_text, character_prompt, is_contact, image_job, keyframe_prompt, keyframe_refs,
                        location_prompt, reverse_location_prompt, REV, end_keyframe_prompt, end_text, face_sheet, prop_prompt, reveals, changed_clothes)
from .llm import LLMAborted, LLMError, LLMRefused, client
from .planner import Guides, make_plan, needs_story, required_block, write_series_bible, write_story
from .project import Project, film_filename, file_hash, sig, unique_path
from .resources import ResourceLow

log = logging.getLogger("moviemaker.agent")
from .render import (clip_job, clip_mode, next_shot, patch_job, poster, ref2va_prompt, shot_start,
                     video_cast_prompt, voice_prompt)
from .reviewer import Op, classify, director, review_keyframe
from .schema import CameraAngle, Plan, Shot, end_blocking, frames_for, plan_problems

Emit = Callable[[str, str, dict], None]   # (project id, kind, data)


class Stop(Exception):
    """Paused, cancelled or waiting at a checkpoint (not an error)."""

    def __init__(self, status: str, message: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message


class Refused(Exception):
    def __init__(self, message: str, sticky: bool = False):
        super().__init__(message)
        self.sticky = sticky


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# =========================================================================================== specs
def _seed(data: dict, target: str) -> tuple[int, str]:
    """(seed, the seed's part of the signature)."""
    off = int(data.get("seed_offsets", {}).get(target, 0))
    if data["render"].get("seed_mode") == "random":
        return random.randrange(2 ** 31), f"random:{off}"
    base = int(data["render"].get("base_seed", 1234))
    return (base + int(_h(target)[:8], 16) + off * 7919) % (2 ** 31), f"fixed:{base}:{off}"


def stage_models(data: dict, stage: str, shot: Shot | None = None, once: dict | None = None) -> dict:
    m = copy.deepcopy(data["models"][stage])
    ov = getattr(shot.overrides, f"{stage}_models", None) if shot is not None and hasattr(
        shot.overrides, f"{stage}_models") else None
    for src in (ov.model_dump() if ov else None, (once or {}).get(stage)):
        if src:
            if src.get("unet"):
                m["unet"] = src["unet"]
            if src.get("loras") is not None:
                m["loras"] = src["loras"]
    return m


def _grey_left(picture: Path, mask: Path | None) -> float:
    """The share of the mask's white area that is still the plain grey (128) the repaint was given."""
    if mask is None or not picture.is_file():
        return 0.0
    import numpy as np
    from PIL import Image
    with Image.open(picture) as im, Image.open(mask) as mk:
        a = np.asarray(im.convert("RGB"), dtype=np.int16)
        m = np.asarray(mk.convert("L").resize(im.size)) > 127
    if not m.any():
        return 0.0
    return float((np.abs(a - 128).max(axis=2) < 6)[m].mean())


def edit_models(data: dict, settings: dict) -> dict:
    """The image-edit engine and its models: the project's own (films made since it existed) over Settings."""
    m = copy.deepcopy(settings.get("models", {}).get("edit") or config.default_edit_models())
    for k, v in (data.get("models", {}).get("edit") or {}).items():
        m[k] = copy.deepcopy(v)
    for k, v in config.default_edit_models().items():
        m.setdefault(k, v)
    return m


def _image_extra_loras(data: dict) -> list[dict]:
    if data["render"].get("qwen_turbo"):
        t = data["models"].get("qwen_turbo_lora") or {}
        if t.get("name"):
            return [{"name": t["name"], "strength": float(t.get("strength", 1.0)), "enabled": True}]
    return []


def _triggers(loras: list[dict], library: dict) -> str:
    words = [library.get(l["name"], {}).get("triggers", "").strip() for l in loras if l.get("enabled", True)]
    return ", ".join(w for w in words if w)


def is_current(entry: dict | None, spec: dict, pdir: Path) -> bool:
    if not entry or not entry.get("file") or not (pdir / entry["file"]).is_file():
        return False
    if entry.get("series"):       # a series picture copied into an episode: the series decides its size
        return True
    if entry.get("pinned") or entry.get("user"):
        return entry.get("hard") == spec["hard"]
    return entry.get("sig") == spec["sig"]


def _dep_sig(entry: dict | None, spec: dict, pdir: Path, with_file: bool = False) -> str:
    """The signature downstream outputs depend on: the kept output's when it is current, else the new one's.

    with_file adds the kept file's name, so a picked candidate or a patched clip makes what follows stale. Only for
    stages whose dependants are made in a later stage (keyframe → clip, clip → film): references and keyframes
    are made in the same rounds, where a keyframe's signature must not change once its references exist."""
    if is_current(entry, spec, pdir):
        return f"{entry.get('sig')}|{entry.get('file')}" if with_file else entry.get("sig") or spec["sig"]
    return spec["sig"]


def _qwen(r: dict) -> tuple:
    return (int(r.get("qwen_steps", 30)), float(r.get("qwen_cfg", 4.0)), r.get("qwen_sampler", "euler"),
            r.get("qwen_scheduler", "simple"), int(r.get("qwen_ref_resolution", 1024)))


def face_sheets(r: dict) -> bool:
    """The sheets are face close-ups; the prompts say the body and the clothes (a project without the key: no)."""
    return r.get("character_sheet") == "face"


def ref_specs(data: dict, plan: Plan, settings: dict, pdir: Path, once: dict | None = None) -> dict:
    """The character sheets and location plates a plan (or a series bible) needs: key -> spec."""
    r = data["render"]
    lib = settings.get("lora_library", {})
    once = once or {}
    out = {}
    neg = r.get("qwen_negative", "")
    q = _qwen(r)
    extra = _image_extra_loras(data)
    for kind, items in (("character", plan.characters), ("location", plan.locations),
                        ("prop", getattr(plan, "props", []))):
        for it in items:
            key = f"{kind}:{it.id}"
            o = once.get(key, {})
            stage = "location" if kind == "prop" else kind          # an object is painted with the place models
            models = stage_models(data, stage, once=o.get("models"))
            prompt = (character_prompt(plan, it, int(r.get("prompt_rev", 1)), bool(r.get("ref_look_only")),
                                       face_sheets(r))
                      if kind == "character"
                      else location_prompt(plan, it) if kind == "location" else prop_prompt(plan, it))
            prompt = "\n".join(x for x in (prompt, _triggers(models["loras"] + extra, lib)) if x)
            size = (1024, 1024) if kind in ("character", "prop") else workflows.keyframe_size(r)
            seed, seed_sig = _seed(data, key)
            spec = {"key": key, "kind": kind, "id": it.id, "label": it.name, "prompt": prompt, "models": models,
                    "extra_loras": extra, "size": size, "seed": seed, "q": q, "negative": neg}
            spec["sig"] = sig("ref", prompt, models, extra, size, q, neg, seed_sig)
            spec["hard"] = sig(size)
            entry = data["refs"].get(key)
            spec["current"] = is_current(entry, spec, pdir)
            spec["dep"] = _dep_sig(entry, spec, pdir)
            out[key] = spec
            if kind == "location" and int(r.get("location_views", 1) or 1) >= 2:
                out[key + REV] = _reverse_spec(data, it, spec, pdir, once)
    return out


def _reverse_spec(data: dict, loc, front: dict, pdir: Path, once: dict) -> dict:
    """A place's second picture: its first one turned round (Qwen multi-angle LoRA), made right after it. It follows
    the first picture's signature, and also its file when that one was uploaded, edited or picked by hand."""
    r = data["render"]
    key = front["key"] + REV
    models = stage_models(data, "location", once=once.get(key, {}).get("models"))
    lora = data["models"].get("reangle_lora") or {}
    if lora.get("name"):
        models = dict(models, loras=list(models["loras"]) + [{"name": lora["name"], "enabled": True,
                                                              "strength": float(lora.get("strength", 1.0))}])
    q = _qwen(r)
    turbo = bool(r.get("qwen_turbo"))
    kq = q if turbo else (int(r.get("reangle_steps", 30)), float(r.get("reangle_cfg", 3.0)), "euler", "simple", q[4])
    kextra = _image_extra_loras(data) if turbo else []
    fe = data["refs"].get(front["key"]) or {}
    by_hand = (fe.get("pinned") or fe.get("user") or fe.get("series")) and is_current(fe, front, pdir)
    fdep = front["dep"] + (f"|{fe.get('file')}" if by_hand else "")
    prompt = reverse_location_prompt(loc)
    seed, seed_sig = _seed(data, key)
    spec = {"key": key, "kind": "location", "id": loc.id, "label": f"{loc.name}, seen from the other side",
            "prompt": prompt, "models": models, "extra_loras": kextra, "size": front["size"], "seed": seed, "q": kq,
            "negative": front["negative"], "from_ref": front["key"]}
    spec["sig"] = sig("ref-rev", prompt, fdep, models, kextra, front["size"], kq, front["negative"], seed_sig)
    spec["hard"] = sig(front["size"])
    entry = data["refs"].get(key)
    spec["current"] = is_current(entry, spec, pdir)
    spec["dep"] = _dep_sig(entry, spec, pdir)
    return spec


def _chain_dep(out: dict, data: dict, prev_id: str, what: str) -> str:
    """What a shot that continues from the previous clip depends on: the hash of that clip's tail (or last frame)
    once it is rendered and current; until then the clip's own signature, so a redo of one clip makes the next
    ones in its scene stale, and a patch that leaves the last frames alone does not."""
    spec = out["clips"][prev_id]
    entry = (data["shots"].get(prev_id) or {}).get("clip") or {}
    if spec["current"] and (entry.get(what) or {}).get("hash"):
        return entry[what]["hash"]
    return "pending:" + spec["sig"]


END = "~end"           # d["shots"][sid + END] holds a shot's painted LAST frame (keyframe target keyframe:<sid>~end)
MID = "~mid"           # d["shots"][sid + MID]: a painted frame locked inside the shot at shot.mid_keyframe.at_s


def _wants_mid_frame(r: dict, scene, shot: Shot, kmode: str) -> bool:
    """mid_frames on, the plan asks for one, and the shot is rendered from its own keyframe or the previous clip."""
    return bool(r.get("mid_frames") and shot.mid_keyframe and shot.mid_keyframe.prompt.strip()
                and shot_start(scene, shot, kmode) != "cut" and shot.overrides.mode in (None, "i2va", "fl2va"))


def _wants_end_frame(r: dict, plan: Plan, scene, shot: Shot, kmode: str) -> bool:
    """A face comes into view during the shot and the project paints the last frame too (reveal_fix=end_keyframe):
    for a shot that starts on its own keyframe and is rendered from it (i2va), or one that continues the previous
    clip (chain: the painted frame is pinned as its last frame)."""
    start = shot_start(scene, shot, kmode)
    mode = shot.overrides.mode or ("i2va" if kmode == "scene" else clip_mode(plan, scene, shot, r.get("clip_mode", "auto")))
    if shot.overrides.end_frame is False:
        return False
    if start != "continue" and mode != "i2va":
        return False
    if shot.overrides.end_frame:
        return True
    if r.get("lock_end_state") and clothes_change(shot):      # the clip must arrive at the end state
        return True
    if r.get("reveal_fix") != "end_keyframe" or start == "cut":
        return False
    return bool(reveals(plan, shot))


def _sheds(plan: Plan, shot: Shot) -> bool:
    """Someone wears a garment at the start of the shot that is off by its end."""
    from .keyframes import removed_garments
    start = {b.character: b.attire for b in shot.blocking}
    for b in shot.blocking_end:
        c = plan.character(b.character)
        if c and b.attire.strip():
            if set(removed_garments(c, b.attire)) - set(removed_garments(c, start.get(b.character, ""))):
                return True
    return False


def clothes_change(shot: Shot) -> bool:
    """Someone's clothes change during the shot (their end attire differs from their start)."""
    from .schema import _same
    start = {b.character: b.attire.strip() for b in shot.blocking}
    for b in shot.blocking_end:
        a, e = start.get(b.character, ""), b.attire.strip()
        if e and (not a or not _same(a, e, True)):
            return True
    return False


def _end_spec(data: dict, plan: Plan, scene, shot: Shot, start: dict, out: dict, pdir: Path, lib: dict,
              n: int, which: str = END) -> dict:
    """The painted last frame of a reveal shot (or its middle frame, which=MID): the start keyframe's models and
    settings, the end state's blocking, and the start keyframe itself as the last reference picture."""
    target = f"keyframe:{shot.id}{which}"
    st = data["shots"].get(shot.id + which, {})
    at = shot.mid_keyframe.at_s if which == MID else None
    base = shot.mid_keyframe.prompt.strip() if which == MID else end_text(shot)
    fix = st.get("fix") or {}
    text = fix["prompt"] if fix.get("for") == _h(base) else base
    own = start["shot"] == shot.id          # else a shot that continues the clip of an earlier keyframe
    r = data["render"]
    # a garment that comes off during the shot: the earlier frame still shows it and the image model copies it back,
    # so the frame is left out (the location picture keeps the place)
    shed = False        # leaving the frame out was tried: the sheet's usual outfit then came back, which is worse
    refs = keyframe_refs(plan, scene, shot) + ([] if shed else [(
        f"keyframe:{start['shot']}", "the first frame of this shot" if own else "an earlier frame of this scene")])
    prompt = end_keyframe_prompt(plan, scene, shot, text, _triggers(start["models"]["loras"] + start["extra_loras"], lib),
                                 int(r.get("prompt_rev", 1)), same_shot=own, at_s=at,
                                 clothes_first=bool(r.get("attire_boost")), with_frame=not shed,
                                 face_only=face_sheets(r))
    seed, seed_sig = _seed(data, target)
    spec = dict(start, key=target, shot=shot.id + which, prompt=prompt, text=text, refs=refs, seed=seed,
                candidates=n, pose=None)
    gone = [g for _, _, gs in changed_clothes(plan, shot, end_blocking(shot) if which == END else shot.blocking)
            for g in gs]
    if r.get("attire_boost") and gone:     # clothes removed by then: real CFG so the removed garments stay off
        spec["q"] = (max(start["q"][0], int(r.get("contact_steps", 20))),
                     max(start["q"][1], float(r.get("contact_cfg", 3.0))), *start["q"][2:])
        turbo = (data["models"].get("qwen_turbo_lora") or {}).get("name")
        spec["extra_loras"] = [l for l in start["extra_loras"] if l["name"] != turbo]
        spec["negative"] = ", ".join(x for x in (start["negative"], ", ".join(dict.fromkeys(gone))) if x)
    spec["sig"] = sig("kf-end" if which == END else "kf-mid", prompt,
                      [out["refs"][k]["dep"] for k, _ in (refs if shed else refs[:-1])],
                      start["dep"], start["models"], spec["extra_loras"], start["size"], spec["q"], spec["negative"],
                      seed_sig, n)
    entry = st.get("keyframe")
    spec["current"] = is_current(entry, spec, pdir)
    spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
    return spec


def _dress_labels(plan: Plan, shot: Shot, refs: list[tuple[str, str]], face_only: bool = False) -> list[str]:
    """Labels for H3's reference pictures. A person whose clothes in this shot differ from their usual wardrobe
    (attire at the start or the end) gets 'face, hair and body only': their sheet shows the usual outfit, and the
    prompt's 'At the start / At the end … wearing' lines decide what they wear.
    A face sheet has no body or clothes at all: 'face and hair only'."""
    changed = {b.character for b in list(shot.blocking) + list(shot.blocking_end) if b.attire.strip()}
    faces = {f"character:{c.id}" for c in plan.characters if face_sheet(c, face_only)}
    return [f"{lbl}'s face (take only the face, skin tone and hair from this picture; {lbl}'s body and clothes are as "
            f"written below)" if k in faces else f"{lbl} (take only the face, hair and body from this picture; the clothes in it are not what "
            f"{lbl} wears in this shot)" if k.startswith("character:") and k.split(":", 1)[1] in changed else lbl
            for k, lbl in refs]


def _merge_refs(*lists: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Reference pictures for H3, in order, each once, at most 9 (its limit)."""
    out: list[tuple[str, str]] = []
    for items in lists:
        out += [x for x in items if x not in out]
    return out[:9]


def _chain_refs(plan: Plan, shot: Shot, prev: Shot, r: dict) -> list[tuple[str, str]]:
    """Character sheets for a shot that continues or cuts from the previous clip: people new to the shot (or the
    planner's `ref_characters`); with chain_refs=all, the whole cast of the shot."""
    if r.get("chain_refs", "entering") == "all":
        ids = list(shot.characters)
    else:
        ids = list(shot.ref_characters) or [c for c in shot.characters if c not in prev.characters]
    return [(f"character:{c}", plan.character(c).name) for c in ids if c in shot.characters and plan.character(c)][:9]


def _reangle_spec(data: dict, plan: Plan, shot: Shot, prev: Shot, out: dict, ksize: tuple, q: tuple, neg: str,
                  extra: list, once: dict, pdir: Path) -> dict:
    """The keyframe of a `cut` shot: the previous clip's last frame seen from a new camera angle, by the Qwen
    multi-angle LoRA ('<qma> {view} {elevation} {distance}'). Made in the clips stage, once that frame exists."""
    r = data["render"]
    target = f"keyframe:{shot.id}"
    cam = shot.camera or CameraAngle()
    prompt = f"<qma> {cam.view} {cam.elevation} {cam.distance}"
    models = stage_models(data, "keyframe", shot, once.get(target, {}).get("models"))
    lora = data["models"].get("reangle_lora") or {}
    if lora.get("name"):
        models = dict(models, loras=list(models["loras"]) + [{"name": lora["name"], "enabled": True,
                                                              "strength": float(lora.get("strength", 1.0))}])
    turbo = bool(r.get("qwen_turbo"))       # draft: the turbo LoRA and its steps/cfg
    kq = q if turbo else (int(r.get("reangle_steps", 30)), float(r.get("reangle_cfg", 3.0)), "euler", "simple", q[4])
    kextra = extra if turbo else []
    seed, seed_sig = _seed(data, target)
    src = _chain_dep(out, data, prev.id, "last")
    spec = {"key": target, "shot": shot.id, "kind": "reangle", "source": prev.id, "prompt": prompt, "text": prompt,
            "models": models, "extra_loras": kextra, "size": ksize, "seed": seed, "q": kq, "negative": neg,
            "refs": [], "candidates": 1, "pose": None}
    spec["sig"] = sig("reangle", prompt, src, models, kextra, ksize, kq, neg, seed_sig)
    spec["hard"] = sig(ksize)
    entry = (data["shots"].get(shot.id) or {}).get("keyframe")
    spec["current"] = is_current(entry, spec, pdir)
    spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
    return spec


def film_cuts(data: dict, plan: Plan) -> tuple[list[str], dict[str, list[list[int]]]]:
    """What the review left out of the film (project.json `cuts`): whole shots, and stretches of clips as
    {shot: [[first, last] clip frames]}. Unknown shots are ignored; at least one shot always stays."""
    c = data.get("cuts") or {}
    ids = [s.id for _, s in plan.shots()]
    shots = [s for s in ids if s in set(c.get("shots") or [])]
    if len(shots) >= len(ids):
        shots = shots[:-1]
    ranges: dict[str, list[list[int]]] = {}
    for r in c.get("ranges") or []:
        if r.get("shot") in ids and r["shot"] not in shots:
            ranges.setdefault(r["shot"], []).append([int(r["a"]), int(r["b"])])
    return shots, ranges


def usable_voices(data: dict, pdir: Path) -> dict:
    """{character id: voice entry} for the voice samples whose files exist (project.json `voices`)."""
    return {cid: v for cid, v in (data.get("voices") or {}).items()
            if isinstance(v, dict) and v.get("file") and (pdir / v["file"]).is_file()}


def shot_voices(data: dict, plan: Plan, shot: Shot, pdir: Path) -> list[str]:
    """Who gets their voice sample in this shot's clip (up to 3, H3's limit): the shot's speakers that have one,
    with render.voice_refs 'auto'. Never the clip a sample was cut from, nor a clip before it in the film (it was
    rendered without the sample, and must not go stale because a later clip gave one)."""
    if data["render"].get("voice_refs", "off") != "auto":
        return []
    voices = usable_voices(data, pdir)
    order = {s.id: i for i, (_, s) in enumerate(plan.shots())}
    out = []
    for cid in dialogue.speakers(plan, shot):
        v = voices.get(cid)
        src = (v or {}).get("shot")
        if v and plan.character(cid) and (not src or src not in order or order[src] < order[shot.id]):
            out.append(cid)
    return out[:3]


def specs(data: dict, plan: Plan, settings: dict, pdir: Path, once: dict | None = None) -> dict:
    """Everything the film needs, with signatures and whether the stored output is current."""
    r = data["render"]
    lib = settings.get("lora_library", {})
    once = once or {}
    if int(r.get("location_views", 1) or 1) < 2 and any(s.reverse_view for _, s in plan.shots()):
        plan = plan.model_copy(deep=True)       # no second pictures of the places: reverse shots use the first
        for _, s in plan.shots():
            s.reverse_view = False
    out = {"refs": ref_specs(data, plan, settings, pdir, once), "keyframes": {}, "reangles": {}, "clips": {},
           "film": None}
    kmode = r.get("keyframe_mode", "shot")
    face_only = face_sheets(r)
    neg = r.get("qwen_negative", "")
    q = _qwen(r)
    extra = _image_extra_loras(data)

    # -- keyframes
    ksize = workflows.keyframe_size(r)
    last_kf = None                    # the latest keyframe spec of the current scene
    for scene, shot in plan.shots():
        if scene.shots[0].id == shot.id:
            last_kf = None
        if shot_start(scene, shot, kmode) != "keyframe":     # continues or cuts from the previous clip
            if last_kf and _wants_mid_frame(r, scene, shot, kmode):
                out["keyframes"][shot.id + MID] = _end_spec(data, plan, scene, shot, last_kf, out, pdir, lib,
                                                            last_kf["candidates"], MID)
            if last_kf and _wants_end_frame(r, plan, scene, shot, kmode):
                out["keyframes"][shot.id + END] = _end_spec(data, plan, scene, shot, last_kf, out, pdir, lib,
                                                            last_kf["candidates"])
            continue
        target = f"keyframe:{shot.id}"
        o = once.get(target, {})
        st = data["shots"].get(shot.id, {})
        models = stage_models(data, "keyframe", shot, o.get("models"))
        fix = st.get("fix") or {}
        text = fix["prompt"] if fix.get("for") == _h(shot.keyframe_prompt) else shot.keyframe_prompt
        refs = keyframe_refs(plan, scene, shot)
        rev = max(int(r.get("prompt_rev", 1)), 3 if face_only else 1)
        kq, kneg, kextra = q, neg, extra
        n = max(1, min(4, int(r.get("keyframe_candidates", 1))))
        contact = rev >= 2 and r.get("contact_boost", True) and is_contact(shot)
        if contact:       # touching bodies fuse easily: real CFG (so the negative works), more steps, no turbo
            kq = (max(q[0], int(r.get("contact_steps", 20))), max(q[1], float(r.get("contact_cfg", 3.0))), *q[2:])
            kneg = ", ".join(x for x in (neg, r.get("contact_negative", "")) if x)
            turbo = (data["models"].get("qwen_turbo_lora") or {}).get("name")
            kextra = [l for l in extra if l["name"] != turbo]
            if "contact_candidates" not in r:            # a project made before the setting: at least 3, as before
                n = max(n, 3)
            elif int(r["contact_candidates"]) > 0:       # 0 = same as other shots
                n = max(1, min(4, int(r["contact_candidates"])))
        attire = bool(r.get("attire_boost")) and rev >= 2 and bool(changed_clothes(plan, shot))
        if attire:        # clothes that differ from the sheets: the same care as touching bodies, so the negative works
            kq = (max(kq[0], int(r.get("contact_steps", 20))), max(kq[1], float(r.get("contact_cfg", 3.0))), *kq[2:])
            turbo = (data["models"].get("qwen_turbo_lora") or {}).get("name")
            kextra = [l for l in kextra if l["name"] != turbo]
            gone = [g for _, _, gs in changed_clothes(plan, shot) for g in gs]
            if gone:
                kneg = ", ".join(x for x in (kneg, ", ".join(dict.fromkeys(gone))) if x)
        prompt = keyframe_prompt(plan, scene, shot, text, _triggers(models["loras"] + kextra, lib), rev,
                                 bool(r.get("attire_boost")), face_only)
        pose = (st.get("pose") or {}).get("file")
        if pose and not (pdir / pose).is_file():
            pose = None
        if not pose and shot.pose_id:        # the pose library (adult poses only in adult films)
            entry_ = poses.get(shot.pose_id)
            img = poses.image(shot.pose_id) if entry_ and poses.allowed(entry_, data.get("rating") == "adult") else None
            pose = str(img) if img else None
        if contact:
            k = len(shot.characters)
            animals = any(plan.character(c) and plan.character(c).creature for c in shot.characters)
            prompt += (f"\nExactly {k} characters. Their bodies are separate and do not merge." if animals else
                       f"\nExactly {k} people. Each has one head, two arms and two legs; their bodies are separate "
                       f"and do not merge.")
        if pose:
            prompt += (f"\nArrange the people exactly as posed in <image{len(refs) + 1}>; " +
                       ("take faces only from their own pictures, and bodies and clothes only from this text."
                        if face_only else "take faces, bodies and clothes only from their own pictures."))
        seed, seed_sig = _seed(data, target)
        spec = {"key": target, "shot": shot.id, "prompt": prompt, "text": text, "models": models,
                "extra_loras": kextra, "size": ksize, "seed": seed, "q": kq, "negative": kneg, "refs": refs,
                "candidates": n, "pose": pose}
        spec["sig"] = sig("kf", prompt, [out["refs"][k]["dep"] for k, _ in refs], models, kextra, ksize, kq, kneg,
                          seed_sig, n, file_hash(pdir / pose) if pose else "")
        spec["hard"] = sig(ksize)
        entry = st.get("keyframe")
        spec["current"] = is_current(entry, spec, pdir)
        spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
        out["keyframes"][shot.id] = spec
        last_kf = spec
        if _wants_mid_frame(r, scene, shot, kmode):
            out["keyframes"][shot.id + MID] = _end_spec(data, plan, scene, shot, spec, out, pdir, lib, n, MID)
        if _wants_end_frame(r, plan, scene, shot, kmode):
            out["keyframes"][shot.id + END] = _end_spec(data, plan, scene, shot, spec, out, pdir, lib, n)

    # -- clips
    size1 = workflows.pass1_size(r)
    for scene, shot in plan.shots():
        target = f"clip:{shot.id}"
        o = once.get(target, {})
        mode = clip_mode(plan, scene, shot, r.get("clip_mode", "auto"))
        start = shot_start(scene, shot, kmode)
        ids = [s.id for s in scene.shots]
        prev = scene.shots[ids.index(shot.id) - 1] if ids.index(shot.id) else None
        if kmode == "scene":          # no fl2va into the next shot: the next shot continues from this clip instead
            mode = "chain" if start == "continue" else (
                shot.overrides.mode if shot.overrides.mode in ("i2va", "ref2va", "t2va") else "i2va")
        p1 = stage_models(data, "video_pass1", shot, o.get("models"))
        p2m = stage_models(data, "video_pass2", shot, o.get("models"))
        p2_on = shot.overrides.pass2_enabled if shot.overrides.pass2_enabled is not None else r.get("pass2_enabled")
        p2 = dict(p2m, enabled=bool(p2_on), scale=float(r.get("pass2_scale", 1.0)),
                  steps=int(r.get("pass2_steps", 4)),
                  denoise=float(shot.overrides.pass2_denoise if shot.overrides.pass2_denoise is not None
                                else r.get("pass2_denoise", 0.35)),
                  inherit_loras=bool(r.get("pass2_inherit_loras", True)))
        prompt = shot.video_prompt
        vrev = max(int(r.get("prompt_rev", 1)), 3 if face_only else 1)
        if vrev >= 2:
            prompt = "\n".join(x for x in (video_cast_prompt(plan, shot, vrev, face_only), prompt) if x)
        refs = []
        # a face that comes into view mid-shot: that person's sheet, so H3 does not invent a face
        revealed = ([(f"character:{c}", plan.character(c).name) for c in reveals(plan, shot)]
                    if r.get("reveal_fix") in ("refs", "end_keyframe") else [])
        # clip_refs=shot: everyone in the shot, the place and the props, so clothes, faces, place and objects hold
        everyone = keyframe_refs(plan, scene, shot) if r.get("clip_refs", "off") == "shot" else []
        end = out["keyframes"].get(shot.id + END)
        if mode == "ref2va":
            refs = [(k, lbl) for k, lbl in keyframe_refs(plan, scene, shot)][:9]
            prompt = ref2va_prompt([lbl for _, lbl in refs], prompt)
        elif start != "keyframe":
            refs = _merge_refs(_chain_refs(plan, shot, prev, r), revealed, everyone)
            if start == "continue":
                prompt = "The video continues seamlessly from the guide clip.\n" + prompt
            prompt = ref2va_prompt([lbl for _, lbl in refs], prompt)
        elif mode in ("i2va", "fl2va"):
            refs = _merge_refs(revealed, everyone)
            if refs:
                prompt = ref2va_prompt([lbl for _, lbl in refs], prompt)

        if mode == "i2va" and end:     # end on the painted last frame (face visible, or the end state)
            mode = "fl2va"
        # clip_refs on: a sheet shows the usual clothes, not this shot's; a face sheet shows none
        if refs and (face_only or (everyone and mode != "ref2va")):
            labels = _dress_labels(plan, shot, refs, face_only)
            if labels != [lbl for _, lbl in refs]:
                plain = ref2va_prompt([lbl for _, lbl in refs], "")
                prompt = ref2va_prompt(labels, prompt[len(plain):].lstrip("\n") if prompt.startswith(plain) else prompt)
        vids = shot_voices(data, plan, shot, pdir)
        prompt = voice_prompt([plan.character(c).name for c in vids], prompt)
        loras = p1["loras"] + (p2m["loras"] if p2["enabled"] else [])
        prompt = "\n".join(x for x in (prompt, _triggers(loras, lib)) if x)
        first = shot.id if mode in ("i2va", "fl2va") else None
        nxt = next_shot(plan, shot) if mode == "fl2va" and not end else None
        last = (shot.id + END) if mode in ("fl2va", "chain") and end else (nxt.id if nxt else None)
        overlap = int(r.get("chain_overlap_frames", 22)) if mode == "chain" else 0
        frames = frames_for(shot.duration_s + overlap / 24)
        mids = []
        if out["keyframes"].get(shot.id + MID) and mode in ("i2va", "fl2va", "chain"):
            idx = overlap + round(shot.mid_keyframe.at_s * 24)
            mids = [(shot.id + MID, max(1, min(frames - 2, idx)))]
        seed, seed_sig = _seed(data, target)
        if start == "cut":            # a new angle: the previous clip's last frame, re-shot by the camera-angle LoRA
            out["reangles"][shot.id] = _reangle_spec(data, plan, shot, prev, out, ksize, q, neg, extra, once, pdir)
        seed2, _ = _seed(data, target + ":p2")
        if shot.overrides.seed is not None:
            seed, seed_sig = int(shot.overrides.seed), f"set:{shot.overrides.seed}"
        kdeps = {**out["keyframes"], **out["reangles"]}
        deps = [kdeps[first]["dep"] if first else None,
                kdeps[last]["dep"] if last else None,
                [out["refs"][k]["dep"] for k, _ in refs]]
        if mode == "chain":
            deps.append(_chain_dep(out, data, prev.id, "tail"))
        if mids:
            deps.append([(kdeps[k]["dep"], i) for k, i in mids])
        if vids:                      # a new or changed voice sample re-renders the clips that use it
            deps.append([(c, file_hash(pdir / data["voices"][c]["file"])) for c in vids])
        render_keys = ("sampler", "scheduler", "pass1_steps", "ref_image_size")
        spec = {"key": target, "shot": shot.id, "scene": scene.id, "mode": mode, "prompt": prompt, "p1": p1,
                "p2": p2, "size": size1, "frames": frames, "first": first, "last": last,
                "refs": refs, "seed": seed, "seed2": seed2,
                "final_size": workflows.final_size(r, p2["enabled"]),
                "tail_of": prev.id if mode == "chain" else None, "trim_first": overlap, "mids": mids,
                "voices": [(c, data["voices"][c]["file"]) for c in vids]}
        spec["sig"] = sig("clip", mode, prompt, frames, deps, p1, p2, size1, {k: r.get(k) for k in render_keys},
                          seed_sig)
        if kmode == "scene":          # chaining settings only matter (and only change the signature) in scene mode
            spec["sig"] = sig(spec["sig"], "scene", overlap, start)
        spec["hard"] = sig(size1, spec["final_size"], frames)
        entry = data["shots"].get(shot.id, {}).get("clip")
        spec["current"] = is_current(entry, spec, pdir)
        spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
        out["clips"][shot.id] = spec

    # -- film
    out_keys = ("transition", "crossfade_s", "title_card", "title_card_s", "audio", "music_volume", "output_resize",
                "codec", "crf")
    music = r.get("music_file") or ""
    music_sig = file_hash(pdir / music) if music and (pdir / music).is_file() else ""
    parts = [[out["clips"][s.id]["dep"] for _, s in plan.shots()], {k: r.get(k) for k in out_keys},
             data.get("title") or plan.title, music_sig, workflows.output_size(r)]
    if r.get("smooth_joins"):         # only when on, so films made before the setting stay current
        parts.append("smooth_joins")
    cut_shots, ranges = film_cuts(data, plan)
    if cut_shots or ranges:           # shots and stretches left out in the review (nothing is rendered again)
        parts.append(("cuts", sorted(cut_shots), sorted((k, sorted(v)) for k, v in ranges.items())))
    parts[0] = [out["clips"][s.id]["dep"] for _, s in plan.shots() if s.id not in cut_shots]
    sound_sig = sound.film_sig(data, plan, settings, pdir)
    if sound_sig:                 # the default sound adds nothing, so films made before the sound layers stay current
        parts.append(sound_sig)
    film = {"sig": sig("film", *parts)}
    entry = data.get("film") or {}
    film["current"] = bool(entry.get("sig") == film["sig"] and entry.get("file")
                           and (pdir / entry["file"]).is_file())
    out["film"] = film
    return out


def impact(data: dict, plan: Plan | None, settings: dict, pdir: Path) -> dict:
    """What a run would redo now: counts and ids per stage. For a series, `plan` is its bible as a plan, and only
    the reference pictures count."""
    if data.get("kind") == "series":
        if plan is None:
            return {"plan": True, "refs": [], "keyframes": [], "clips": [], "sound": [], "film": False}
        return {"plan": False, "refs": [k for k, s in ref_specs(data, plan, settings, pdir).items() if not s["current"]],
                "keyframes": [], "clips": [], "sound": [], "film": False}
    if plan is None:
        return {"plan": True, "refs": [], "keyframes": [], "clips": [], "sound": [], "film": True}
    sp = specs(data, plan, settings, pdir)
    return {"plan": False,
            "refs": [k for k, s in sp["refs"].items() if not s["current"]],
            "keyframes": [k for k, s in sp["keyframes"].items() if not s["current"]],
            "clips": [k for k, s in sp["clips"].items() if not s["current"]],
            "reangles": [k for k, s in sp["reangles"].items() if not s["current"]],
            # clips that are stale only because the clip they continue from is
            "chain_cascade": [k for k, s in sp["clips"].items() if not s["current"] and s.get("tail_of")
                              and not sp["clips"][s["tail_of"]]["current"]],
            "sound": [k for k, s in sound.asset_specs(data, plan, settings, pdir).items() if not s["current"]],
            "film": not sp["film"]["current"]}


# =========================================================================================== restart
RESTART_STAGES = ("story", "plan", "refs", "keyframes", "clips")


def _kept_upload(entry: dict | None, keep_uploads: bool) -> bool:
    return bool(keep_uploads and entry and entry.get("user"))


def restart_scope(data: dict, stage: str, keep_uploads: bool = True) -> dict:
    """What restart_from(stage) would make again, from what exists now."""
    if stage not in RESTART_STAGES:
        raise ValueError(f"restart from one of: {', '.join(RESTART_STAGES)}")
    i = RESTART_STAGES.index(stage)
    shots = data.get("shots") or {}
    early = i <= 1                       # a new story or plan: nothing made from the old plan is kept
    return {
        "story": i == 0,
        "plan": i <= 1,
        "refs": [k for k, e in (data.get("refs") or {}).items() if early or (i <= 2 and not _kept_upload(e, keep_uploads))],
        "keyframes": [sid for sid, st in shots.items() if st.get("keyframe") and
                      (early or (i <= 3 and not _kept_upload(st["keyframe"], keep_uploads)))],
        "clips": [sid for sid, st in shots.items() if st.get("clip")],
    }


def restart_from(project: Project, stage: str, *, new_seeds: bool = True, keep_uploads: bool = True) -> dict:
    """Make the film again from `stage` on: story, plan, refs (character sheets and location plates), keyframes
    or clips. That stage and every later one start fresh; earlier ones are kept.

    Nothing is deleted. The old story and plan are renamed to *.old; images and clips stay in their folders and
    are only forgotten by the project. With new_seeds, every forgotten image and clip gets a new seed, so the
    same prompt does not give the same picture back. With keep_uploads, images the user uploaded are kept
    (except from story or plan, where they belonged to the old plan). Sound layers and the film are made again
    only where they depend on what changed; an earlier film is never overwritten.

    The caller must make sure no run of this project is in progress."""
    data = project.load()
    scope = restart_scope(data, stage, keep_uploads)
    i = RESTART_STAGES.index(stage)
    t = int(time.time())
    moved = []
    if i == 0 and (project.dir / "story.txt").is_file():
        dst = unique_path(project.dir, f"story.{t}", ".txt.old")
        (project.dir / "story.txt").rename(dst)
        moved.append(dst.name)               # a hint is expanded again; a written story is copied back from the input
    if i <= 1:
        if (project.dir / "bible.json").is_file():      # a series: its bible is written again from the premise
            dst = unique_path(project.dir, f"bible.{t}", ".json.old")
            (project.dir / "bible.json").rename(dst)
            moved.append(dst.name)
        if (project.dir / "plan.json").is_file():
            dst = unique_path(project.dir, f"plan.{t}", ".json.old")
            (project.dir / "plan.json").rename(dst)
            moved.append(dst.name)
        parts = project.dir / "work" / "plan_parts"
        if parts.is_dir():                       # the planner reuses finished scenes: set them aside too
            dst = unique_path(project.dir / "work", f"plan_parts.{t}", ".old")
            parts.rename(dst)
            moved.append(f"work/{dst.name}")

    def fn(d):
        offs = d.setdefault("seed_offsets", {})

        def bump(target: str) -> None:
            if new_seeds:
                offs[target] = int(offs.get(target, 0)) + 1
        for key in scope["refs"]:
            d["refs"].pop(key, None)
            bump(key)
        for sid in scope["keyframes"]:
            st = d["shots"].get(sid) or {}
            st.pop("keyframe", None)
            st.pop("review_tries", None)
            st.pop("fix", None)
            bump(f"keyframe:{sid}")
        for sid in scope["clips"]:
            (d["shots"].get(sid) or {}).pop("clip", None)
            bump(f"clip:{sid}")
            bump(f"clip:{sid}:p2")
        if i <= 1:
            d["refs"], d["shots"] = {}, {}
            d["approvals"]["plan"] = False
        if i <= 3:
            d["approvals"]["keyframes"] = False
            if isinstance(d.get("series"), dict):
                d["series"].pop("refs_locked", None)
        d["state"].update(stage="intake" if i <= 1 else ("keyframes" if i <= 3 else "clips"), status="idle",
                          message=f"restarting from the {stage}", error="", progress=None)
    project.update(fn)
    parts = [f"{len(scope['refs'])} reference images", f"{len(scope['keyframes'])} keyframes",
             f"{len(scope['clips'])} clips"]
    project.log(f"restart from the {stage}: forgot {', '.join(parts)}"
                + (f"; set aside {', '.join(moved)}" if moved else "")
                + ("" if new_seeds else " (same seeds)"))
    return dict(scope, moved=moved)


# =========================================================================================== plan edits
def apply_ops(plan: Plan, ops: list[Op]) -> Plan:
    p = Plan.model_validate(plan.model_dump(mode="json"))
    for op in ops:
        if op.op == "update_shot":
            _, sh = p.shot(op.shot_id)
            allowed = {"duration_s", "characters", "location_id", "keyframe_prompt", "video_prompt",
                       "continuous_with_next", "blocking", "blocking_end", "end_keyframe_prompt", "start", "camera",
                       "ref_characters", "pose_id", "props", "mid_keyframe", "emotional"}
            data = sh.model_dump(mode="json") | {k: v for k, v in op.fields.items() if k in allowed}
            new = Shot.model_validate(data)
            for sc in p.scenes:
                sc.shots = [new if s.id == sh.id else s for s in sc.shots]
        elif op.op == "add_shot":
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            new = Shot.model_validate(op.shot or {})
            idx = len(sc.shots) if not op.after_shot_id else [s.id for s in sc.shots].index(op.after_shot_id) + 1
            sc.shots.insert(idx, new)
        elif op.op == "delete_shot":
            for sc in p.scenes:
                sc.shots = [s for s in sc.shots if s.id != op.shot_id]
        elif op.op == "move_shot":
            _, sh = p.shot(op.shot_id)
            for sc in p.scenes:
                sc.shots = [s for s in sc.shots if s.id != sh.id]
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            idx = len(sc.shots) if not op.after_shot_id else [s.id for s in sc.shots].index(op.after_shot_id) + 1
            sc.shots.insert(idx, sh)
        elif op.op == "update_scene":
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            for k in ("title", "location_id", "time_of_day", "summary"):
                if k in op.fields:
                    setattr(sc, k, op.fields[k])
        elif op.op == "update_character":
            c = p.character(op.character_id)
            for k in ("name", "description", "wardrobe", "voice", "height_cm", "body"):     # never the age
                if k in op.fields:
                    setattr(c, k, op.fields[k])
        elif op.op == "update_location":
            loc = p.location(op.location_id)
            for k in ("name", "description"):
                if k in op.fields:
                    setattr(loc, k, op.fields[k])
        elif op.op == "update_plan":
            for k in ("title", "logline", "style"):
                if k in op.fields:
                    setattr(p, k, op.fields[k])
    return p


# =========================================================================================== runner
@dataclass
class Task:
    project: str
    until: Optional[str] = None            # None | "plan" | "keyframes"
    once: dict = field(default_factory=dict)  # one-off model overrides: {target: {"models": {stage: {...}}}}
    pin: list = field(default_factory=list)   # targets to pin after this run (one-off redos)


class Runner:
    def __init__(self, task: Task, settings: dict, emit: Emit):
        self.task = task
        self.p = Project(task.project)
        self.settings = settings
        self.emit_raw = emit
        self.cancel = threading.Event()
        self.pause = threading.Event()
        self.comfy: Comfy | None = None
        self.job: dict = {}

    # ---------------------------------------------------------------------------------------- plumbing
    def emit(self, kind: str, data: dict) -> None:
        self.emit_raw(self.p.id, kind, data)

    def log(self, msg: str, level: str = "info") -> None:
        ev = self.p.log(msg, level)
        self.emit("log", ev)

    def state(self, **kw) -> dict:
        def fn(d):
            d["state"].update(kw)
        data = self.p.update(fn)
        self.emit("state", {"state": data["state"]})
        return data

    def data(self) -> dict:
        return self.p.load()

    def check_stop(self) -> None:
        if self.cancel.is_set():
            raise Stop("cancelled", "cancelled")
        if self.pause.is_set():
            raise Stop("paused", "paused")

    def llm(self, role: str):
        d = self.data()
        name = d["llm"].get(role) or self.settings["llm"].get(role)
        if not name:
            raise LLMError(f"no {role} LLM profile chosen")
        return client(self.settings, name)

    # -------------------------------------------------------------------------------------------- run
    def run(self) -> None:
        if self.task.once.get("poses"):
            return self._pose_pictures(list(self.task.once["poses"]))
        d = self.data()
        if d.get("refused"):
            self.state(status="refused", message=d["refused"])
            return
        self.state(status="running", error="", message="")
        try:
            self._run()
        except Stop as s:
            self.state(status=s.status, message=s.message, progress=None)
            self.log(f"stopped: {s.message or s.status}")
        except Refused as r:
            sticky, why = r.sticky, str(r)

            def fn(d):
                if sticky:
                    d["refused"] = why
            self.p.update(fn)
            self.state(status="refused", message=str(r), progress=None)
            self.log(f"refused: {r}", "error")
        except Cancelled:
            self.state(status="cancelled", message="cancelled", progress=None)
            self.log("cancelled")
        except ResourceLow as e:
            self.state(status="paused", message=str(e), progress=None)
            self.log(str(e), "error")
        except LLMAborted as e:          # rejected on the llm-manager page: stop here, Resume tries again
            self.state(status="cancelled", message=f"{e}. Press Resume to try again.", progress=None)
            self.log(str(e), "error")
        except (LLMError, ComfyError, GPUBusy, GraphRefused, RuntimeError, ValueError) as e:
            self.state(status="error", error=str(e), progress=None)
            self.log(str(e), "error")
        except Exception as e:  # noqa: BLE001 - an unexpected bug: keep the traceback in the log
            self.state(status="error", error=f"{type(e).__name__}: {e}", progress=None)
            self.log(traceback.format_exc(), "error")
        finally:
            self.emit("job", {"job": None})

    def _series(self):
        """(series project, its bible) for an episode, else (None, None)."""
        sp = SR.series_of(self.data())
        if sp is None:
            return None, None
        return sp, sp.bible()

    def _run(self) -> None:
        if self.data().get("kind") == "series":
            return self._run_series()
        if SR.series_id(self.data()) and self._series()[1] is None:
            raise RuntimeError("this episode's series is missing or has no bible yet")
        # 1. intake
        d = self.data()
        story = self.p.story()
        if not story.strip():
            self.state(stage="intake", message="writing the story")
            text = d["input"]["text"]
            if needs_story(d["input"]["kind"], text, int(d["agent"].get("hint_words", 120))):
                allow = self._guides_allowed_before_cast(text)
                film = G.project_conf(d)["film"]
                extra = G.block(film, "story", allow)
                if allow and any((G.get(i) or {}).get("rating") == "adult" for i in film):
                    extra += G.ADULT_RULE
                extra += self._series_context(SR.STORY_RULE)
                out = write_story(self.llm("planner"), text, self._notes(d), d["render"], self.log, extra=extra)
                story = out.story
                if not d.get("title"):
                    self.p.update(lambda x: x.update(title=out.title))
            else:
                story = text
            self.p.write_story(story)
            self.log("story ready")
        self.check_stop()

        # 2. plan
        plan = self.p.plan()
        if plan is None:
            self.state(stage="plan", message="planning")
            plan = self._make_plan(story)
            sp, bible = self._series()
            if bible is not None:
                changed = SR.lock(plan, bible)
                if changed:
                    self.log("kept the series version of: " + ", ".join(changed))
            self.p.write_plan(plan)
            self.log(f"plan ready: {len(plan.characters)} characters, {len(plan.locations)} locations, "
                     f"{len(plan.shots())} shots")
            self.emit("plan", {})
        if not self.data().get("title"):
            self.p.update(lambda x: x.update(title=plan.title))
        sp, bible = self._series()
        if sp is not None:
            SR.record_episode(sp, self.data(), plan)
        self._rate(plan, story)
        if self.task.until == "plan":
            raise Stop("idle", "plan ready")
        d = self.data()
        if d["run_mode"] == "pause_after_plan_and_keyframes" and not d["approvals"]["plan"]:
            raise Stop("waiting_approval", "approve the plan to continue")

        # 3/4. refs + keyframes, then review (rounds)
        self._content_gate(plan, story)
        if sp is not None and not (self.data().get("series") or {}).get("refs_locked"):
            linked = SR.link_refs(self.p, sp, plan)
            if linked:
                self.log(f"using the series pictures of {', '.join(linked)}")
        self._images(plan, story)
        if self.task.until == "keyframes":
            raise Stop("idle", "keyframes ready")
        d = self.data()
        if d["run_mode"] in ("pause_after_keyframes", "pause_after_plan_and_keyframes") and \
                not d["approvals"]["keyframes"]:
            raise Stop("waiting_approval", "approve the keyframes to start the video render")
        if sp is not None:
            self._promote(sp, plan)

        # 5. clips, then the review fixes that patch or trim frames inside clips
        self._content_gate(plan, story)
        self._clips(plan)
        self._fixes(plan)
        self._sound(plan)
        # 6. film
        self._film(plan)
        self._sound_fixes_done()
        self.state(stage="film", status="done", message="film ready", progress=None)

    # ------------------------------------------------------------------------------------------- series
    def _series_context(self, rule: str) -> str:
        sp, bible = self._series()
        if bible is None:
            return ""
        sd = sp.load()
        return SR.context(sd, bible, int(self.data()["series"]["number"]), sd.get("episodes", [])) + rule

    def _promote(self, sp: Project, plan: Plan) -> None:
        """The keyframes passed: the episode's new characters and places join the series, and this episode stops
        following later changes to the series pictures."""
        sd = sp.load()
        bible = sp.bible()
        hard = {k: s["hard"] for k, s in ref_specs(sd, plan, self.settings, sp.dir).items()} if bible else {}
        done = SR.promote(self.p, sp, plan, hard)
        if done:
            self.log(f"joined the series: {', '.join(done)}")
            self.emit_raw(sp.id, "project", {})
        self.p.update(lambda d: d["series"].update(refs_locked=True))

    def _run_series(self) -> None:
        """A series: premise -> bible (style, cast, places) -> their reference pictures. Episodes do the rest."""
        d = self.data()
        bible = self.p.bible()
        premise = d["input"]["text"]
        reason = rating.refusal(None, premise, self._notes(d))
        if reason:
            raise Refused(reason, sticky=True)
        if bible is None:
            self.state(stage="plan", message="writing the series bible")
            bible = write_series_bible(self.llm("planner"), premise, d.get("title", ""), d.get("notes", ""),
                                       d["render"], self.log)
            self.p.write_bible(bible)
            self.log(f"series bible ready: {len(bible.characters)} characters, {len(bible.locations)} locations")
            self.emit("plan", {})
        if not self.data().get("title"):
            self.p.update(lambda x: x.update(title=bible.title))
        plan = bible.as_plan()
        self._content_gate(plan, premise)
        self.check_stop()
        self._edits(plan)
        refs = [s for s in ref_specs(self.data(), plan, self.settings, self.p.dir, self.task.once).values()
                if not s["current"]]
        if refs:
            self.state(stage="refs", message=f"{len(refs)} reference images to make")
            self._gpu(lambda: self._make_images(plan, refs, []))
        self.state(stage="refs", status="done", message="cast ready — add an episode", progress=None)

    # ------------------------------------------------------------------------------------------- plan
    def _make_plan(self, story: str) -> Plan:
        d = self.data()
        parts = self.p.dir / "work" / "plan_parts"
        parts.mkdir(parents=True, exist_ok=True)
        sp, series_bible = self._series()
        sig_now = _h(story + self._notes(d) + json.dumps(d["render"], sort_keys=True) +
                     config.prompt_text("planner") + config.prompt_text("shot_prompt_guide") + G.signature(d) +
                     json.dumps(G.project_conf(d), sort_keys=True) + SR.bible_sig(series_bible))
        marker = parts / "inputs.sig"
        if not marker.is_file() or marker.read_text() != sig_now:
            for f in parts.glob("*.json"):
                f.rename(f.with_suffix(".old"))
            marker.write_text(sig_now)
        bible = json.loads((parts / "bible.json").read_text()) if (parts / "bible.json").is_file() else None
        done = {f.stem[6:]: json.loads(f.read_text())["shots"] for f in parts.glob("scene_*.json")}

        def save_part(name: str, obj: dict) -> None:
            (parts / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=1))
            self.check_stop()

        # stop early when the story itself is refused, before the planner works on it
        reason = rating.refusal(None, story, self._notes(d))
        if reason:
            raise Refused(reason, sticky=True)
        conf = G.project_conf(d)
        gd = Guides(film=conf["film"], pool=G.pool(d), allow_adult=self._guides_allowed_before_cast(story),
                    vet=lambda sketch: self._vet_cast(sketch, story))
        more = (lambda b: SR.name_clashes(b.characters, b.locations, series_bible)) if series_bible else None
        return make_plan(self.llm("planner"), story, d.get("title", ""), self._notes(d), d["render"],
                         self.log, required=d.get("must_include"), existing_bible=bible, done_scenes=done, save_part=save_part, guides=gd,
                         series_extra=self._series_context(SR.PLAN_RULE), more_check=more,
                         series_bible=series_bible, status=self._plan_status)

    @staticmethod
    def _notes(d: dict) -> str:
        """The directing notes as the story and plan steps see them: the user's notes plus the REQUIRED list."""
        return (d.get("notes", "") + required_block(d.get("must_include"))).strip()

    def _plan_status(self, msg: str, done: int, total: int) -> None:
        self.log(msg)
        self.state(stage="plan", message=msg, progress={"done": done, "total": total} if done < total else None)

    # ------------------------------------------------------------------------------------------ guides
    def _guides_allowed_before_cast(self, text: str) -> bool:
        """Adult guides may be read only when nothing so far points to a minor. With an adult film guide and a
        minor in the material, the film is refused: the adult guide is never sent."""
        d = self.data()
        if not G.any_adult(d, include_pool=True):
            return False
        if rating.has_minor(None, text, self._notes(d)):
            if G.any_adult(d):
                raise Refused("this film uses an adult guide, and the story or notes mention a minor", sticky=True)
            self.log("adult scene guides left out: the story or notes mention a minor")
            return False
        return True

    def _vet_cast(self, sketch: Plan, story: str) -> bool:
        """Given the cast: True when adult guides may be used (every character 18+ with a stated age)."""
        d = self.data()
        if not G.any_adult(d, sketch, include_pool=True):
            return False
        value, reasons = rating.rate(sketch, story, self._notes(d))
        if value == "adult":
            return True
        if G.any_adult(d):           # a film-wide adult guide with a cast that is not all adults
            minor = rating.has_minor(sketch, story, self._notes(d))
            raise Refused("this film uses an adult guide, but not every character is an adult with a stated age"
                          + (f" ({'; '.join(reasons[:3])})" if reasons else ""), sticky=minor)
        return False

    def _rate(self, plan: Plan, story: str) -> str:
        d = self.data()
        reason = rating.refusal(plan, story, self._notes(d))
        if reason:
            raise Refused(reason, sticky=True)
        value, reasons = rating.rate(plan, story, self._notes(d))
        if value != "adult" and G.any_adult(d, plan):
            raise Refused("an adult guide is attached to this film, but not every character is an adult with a "
                          "stated age; remove the guide or fix the cast", sticky=rating.has_minor(plan, story,
                                                                                               self._notes(d)))
        if value != d.get("rating") or reasons != d.get("rating_reasons"):
            self.p.update(lambda x: x.update(rating=value, rating_reasons=reasons))
            self.log(f"rating: {value}" + (f" ({'; '.join(reasons[:3])})" if reasons else ""))
        return value

    def _content_gate(self, plan: Plan, story: str) -> None:
        """All-ages projects: strong words block; every text not yet checked goes through the classifier."""
        if self._rate(plan, story) == "adult":
            return
        d = self.data()
        minor = rating.has_minor(plan, story, self._notes(d))
        texts = [("story", story), ("directing notes", self._notes(d))] + plan.all_text()
        texts += [(f"image edit of {e['target']}", e["prompt"]) for e in d.get("edits_pending", [])
                  if e.get("prompt")]
        texts += [(f"shot {sid} revised keyframe prompt", st["fix"]["prompt"])
                  for sid, st in d["shots"].items() if st.get("fix")]
        strong = rating.content_problems(texts)
        if strong:
            raise Refused("this film is rated all-ages and the text has sexual content: " + "; ".join(strong[:4]),
                          sticky=minor)
        ok = set(d.get("content_ok", []))
        todo = [(w, t) for w, t in texts if t and t.strip() and _h(t) not in ok]
        if not todo:
            return
        self.state(message=f"checking {len(todo)} texts for an all-ages audience")
        llm = self.llm("planner")
        flagged = []
        for i in range(0, len(todo), 40):
            batch = todo[i:i + 40]
            verdict = classify(llm, [t for _, t in batch], self.log)
            for f in verdict.flagged:
                if 0 <= f.index < len(batch):
                    flagged.append(f"{batch[f.index][0]}: {f.reason}")
            bad = {f.index for f in verdict.flagged}
            ok |= {_h(t) for j, (_, t) in enumerate(batch) if j not in bad}
        self.p.update(lambda x: x.update(content_ok=sorted(ok)))
        if flagged:
            raise Refused("this film is rated all-ages and the content check flagged: " + "; ".join(flagged[:4]) +
                          ". Edit the flagged text to continue.", sticky=minor)

    # ----------------------------------------------------------------------------------------- images
    def _check_graph(self, graph: dict) -> list[str]:
        probs = workflows.missing_models(graph, self.comfy.object_info())
        lib = rating.seed_library(copy.deepcopy(self.settings.get("lora_library", {})))
        bad = rating.check_graph_loras(graph, self.data().get("rating") or "all_ages", lib)
        probs += [f"LoRA {n} is rated mature; this film is all-ages" for n in bad]
        return probs

    def _on_comfy(self, kind: str, data: dict) -> None:
        if kind == "preview":
            self.emit("preview", dict(data, job=self.job))
        elif kind == "progress":
            self.job["step"], self.job["total"] = data.get("value"), data.get("max")
            if data.get("pass_label"):
                self.job["pass"] = data["pass_label"]
            self.emit("progress", {"job": self.job})

    def _set_job(self, **job) -> None:
        resources.require(self.settings)   # every ComfyUI job starts only when there is disk and RAM to spare
        self.job = dict(job, started=time.time())
        self.emit("job", {"job": self.job})

    def _gpu(self, work: Callable[[], None]) -> None:
        c = self.settings["connections"]
        before = self.data()["state"].get("message", "")
        resources.require(self.settings)
        self.state(message="waiting for the GPU")
        with session(c["gpu_lock_file"], Manager(c["llm_manager_url"]), self.log):
            self.comfy = Comfy(c["comfy_url"])
            self.comfy.guard = resources.Guard(self.settings)
            self.state(message=before or "rendering")
            work()

    def _edits(self, plan: Plan) -> None:
        """Image edits the user asked for (paint + instruction, zoom, camera): each becomes a new, pinned candidate
        of its keyframe or reference picture. The old picture stays in `candidates`, so picking it again is the undo."""
        todo = list(self.data().get("edits_pending") or [])
        panos = list(self.data().get("panoramas_pending") or [])
        if not todo and not panos:
            return
        self._gpu(lambda: [self._make_edit(plan, e) for e in todo] + [self._make_panorama(plan, e) for e in panos])

    def _ideogram_ready(self, em: dict) -> bool:
        """ComfyUI lists the Ideogram 4.6 nodes and the edit models (a ComfyUI started before the update has not)."""
        g, _, _ = workflows.ideogram_edit(models=em, kind="instruct", source="x.png", mask=None, refs=[], prompt="x",
                                          src_size=(512, 512), seed=0, prefix="x",
                                          magic=bool(em.get("magic_prompt", True)))
        try:
            return not workflows.missing_models(g, self.comfy.object_info())
        except Exception:      # noqa: BLE001 - the job itself reports an unreachable ComfyUI
            return True

    def _make_panorama(self, plan: Plan, e: dict) -> None:
        """A 360° panorama around a keyframe (or location plate): the picture is placed looking straight ahead
        (panorama.place), the rest is painted by an inpaint edit, then the left/right join is turned to the middle
        and painted again. The user looks around it in the editor and captures views (POST .../panorama/capture)."""
        from . import panorama as pano
        self.check_stop()
        d = self.data()
        target = e["target"]
        src = self.p.dir / e["source"]

        def finish(status: str, rec: dict | None = None, error: str = "") -> None:
            def fn(x):
                x["panoramas_pending"] = [q for q in x.get("panoramas_pending", []) if q["id"] != e["id"]]
                if rec is not None:
                    x.setdefault("panoramas", {})[target] = rec
                elif error:
                    x.setdefault("panoramas", {}).setdefault(target, {}).update(error=error, t=time.time())
            self.p.update(fn)

        if not src.is_file():
            self.log(f"skipped the panorama of {target}: its picture is gone", "warn")
            finish("skipped")
            return
        em = edit_models(d, self.settings)
        engine = e.get("engine") or em["engine"]
        if engine != "ideogram" or not self._ideogram_ready(em):
            # Qwen Image 2.1 leaves the panorama grey (benchmark 2026-12-11): only Ideogram 4.6 paints one
            self.log(f"the panorama of {target} needs Ideogram 4.6 in ComfyUI (Settings → Models → Image edits; "
                     "restart ComfyUI after updating it)", "error")
            finish("error", error="needs Ideogram 4.6 (Qwen cannot paint panoramas)")
            return
        width = int(e.get("width") or em.get("panorama_width", 2048))
        folder = self.p.dir / "panoramas"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{target.replace(':', '_')}-{e['id']}"
        canvas, mask = pano.place(src, float(e["fov"]), width)
        canvas_p, mask_p = folder / f"{stem}-canvas.png", folder / f"{stem}-mask.png"
        canvas.save(canvas_p)
        mask.save(mask_p)
        seed = int(_h(e["id"])[:8], 16) % (2 ** 31)
        sub = f"moviemaker/{self.p.id}"
        label = f"panorama {target}"

        def paint(kind: str, source: Path, msk: Path, out: Path, step: str) -> None:
            self._set_job(kind="panorama", target=target, label=f"{label}: {step}")
            item = {"kind": kind, "prompt": e.get("prompt", "")}
            if engine == "ideogram":
                ideogram_job(self.comfy, models=em, kind="inpaint", prompt=ideogram_prompt(item), source=source,
                             mask=msk, refs=[], seed=seed, strength=1.0, grow=8, feather=8, zoom=1.0, box=None,
                             out=out, label=f"{label} ({step}) · Ideogram 4.6", on_event=self._on_comfy,
                             check_graph=self._check_graph, subfolder=sub, snapback=True)
            else:
                r = d["render"]
                q = _qwen(r)
                qe = {"kind": "inpaint", "prompt": ideogram_prompt(item), "strength": 1.0, "grow": 8, "feather": 8}
                edit_job(self.comfy, models=stage_models(d, "location"), edit=qe, prompt=qe["prompt"],
                         negative=r.get("qwen_negative", ""), source=source, mask=msk, refs=[], steps=q[0], cfg=q[1],
                         sampler=q[2], scheduler=q[3], seed=seed, ref_resolution=q[4],
                         extra_loras=_image_extra_loras(d), out=out, label=f"{label} ({step})",
                         on_event=self._on_comfy, check_graph=self._check_graph, subfolder=sub)

        try:
            raw = folder / f"{stem}-raw.png"
            paint("panorama", canvas_p, mask_p, raw, "painting all around")
            from PIL import Image
            with Image.open(raw) as im:
                rolled = pano.roll(im.convert("RGB").resize((width, width // 2), Image.LANCZOS))
            rolled_p, seam_p = folder / f"{stem}-rolled.png", folder / f"{stem}-seam.png"
            rolled.save(rolled_p)
            pano.seam_mask(width).save(seam_p)
            fixed = folder / f"{stem}-joined.png"
            paint("seam", rolled_p, seam_p, fixed, "joining the ends")
            with Image.open(fixed) as im:
                final = pano.roll(im.convert("RGB").resize((width, width // 2), Image.LANCZOS), -0.5)
            out = folder / f"{stem}.png"
            final.save(out)
        except (Cancelled, ResourceLow, GPUBusy):
            raise
        except Exception as ex:       # noqa: BLE001 - one failed panorama must not stop the film
            self.log(f"panorama of {target} failed: {ex}", "error")
            finish("error", error=str(ex)[:300])
            return
        rec = {"id": e["id"], "file": self.p.rel(out), "fov": float(e["fov"]), "source": e["source"],
               "size": [width, width // 2], "engine": engine, "prompt": e.get("prompt", ""), "t": time.time()}
        finish("done", rec)
        self.emit("asset", {"target": target, "panorama": rec["file"]})
        self.log(f"panorama of {target} ready")

    def _make_edit(self, plan: Plan, e: dict) -> None:
        self.check_stop()
        d = self.data()
        r = d["render"]
        target = e["target"]
        kind_key, _, ident = target.partition(":")
        is_kf = kind_key == "keyframe"
        entry = (d["shots"].get(ident, {}).get("keyframe") if is_kf else d["refs"].get(target)) or {}
        src = self.p.dir / e["source"]

        def finish(status: str, out: Path | None = None) -> None:
            def fn(x, out=out):
                x["edits_pending"] = [p for p in x.get("edits_pending", []) if p["id"] != e["id"]]
                x["edits_done"] = (x.get("edits_done", []) + [dict(e, status=status)])[-50:]
                ent = (x["shots"].get(ident, {}).get("keyframe") if is_kf else x["refs"].get(target))
                if out is not None and ent is not None:
                    rel = self.p.rel(out)
                    ent["candidates"] = list(ent.get("candidates") or [ent["file"]]) + [rel]
                    ent.update(file=rel, pinned=True, user=False, sig="edit:" + e["id"])
                    ent["edits"] = list(ent.get("edits") or []) + [
                        {"id": e["id"], "kind": e["kind"], "prompt": e.get("prompt", ""), "from": e["source"]}]
            self.p.update(fn)

        if not src.is_file() or not entry:
            self.log(f"skipped the edit of {target}: its picture is gone", "warn")
            finish("skipped")
            return
        shot = None
        if is_kf:
            try:
                shot = plan.shot(ident.removesuffix(END))[1]
            except Exception:       # noqa: BLE001
                shot = None
        stage = "keyframe" if is_kf else ("location" if kind_key == "prop" else kind_key)
        models = stage_models(d, stage, shot)
        q = _qwen(r)
        neg = r.get("qwen_negative", "")
        extra = _image_extra_loras(d)
        seed = int(_h(e["id"])[:8], 16) % (2 ** 31)
        label = f"edit {target} ({e['kind']})"
        self._set_job(kind="edit", target=target, label=label)
        out = self.p.dir / ("keyframes" if is_kf else "refs") / f"{target.replace(':', '_')}-edit-{e['id']}.png"
        sub = f"moviemaker/{self.p.id}"
        from PIL import Image
        with Image.open(src) as im:
            size = im.size
        if e["kind"] == "camera":
            cam = e.get("camera") or {}
            lora = d["models"].get("reangle_lora") or {}
            if not lora.get("name"):
                raise RuntimeError("no camera-angle LoRA is set up (Settings → Models)")
            models = dict(models, loras=list(models["loras"]) + [{"name": lora["name"], "enabled": True,
                                                                  "strength": float(lora.get("strength", 1.0))}])
            turbo = bool(r.get("qwen_turbo"))
            cq = q if turbo else (int(r.get("reangle_steps", 30)), float(r.get("reangle_cfg", 3.0)), "euler",
                                  "simple", q[4])
            image_job(self.comfy, models=models, prompt=f"<qma> {cam.get('view')} {cam.get('elevation')} "
                      f"{cam.get('distance')}", negative=neg, refs=[src], size=size, steps=cq[0], cfg=cq[1],
                      sampler=cq[2], scheduler=cq[3], seed=seed, ref_resolution=cq[4],
                      extra_loras=extra if turbo else [], out=out, label=label, on_event=self._on_comfy,
                      check_graph=self._check_graph, subfolder=sub)
        else:
            who = plan.character(e["character"]) if e.get("character") else None
            refs = []
            if who is not None:
                sheet = (d["refs"].get(f"character:{who.id}") or {}).get("file")
                if sheet and (self.p.dir / sheet).is_file():
                    refs.append(self.p.dir / sheet)
                else:
                    who = None
            mask = self.p.dir / e["mask"] if e.get("mask") else None
            em = edit_models(d, self.settings)
            engine = e.get("engine") or em["engine"]
            if engine == "ideogram" and not self._ideogram_ready(em):
                self.log("ComfyUI has no Ideogram 4.6 nodes or models loaded (restart ComfyUI after updating it); "
                         f"{target} is edited with Qwen instead", "warn")
                engine = "qwen"
            if engine == "ideogram":
                kind = "inpaint" if e["kind"] == "fill_view" else e["kind"]
                tries = 3 if e["kind"] == "fill_view" else 1
                for attempt in range(tries):
                    _, caption = ideogram_job(
                        self.comfy, models=em, kind=kind, prompt=ideogram_prompt(e, who), source=src,
                        mask=mask if kind == "inpaint" else None, refs=refs, seed=seed + 7919 * attempt,
                        strength=float(e.get("strength", 1.0)), grow=int(e.get("grow", 16)),
                        feather=int(e.get("feather", 12)), zoom=float(e.get("zoom", 1.3)), box=e.get("box"),
                        out=out, label=label + " · Ideogram 4.6", on_event=self._on_comfy,
                        check_graph=self._check_graph, subfolder=sub)
                    # Ideogram sometimes leaves the grey it was asked to paint (about 1 in 3, 2026-12-11): try again
                    if attempt + 1 < tries and _grey_left(out, mask) > 0.05:
                        self.log(f"{target}: the repaint left the grey area unpainted; trying another seed", "warn")
                        continue
                    break
                if caption:
                    e = dict(e, caption=caption[:4000])
            else:
                qe = dict(e)
                if qe["kind"] == "instruct":           # Qwen has no mask-free edit: redo the whole picture
                    qe.update(kind="inpaint", whole=True)
                elif qe["kind"] == "refine":
                    qe.update(kind="zoom_in", zoom=1.0, box=None)
                elif qe["kind"] == "fill_view":
                    qe.update(kind="inpaint", erase=False, strength=1.0, prompt=ideogram_prompt(e, who))
                edit_job(self.comfy, models=models, edit=qe, prompt=edit_prompt(qe, who), negative=neg, source=src,
                         mask=mask, refs=refs, steps=q[0], cfg=q[1], sampler=q[2], scheduler=q[3], seed=seed,
                         ref_resolution=q[4], extra_loras=extra, out=out, label=label, on_event=self._on_comfy,
                         check_graph=self._check_graph, subfolder=sub)
        finish("done", out)
        self.emit("asset", {"target": target, "file": self.p.rel(out)})
        self.log(f"edited {target}: {e['kind']}")

    def _poses(self, plan: Plan) -> None:
        """Pose pictures (shared by every film) that this plan names but that are not made yet."""
        adult = self.data().get("rating") == "adult"
        todo = {}
        for _, sh in plan.shots():
            e = poses.get(sh.pose_id) if sh.pose_id else None
            if e and not poses.image(e["id"]):
                if poses.allowed(e, adult):
                    todo[e["id"]] = e
                else:
                    self.log(f"pose {e['id']} is for adult films only; shot {sh.id} is made without it", "warn")
        if todo:
            self._draw_poses(list(todo.values()))

    def _pose_models(self, d: dict, e: dict) -> dict:
        """Image models for a pose picture. Adult poses add the library's adult Qwen LoRA (the bodies then touch
        properly); an all-ages pose never carries one, because the picture is shared by every film."""
        models = stage_models(d, "keyframe")
        lib = self.settings.get("lora_library", {})
        mature = [n for n, x in lib.items() if x.get("engine") == "qwen" and x.get("rating") == "mature"]
        loras = [l for l in models["loras"] if l["name"] not in mature]
        if e.get("rating") == "adult" and mature:
            have = {l["name"]: l for l in models["loras"] if l["name"] in mature}
            for n in mature[:1]:
                loras.append(have.get(n) or {"name": n, "enabled": True,
                                             "strength": float(lib[n].get("default_strength", 1.0)) * 0.8})
        return dict(models, loras=loras)

    def _make_pose(self, e: dict, attempt: int = 0) -> None:
        self.check_stop()
        d = self.data()
        r = d["render"]
        q = _qwen(r)
        turbo = (d["models"].get("qwen_turbo_lora") or {}).get("name")
        # real guidance (so the negative text works) and no speed LoRA: two bodies need the care
        steps, cfg = max(q[0], int(r.get("contact_steps", 20))), max(q[1], float(r.get("contact_cfg", 3.0)))
        extra = [l for l in _image_extra_loras(d) if l["name"] != turbo]
        negative = ", ".join(x for x in (r.get("qwen_negative", ""), poses.NEGATIVE) if x)
        label = f"pose picture: {e['title']}" + (f" (try {attempt + 1})" if attempt else "")
        self._set_job(kind="ref", target=f"pose:{e['id']}", label=label)
        out = self.p.dir / "work" / f"pose-{e['id']}-{attempt}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        image_job(self.comfy, models=self._pose_models(d, e), prompt=poses.prompt(e), negative=negative, refs=[],
                  size=workflows.keyframe_size(r), steps=steps, cfg=cfg, sampler=q[2], scheduler=q[3],
                  seed=(int(_h(e["id"])[:8], 16) + attempt * 7919) % (2 ** 31), ref_resolution=q[4],
                  extra_loras=extra, out=out, label=label, on_event=self._on_comfy, check_graph=self._check_graph,
                  subfolder=f"moviemaker/{self.p.id}")

    def _draw_poses(self, entries: list[dict]) -> None:
        """Draw pose pictures, look at each with the vision reviewer, and draw again (up to 3 tries) while a picture
        has extra limbs, a third figure or a wrongly sized setting. The best try is kept; older pictures are set aside."""
        d = self.data()
        name = d["llm"].get("reviewer") or self.settings["llm"].get("reviewer") or d["llm"].get("planner")
        prof = self.settings["llm"]["profiles"].get(name or "")
        llm = client(self.settings, name) if prof and prof.get("vision") and d["agent"].get("review_keyframes") else None
        if not llm:
            self.log("no vision reviewer is set up: pose pictures are drawn once and not checked", "warn")
        best: dict[str, tuple] = {}
        pending = list(entries)
        for attempt in range(3 if llm else 1):
            if not pending:
                break
            self._gpu(lambda: [self._make_pose(e, attempt) for e in pending])
            again = []
            for e in pending:
                f = self.p.dir / "work" / f"pose-{e['id']}-{attempt}.png"
                rv = None
                if llm:
                    self.state(message=f"checking the pose picture {e['id']}")
                    try:
                        rv = review_keyframe(llm, image=f, refs=[], prompt=poses.review_prompt(e), style="",
                                             log=self.log, blocking=e["blocking"], contact=True)
                    except LLMRefused as x:
                        self.log(f"the review of pose {e['id']} was declined: {x}", "warn")
                score = rv.score if rv else 7
                if e["id"] not in best or score > best[e["id"]][0]:
                    best[e["id"]] = (score, f, rv.model_dump() if rv else None)
                if rv and not rv.passed:
                    self.log(f"pose {e['id']} try {attempt + 1}: {rv.score}/10, {'; '.join(rv.problems[:3])}")
                    again.append(e)
            pending = again
        for pid, (score, f, rv) in best.items():
            poses.save_image(pid, f, rv)
            self.log(f"pose picture {pid} saved (review {score}/10)")

    def _pose_pictures(self, ids: list[str]) -> None:
        """Draw (or, with `redo`, draw again) pose pictures of the library, using this project's image models. The
        project's own state (its film, its approvals) is left exactly as it was."""
        before = copy.deepcopy(self.task.once.get("state") or self.data()["state"])   # as it was before it was queued
        adult = self.data().get("rating") == "adult"
        redo = bool(self.task.once.get("redo"))
        try:
            todo = [e for e in (poses.get(i) for i in ids) if e and (redo or not poses.image(e["id"]))]
            skip = [e["id"] for e in todo if not poses.allowed(e, adult)]
            if skip:
                self.log(f"adult poses are drawn from an adult project only; left out: {', '.join(skip)}", "warn")
            todo = [e for e in todo if e["id"] not in skip]
            if todo:
                self.log(f"drawing {len(todo)} pose pictures")
                self._draw_poses(todo)
            self.log("pose pictures ready")
        except Exception as e:  # noqa: BLE001 - the library job must never break the project it ran in
            self.log(f"pose pictures stopped: {e}", "error")
        finally:
            self.p.update(lambda x: x.update(state=before))
            self.emit("state", {"state": before})
            self.emit("job", {"job": None})

    def _images(self, plan: Plan, story: str) -> None:
        self._edits(plan)
        self._poses(plan)
        max_redo = int(self.data()["agent"].get("max_redo", 2))
        for round_ in range(max_redo + 2):
            d = self.data()
            sp = specs(d, plan, self.settings, self.p.dir, self.task.once)
            refs = [s for s in sp["refs"].values() if not s["current"]]
            kfs = [s for s in sp["keyframes"].values() if not s["current"]]
            if refs or kfs:
                self.state(stage="keyframes" if not refs else "refs",
                           message=f"{len(refs)} reference images, {len(kfs)} keyframes to make")
                self._gpu(lambda: self._make_images(plan, refs, kfs))
            if self._review(plan, round_ < max_redo):
                continue
            # a picture made in this round can be a reference of another one made in the same round (a painted last
            # frame uses its shot's first frame): that one's signature changes once its reference exists, so it is
            # stale now. Make it again in another round; without this an autonomous run stops at the clips with
            # "keyframes are missing" (with approvals, the next run made it).
            if refs or kfs:
                after = specs(self.data(), plan, self.settings, self.p.dir, self.task.once)
                if any(not s["current"] for s in [*after["refs"].values(), *after["keyframes"].values()]):
                    self.log("some pictures depend on pictures made just now: making them again with those references")
                    continue
            break

    def _make_images(self, plan: Plan, refs: list[dict], kfs: list[dict]) -> None:
        total = len(refs) + len(kfs)
        done = 0
        sub = f"moviemaker/{self.p.id}"
        for s in refs:
            self.check_stop()
            self.state(stage="refs", progress={"done": done, "total": total})
            self._set_job(kind="ref", target=s["key"], label=f"{s['kind']} sheet: {s['label']}")
            out = self.p.dir / "refs" / f"{s['key'].replace(':', '_')}-{s['sig'][:8]}.png"
            src = []
            if s.get("from_ref"):            # a place's second picture: its first one, turned round
                fe = self.data()["refs"].get(s["from_ref"]) or {}
                if not fe.get("file") or not (self.p.dir / fe["file"]).is_file():
                    self.log(f"{s['label']}: its first picture is missing, made later", "warn")
                    done += 1
                    continue
                src = [self.p.dir / fe["file"]]
            image_job(self.comfy, models=s["models"], prompt=s["prompt"], negative=s["negative"], refs=src,
                      size=s["size"], steps=s["q"][0], cfg=s["q"][1], sampler=s["q"][2], scheduler=s["q"][3],
                      seed=s["seed"], ref_resolution=s["q"][4], extra_loras=s["extra_loras"], out=out,
                      label=self.job["label"], on_event=self._on_comfy, check_graph=self._check_graph, subfolder=sub)
            pinned = s["key"] in self.task.pin

            def fn(d, s=s, out=out, pinned=pinned):
                d["refs"][s["key"]] = {"file": self.p.rel(out), "sig": s["sig"], "hard": s["hard"],
                                       "pinned": pinned, "user": False, "t": time.time()}
            self.p.update(fn)
            self.emit("asset", {"target": s["key"], "file": self.p.rel(out)})
            self.log(f"made {self.job['label']}")
            done += 1
        # keyframes need the refs' files: read them fresh
        for s in kfs:
            self.check_stop()
            self.state(stage="keyframes", progress={"done": done, "total": total})
            d = self.data()
            ref_files = [self.p.dir / d["refs"][k]["file"] for k, _ in s["refs"] if k in d["refs"]]
            for k, _ in s["refs"]:          # a painted last frame also gets its shot's first frame
                kf_ = (d["shots"].get(k.partition(":")[2]) or {}).get("keyframe") if k.startswith("keyframe:") else None
                if kf_:
                    ref_files.append(self.p.dir / kf_["file"])
            if s.get("pose"):
                if (self.p.dir / s["pose"]).is_file():
                    ref_files.append(self.p.dir / s["pose"])
                else:        # a library pose picture was set aside or is being redrawn: go on without it
                    self.log(f"pose picture {Path(s['pose']).name} is not there; keyframe {s['shot']} is made without it", "warn")
            files = []
            for c in range(s["candidates"]):
                self._set_job(kind="keyframe", target=s["key"],
                              label=f"keyframe {s['shot']}" + (f" ({c + 1}/{s['candidates']})"
                                                               if s["candidates"] > 1 else ""))
                out = self.p.dir / "keyframes" / f"{s['shot']}-{s['sig'][:8]}" \
                                                 f"{'' if c == 0 else f'-c{c + 1}'}.png"
                image_job(self.comfy, models=s["models"], prompt=s["prompt"], negative=s["negative"],
                          refs=ref_files, size=s["size"], steps=s["q"][0], cfg=s["q"][1], sampler=s["q"][2],
                          scheduler=s["q"][3], seed=s["seed"] + c, ref_resolution=s["q"][4],
                          extra_loras=s["extra_loras"], out=out, label=self.job["label"], on_event=self._on_comfy,
                          check_graph=self._check_graph, subfolder=sub)
                files.append(self.p.rel(out))
            pinned = s["key"] in self.task.pin

            def fn(d, s=s, files=files, pinned=pinned):
                st = d["shots"].setdefault(s["shot"], {})
                st["keyframe"] = {"file": files[0], "candidates": files, "sig": s["sig"], "hard": s["hard"],
                                  "pinned": pinned, "user": False, "review": None, "prompt": s["prompt"],
                                  "t": time.time()}
            self.p.update(fn)
            self.emit("asset", {"target": s["key"], "file": files[0]})
            self.log(f"made keyframe {s['shot']}" if not s["shot"].endswith(END) else
                     f"made the last frame of {s['shot'][:-len(END)]}")
            done += 1
        self.state(progress=None)

    def _review(self, plan: Plan, may_redo: bool) -> bool:
        """Review new keyframes. True when a keyframe was sent back to be made again."""
        d = self.data()
        if not d["agent"].get("review_keyframes"):
            return False
        name = d["llm"].get("reviewer")
        prof = self.settings["llm"]["profiles"].get(name or "")
        if not prof or not prof.get("vision"):
            return False
        llm = client(self.settings, name)
        redo = False
        todo = []
        for scene, shot in plan.shots():      # each keyframe, then a painted last frame after its first
            todo.append((scene, shot, shot.id, shot.blocking, shot.keyframe_prompt))
            todo.append((scene, shot, shot.id + END, end_blocking(shot), end_text(shot)))
            if shot.mid_keyframe:
                todo.append((scene, shot, shot.id + MID, shot.blocking, shot.mid_keyframe.prompt.strip()))
        for scene, shot, key, blocks, base in todo:
            d = self.data()
            st = d["shots"].get(key, {})
            kf = st.get("keyframe")
            if not kf or kf.get("review") or kf.get("user") or kf.get("pinned") or kf.get("derived"):
                continue
            self.check_stop()
            self.state(stage="review", message=f"reviewing keyframe {key}")
            ref_files = [(lbl, self.p.dir / d["refs"][k]["file"]) for k, lbl in keyframe_refs(plan, scene, shot)
                         if k in d["refs"]]
            best = None
            for i, f in enumerate(kf.get("candidates") or [kf["file"]]):
                try:
                    rv = review_keyframe(llm, image=self.p.dir / f, refs=ref_files, prompt=kf.get("prompt", ""),
                                         style=plan.style, log=self.log, contact=is_contact(shot),
                                         face_sheets=[plan.character(c).name for c in shot.characters if
                                                       face_sheet(plan.character(c), face_sheets(d["render"]))],
                                         blocking="; ".join(f"{plan.character(b.character).name}: {blocking_text(b)}"
                                                            for b in blocks if plan.character(b.character)))
                except LLMRefused as e:
                    self.log(f"review of {key} declined by the model: {e}", "warn")
                    rv = None
                if rv and (best is None or rv.score > best[1].score):
                    best = (i, rv)
            if best is None:
                continue
            i, rv = best
            ph = _h(base)
            tries = st.get("review_tries", {}).get(ph, 0)

            def fn(d, key=key, i=i, rv=rv, ph=ph, tries=tries):
                s2 = d["shots"][key]
                k2 = s2["keyframe"]
                k2["review"] = rv.model_dump()
                if i and k2.get("candidates"):
                    k2["file"] = k2["candidates"][i]
                if not rv.passed and may_redo:
                    s2.setdefault("review_tries", {})[ph] = tries + 1
                    if rv.revised_prompt:
                        s2["fix"] = {"for": ph, "prompt": rv.revised_prompt}
                    d.setdefault("seed_offsets", {})[f"keyframe:{key}"] = \
                        d.get("seed_offsets", {}).get(f"keyframe:{key}", 0) + 1
            if not rv.passed and may_redo and tries < int(d["agent"].get("max_redo", 2)):
                self.p.update(fn)
                self.log(f"keyframe {key} scored {rv.score}/10 — making it again: {'; '.join(rv.problems[:2])}")
                redo = True
            else:
                may = may_redo and tries < int(d["agent"].get("max_redo", 2))

                def keep(d, key=key, i=i, rv=rv):
                    k2 = d["shots"][key]["keyframe"]
                    k2["review"] = rv.model_dump()
                    if i and k2.get("candidates"):
                        k2["file"] = k2["candidates"][i]
                self.p.update(keep)
                self.log(f"keyframe {key}: {rv.score}/10" + ("" if rv.passed else
                         (" (kept; out of retries)" if not may else "")))
            self.emit("asset", {"target": f"keyframe:{key}"})
        return redo

    # ------------------------------------------------------------------------------------------ clips
    def _clips(self, plan: Plan) -> None:
        self._series_voices()
        d = self.data()
        sp = specs(d, plan, self.settings, self.p.dir, self.task.once)
        missing = [s for s in sp["keyframes"].values() if not s["current"]]
        todo = [s for s in sp["clips"].values() if not s["current"]]
        angles = [s for s in sp["reangles"].values() if not s["current"]]
        if missing and any(c["first"] or c["last"] for c in todo):
            raise RuntimeError(f"keyframes are missing for {', '.join(m['shot'] for m in missing[:5])}")
        if not todo and not angles:
            return
        self.state(stage="clips", message=f"{len(todo)} clips to render")
        self._gpu(lambda: self._make_clips(plan, len(todo) + len(angles)))

    def _make_clips(self, plan: Plan, total: int) -> None:
        """Render what is stale, in film order. With one keyframe per scene a clip depends on the one before it
        (its tail or last frame), so the specs are worked out again after every job."""
        timeout = float(self.settings["connections"].get("clip_timeout_s", 7200))
        tried: set[str] = set()
        n = 0
        while True:
            self.check_stop()
            d = self.data()
            sp = specs(d, plan, self.settings, self.p.dir, self.task.once)
            nxt = None
            for _, shot in plan.shots():
                ra = sp["reangles"].get(shot.id)
                if ra and not ra["current"]:
                    nxt = ("reangle", ra)
                    break
                if not sp["clips"][shot.id]["current"]:
                    nxt = ("clip", sp["clips"][shot.id])
                    break
            if nxt is None:
                break
            kind, s = nxt
            # the same signature stale again right after it was made: a loop. A new signature means its inputs changed
            # while it rendered (a keyframe picked, pinned or edited in the dashboard, a reviewer's pick): make it again
            mark = (s["key"], kind, s["sig"])
            if mark in tried:
                raise RuntimeError(f"{s['key']} is still out of date after it was made; stopping to avoid a loop")
            again = sum(1 for t in tried if t[:2] == mark[:2])
            if again >= 3:
                raise RuntimeError(f"{s['key']} changed while it was being made, {again} times; stopping")
            if again:
                self.log(f"{s['key']}: what it is made from changed while it rendered (a keyframe was picked, pinned "
                         f"or edited); making it again")
            tried.add(mark)
            self.state(stage="clips", progress={"done": min(n, total), "total": max(total, n + 1)})
            if kind == "reangle":
                self._make_reangle(s, d)
            else:
                self._make_clip(s, d, timeout)
            n += 1
        self.state(progress=None)

    def _make_reangle(self, s: dict, d: dict) -> None:
        src = (d["shots"].get(s["source"]) or {}).get("clip", {}).get("last", {}).get("file")
        if not src:
            raise RuntimeError(f"shot {s['source']} has no saved last frame to re-angle (render it again)")
        self._set_job(kind="keyframe", target=s["key"], label=f"new camera angle for {s['shot']}")
        out = self.p.dir / "keyframes" / f"{s['shot']}-{s['sig'][:8]}.png"
        image_job(self.comfy, models=s["models"], prompt=s["prompt"], negative=s["negative"],
                  refs=[self.p.dir / src], size=s["size"], steps=s["q"][0], cfg=s["q"][1], sampler=s["q"][2],
                  scheduler=s["q"][3], seed=s["seed"], ref_resolution=s["q"][4], extra_loras=s["extra_loras"],
                  out=out, label=self.job["label"], on_event=self._on_comfy, check_graph=self._check_graph,
                  subfolder=f"moviemaker/{self.p.id}")
        pinned = s["key"] in self.task.pin

        def fn(d, s=s, out=out, pinned=pinned):
            d["shots"].setdefault(s["shot"], {})["keyframe"] = {
                "file": self.p.rel(out), "candidates": [self.p.rel(out)], "sig": s["sig"], "hard": s["hard"],
                "pinned": pinned, "user": False, "review": None, "prompt": s["prompt"], "derived": "reangle",
                "t": time.time()}
        self.p.update(fn)
        self.emit("asset", {"target": s["key"], "file": self.p.rel(out)})
        self.log(f"made the new camera angle of {s['shot']}")

    def _tail_entries(self, path: Path, d: dict) -> dict:
        """What the next shot of the scene continues from: the clip's last frames (and sound) and its last frame."""
        if d["render"].get("keyframe_mode", "shot") != "scene":
            return {}
        overlap = int(d["render"].get("chain_overlap_frames", 22))
        tail = asm.extract_tail(path, overlap, path.with_name(path.stem + "-tail"))
        last = asm.extract_frame(path, asm.probe(path)["frames"] - 1, path.with_name(path.stem + "-last.png"))
        return {"tail": {"file": self.p.rel(tail), "hash": asm.tail_hash(path, overlap)},
                "last": {"file": self.p.rel(last), "hash": file_hash(last)}}

    def _make_clip(self, s: dict, d: dict, timeout: float) -> None:
        sub = f"moviemaker/{self.p.id}"
        kf = lambda sid: self.p.dir / d["shots"][sid]["keyframe"]["file"]  # noqa: E731
        first = kf(s["first"]) if s["first"] else None
        last = kf(s["last"]) if s["last"] else None
        refs = [self.p.dir / d["refs"][k]["file"] for k, _ in s["refs"] if k in d["refs"]]
        mids = [(kf(k), i) for k, i in s.get("mids") or []]
        audios = [self.p.dir / f for _, f in s.get("voices") or []]
        tail = None
        if s.get("tail_of"):
            tail = self.p.dir / d["shots"][s["tail_of"]]["clip"]["tail"]["file"]
        self._set_job(kind="clip", target=s["key"], label=f"clip {s['shot']} ({s['mode']}, "
                      f"{s['frames']} frames)", **{"pass": "pass 1"})
        out = self.p.dir / "clips" / f"{s['shot']}-{s['sig'][:8]}.mp4"
        path, _ = clip_job(self.comfy, mode=s["mode"], prompt=s["prompt"], frames=s["frames"], size=s["size"],
                           first=first, last=last, refs=refs, p1=s["p1"], p2=s["p2"], render=d["render"],
                           seed=s["seed"], seed2=s["seed2"], previews=d.get("previews"), out=out,
                           label=self.job["label"], on_event=self._on_comfy, check_graph=self._check_graph,
                           subfolder=sub, timeout=timeout, tail=tail, mids=mids, audios=audios)
        still = poster(path, path.with_suffix(".jpg"))
        extra = self._tail_entries(path, d)
        pinned = s["key"] in self.task.pin

        def fn(d, s=s, path=path, still=still, pinned=pinned, extra=extra):
            d["shots"].setdefault(s["shot"], {})["clip"] = {
                "file": self.p.rel(path), "poster": self.p.rel(still) if still else "", "sig": s["sig"],
                "hard": s["hard"], "pinned": pinned, "user": False, "mode": s["mode"], "t": time.time(),
                "trim_first": s.get("trim_first", 0), **extra}
        self.p.update(fn)
        self.emit("asset", {"target": s["key"], "file": self.p.rel(path)})
        self.log(f"rendered clip {s['shot']}")
        try:
            self._take_voice(s, path)
        except (ComfyError, RuntimeError, OSError, ValueError) as e:     # a sample is a bonus: never fail the clip
            self.log(f"no voice sample from {s['shot']}: {e}", "warn")

    # ------------------------------------------------------------------------------------------ voices
    def _take_voice(self, s: dict, clip: Path) -> None:
        """After a clip: keep a clean 2–5 s sample of its speaker's voice when exactly one person speaks in it and
        they have no sample yet (render.voice_refs 'auto'). Later clips where they speak get it as <Audio N>, so
        H3 stops inventing a new voice each time (idea from Filmworkbench, MIT)."""
        d = self.data()
        plan = self.p.plan()
        if d["render"].get("voice_refs", "off") != "auto" or plan is None:
            return
        _, shot = plan.shot(s["shot"])
        cid = dialogue.sole_speaker(plan, shot)
        if not cid or cid in usable_voices(d, self.p.dir) or not plan.character(cid):
            return
        name = plan.character(cid).name
        work = self.p.dir / "work" / "voice"
        wav = sound.extract_audio(clip, work / f"{s['shot']}.wav", start=int(s.get("trim_first") or 0) / 24)
        src, separated = wav, False
        if sound.engines(self.settings)["separator"]["ok"]:       # the voice alone, without music and effects
            m = d.get("models", {}).get("sound") or self.settings["models"]["sound"]
            g, v_id, _ = workflows.separate(audio=self.comfy.upload(wav, "moviemaker/sound"), model=m["separator"],
                                            prefix=f"moviemaker/{self.p.id}/voice/{s['shot']}")
            entry = self.comfy.run(g, self._on_comfy, label=f"voice sample of {name}")
            files = self.comfy.outputs(entry, v_id)
            if files:
                src = self.comfy.download(files[0], work / f"{s['shot']}-voices{Path(files[0]['filename']).suffix}")
                separated = True
        begin, end = sound.speech_span(src)
        length = min(5.0, end - begin)
        if length < 2.0:
            self.log(f"{s['shot']}: under 2 s of clear speech from {name}, no voice sample yet")
            return
        out = unique_path(self.p.dir / "sound" / "voice", f"{cid}-{s['shot']}", ".wav")
        sound.extract_audio(src, out, max(0.0, begin - 0.1), length + 0.2)
        heard = ""
        if not separated:             # the whole sound: make sure there are words in it, not just music
            try:
                heard = sound.transcribe(self.settings, out)
            except Exception as e:  # noqa: BLE001 - no transcriber: keep the sample
                self.log(f"could not check the voice sample of {name} ({e}); keeping it", "warn")
                heard = None
            if heard is not None and dialogue.word_count(heard) < 2:
                self.log(f"{s['shot']}: no words heard in {name}'s sample, no voice sample yet")
                return
        record = {"file": self.p.rel(out), "shot": s["shot"], "length": round(length + 0.2, 2), "auto": True,
                  "separated": separated, "heard": heard or "", "t": time.time()}
        self.p.update(lambda x: x.setdefault("voices", {}).setdefault(cid, record))
        self.emit("asset", {"target": f"voice:{cid}", "file": record["file"]})
        self.log(f"kept a {record['length']:.1f} s sample of {name}'s voice from {s['shot']}: later shots where "
                 f"{name} speaks use it")
        self._share_voice(cid, out)

    def _share_voice(self, cid: str, src: Path) -> None:
        """An episode's new voice sample of a series character becomes the series' own, for every later episode."""
        sp, bible = self._series()
        if sp is None or bible is None or not any(c.id == cid for c in bible.characters):
            return
        if cid in usable_voices(sp.load(), sp.dir):
            return
        dst = unique_path(sp.dir / "sound" / "voice", f"{cid}-{self.p.id}", src.suffix)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
        rec = {"file": sp.rel(dst), "from": self.p.id, "auto": True, "t": time.time()}
        sp.update(lambda x: x.setdefault("voices", {}).setdefault(cid, rec))
        self.log(f"the series keeps this voice of {cid} for its next episodes")

    def _series_voices(self) -> None:
        """Copy the series' voice samples into the episode for characters that have none here yet (a copy stays put
        when the series' sample changes later, like the pictures)."""
        sp, _ = self._series()
        if sp is None or self.data()["render"].get("voice_refs", "off") != "auto":
            return
        mine = usable_voices(self.data(), self.p.dir)
        for cid, v in usable_voices(sp.load(), sp.dir).items():
            if cid in mine:
                continue
            src = sp.dir / v["file"]
            dst = self.p.dir / "sound" / "voice" / f"series-{cid}-{file_hash(src)[:8]}{src.suffix}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.is_file():
                dst.write_bytes(src.read_bytes())
            rec = {"file": self.p.rel(dst), "series": True, "t": time.time()}
            self.p.update(lambda x, cid=cid, rec=rec: x.setdefault("voices", {}).setdefault(cid, rec))

    # ------------------------------------------------------------------------------------------ fixes
    def _fixes(self, plan: Plan) -> None:
        """Review fixes waiting to run: 'patch' regenerates frames a..b of a clip (fl2va pinned to the clip's own
        frames at both ends) and splices them in; 'trim' cuts frames out. Later frames go first, so earlier
        frame numbers stay valid."""
        d = self.data()
        todo = [f for f in d.get("fixes_pending", []) if f.get("action") in ("patch", "trim")]
        if not todo:
            return
        todo.sort(key=lambda f: (f["shot_id"], -int(f["start_frame"])))
        patches = [f for f in todo if f["action"] == "patch"]
        self.state(stage="fixes", message=f"{len(patches)} patches, {len(todo) - len(patches)} trims")
        if patches:
            self._gpu(lambda: self._run_fixes(plan, todo))
        else:
            self._run_fixes(plan, todo)

    def _run_fixes(self, plan: Plan, todo: list[dict]) -> None:
        sub = f"moviemaker/{self.p.id}"
        for n, f in enumerate(todo):
            self.check_stop()
            self.state(progress={"done": n, "total": len(todo)})
            d = self.data()
            clip = d["shots"].get(f["shot_id"], {}).get("clip")
            if not clip:
                self._fix_done(f, "skipped", "the shot has no clip")
                continue
            src = self.p.dir / clip["file"]
            tag = _h(json.dumps(f, sort_keys=True))[:8]
            out = self.p.dir / "clips" / f"{f['shot_id']}-fix-{tag}.mp4"
            if f["action"] == "trim":
                a, b = int(f["start_frame"]), int(f["end_frame"])
                self.log(f"trimming frames {a}-{b} of {f['shot_id']}")
                asm.splice(src, a, b, out, segment=None)
                info = {"a": a, "b": b}
            else:
                sp = specs(d, plan, self.settings, self.p.dir)["clips"][f["shot_id"]]
                self._set_job(kind="patch", target=f"clip:{f['shot_id']}",
                              label=f"patch {f['shot_id']} frames {f['start_frame']}-{f['end_frame']}",
                              **{"pass": "pass 1"})
                out, info = patch_job(self.comfy, clip=src, a=int(f["start_frame"]), b=int(f["end_frame"]),
                                      prompt=f["prompt"], keep=f.get("keep", "both"), spec=sp, render=d["render"],
                                      previews=d.get("previews"), out=out, work=self.p.dir / "work" / "fixes",
                                      label=self.job["label"], on_event=self._on_comfy,
                                      check_graph=self._check_graph, subfolder=sub,
                                      timeout=float(self.settings["connections"].get("clip_timeout_s", 7200)))
            still = poster(out, out.with_suffix(".jpg"))
            extra = self._tail_entries(out, d)           # a patch that changes the last frames redoes what follows

            def fn(x, f=f, out=out, still=still, info=info, src=src, extra=extra):
                c = x["shots"][f["shot_id"]]["clip"]
                c.update(extra)
                c.setdefault("history", []).append(c["file"])
                # not pinned: the patched file keeps the clip's signature, so editing the shot later renders it
                # fresh (the patches belong to that render)
                c.update(file=self.p.rel(out), poster=self.p.rel(still) if still else c.get("poster", ""))
                c.setdefault("fixes", []).append({"id": f["id"], "action": f["action"], **info})
            self.p.update(fn)
            self._fix_done(f, "done", "")
            self.emit("asset", {"target": f"clip:{f['shot_id']}", "file": self.p.rel(out)})
            self.log(f"{f['action']} done: {f['shot_id']} frames {info.get('a')}-{info.get('b')}")
        self.state(progress=None)

    def _sound_fixes_done(self) -> None:
        """Sound and re-voice fixes from the review are in the film once it is written."""
        def fn(x):
            done = x.pop("fixes_sound", [])
            ids = {f.get("comment_id") for f in done}
            x.setdefault("fixes_done", []).extend(dict(f, status="done", note="", t=time.time()) for f in done)
            for c in x.get("review", {}).get("comments", []):
                if c["id"] in ids and c["status"] == "fixing":
                    c["status"] = "fixed"
        self.p.update(fn)

    def _fix_done(self, f: dict, status: str, note: str) -> None:
        def fn(x):
            x["fixes_pending"] = [g for g in x.get("fixes_pending", []) if g["id"] != f["id"]]
            x.setdefault("fixes_done", []).append(dict(f, status=status, note=note, t=time.time()))
            still = {g.get("comment_id") for g in x["fixes_pending"]}
            for c in x.get("review", {}).get("comments", []):
                if c["id"] == f.get("comment_id"):
                    if status == "done":
                        c["status"] = "fixed"
                    elif c["id"] not in still:
                        c["status"] = "open"          # the fix failed: the comment needs another plan
        self.p.update(fn)

    # ------------------------------------------------------------------------------------------- film
    # ------------------------------------------------------------------------------------------ sound
    def _sound(self, plan: Plan) -> None:
        d = self.data()
        spec = sound.effective(d)
        if sound.is_default(spec) and not spec.get("review_stems"):
            return
        film_rating = d.get("rating") or "all_ages"
        problems = sound.check_content(spec, film_rating) + sound.check_models(self.settings, film_rating)
        if problems:
            raise Refused("sound: " + "; ".join(problems))
        todo = [a for a in sound.asset_specs(d, plan, self.settings, self.p.dir).values() if not a["current"]]
        if not todo:
            return
        for kind in {a["kind"] for a in todo}:
            sound.require_engine(self.settings, {"stem": "separator", "narration": "narration", "sfx": "sfx",
                                                 "revoice": "narration"}[kind])
        self.state(stage="sound", message=f"{len(todo)} sounds to make", progress={"done": 0, "total": len(todo)})
        self._gpu(lambda: self._make_sounds(todo))

    def _make_sounds(self, todo: list[dict]) -> None:
        d = self.data()
        m = d.get("models", {}).get("sound") or self.settings["models"]["sound"]
        work = self.p.dir / "work" / "sound"
        folder = self.p.dir / "sound"
        prefix = f"moviemaker/{self.p.id}/sound"
        for i, a in enumerate(todo):
            self.check_stop()
            self.state(progress={"done": i, "total": len(todo)})
            key = {"stem": f"stem:{a.get('shot')}", "narration": f"narration:{(a.get('item') or {}).get('id')}",
                   "sfx": f"sfx:{(a.get('item') or {}).get('id')}",
                   "revoice": f"revoice:{(a.get('item') or {}).get('shot')}"}[a["kind"]]
            tag = key.replace(":", "_")
            record: dict = {"sig": a["sig"], "t": time.time()}
            if a["kind"] == "stem":
                self._set_job(kind="sound", target=a["shot"], label=f"separate the voices of {a['shot']}")
                wav = sound.extract_audio(self.p.dir / a["clip"], work / f"{tag}.wav")
                g, v_id, r_id = workflows.separate(audio=self.comfy.upload(wav, "moviemaker/sound"),
                                                   model=m["separator"], prefix=f"{prefix}/{tag}")
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                for nid, field, name in ((v_id, "file", "voices"), (r_id, "rest", "rest")):
                    files = self.comfy.outputs(entry, nid)
                    if not files:
                        raise ComfyError(f"{self.job['label']}: ComfyUI returned no {name} track")
                    dst = folder / f"{tag}-{name}-{a['sig'][:8]}{Path(files[0]['filename']).suffix}"
                    self.comfy.download(files[0], dst)
                    record[field] = self.p.rel(dst)
            elif a["kind"] == "narration":
                n = a["item"]
                v = dict(n.get("voice") or {})
                self._set_job(kind="sound", target=n["id"], label=f"narration {n['id']}")
                ref = None
                if v.get("kind") == "clone":
                    if not v.get("ref") or not (self.p.dir / v["ref"]).is_file():
                        raise RuntimeError(f"narration {n['id']}: upload the voice to copy first")
                    if not v.get("ref_text"):
                        self.log(f"narration {n['id']}: transcribing the voice reference")
                        v["ref_text"] = sound.transcribe(self.settings, self.p.dir / v["ref"])
                    ref = self.comfy.upload(self.p.dir / v["ref"], "moviemaker/sound")
                g, save = workflows.tts(text=n.get("text", ""), seed=int(n.get("seed", 1)), prefix=f"{prefix}/{tag}",
                                        voice=v, reference=ref, lang=n.get("lang", "Auto"),
                                        speed=float(n.get("speed", 1.0)), steps=int(m.get("tts_steps", 32)))
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                record["file"] = self._take_audio(entry, save, folder / f"{tag}-{a['sig'][:8]}", n.get("text", ""))
            elif a["kind"] == "revoice":
                r_ = a["item"]
                sid = r_["shot"]
                self._set_job(kind="sound", target=sid, label=f"re-voice {sid}")
                stem = (self.data().get("sound_assets") or {}).get(a["stem"]) or {}
                if not stem.get("file"):
                    raise RuntimeError(f"re-voice {sid}: its voices could not be separated")
                voices = self.p.dir / stem["file"]
                text = r_.get("text") or sound.transcribe(self.settings, voices)
                if not text.strip():
                    raise RuntimeError(f"re-voice {sid}: no speech was heard in the shot; type its words")
                ref_text = r_.get("ref_text") or sound.transcribe(self.settings, self.p.dir / r_["ref"])
                self.log(f"re-voice {sid}: saying “{text[:80]}” in the chosen voice")
                g, save = workflows.tts(text=text, seed=int(r_.get("seed", 1)), prefix=f"{prefix}/{tag}",
                                        voice={"kind": "clone", "ref_text": ref_text},
                                        reference=self.comfy.upload(self.p.dir / r_["ref"], "moviemaker/sound"),
                                        lang=r_.get("lang", "Auto"), steps=int(m.get("tts_steps", 32)))
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                raw = self.p.dir / self._take_audio(entry, save, work / f"{tag}-raw-{a['sig'][:8]}", text)
                start, end = sound.speech_span(voices)
                rest = self.p.dir / stem["rest"] if stem.get("rest") else None
                v_out, mixed = sound.fit_speech(raw, rest, start, end, sound.duration(voices),
                                                folder / f"{tag}-voice-{a['sig'][:8]}.flac",
                                                folder / f"{tag}-{a['sig'][:8]}.flac")
                record.update(file=self.p.rel(mixed), voice=self.p.rel(v_out), text=text)
            else:
                s_ = a["item"]
                self._set_job(kind="sound", target=s_["id"], label=f"sound effect {s_['id']}")
                video = None
                if a.get("picture"):
                    c = d["shots"][s_["shot"]]["clip"]["file"]
                    seg = sound.cut_video(self.p.dir / c, work / f"{tag}.mp4", float(s_.get("offset", 0)),
                                          max(float(s_.get("duration", 4.0)), workflows.SFX_MIN_S))
                    if sound.duration(seg) >= workflows.SFX_MIN_S:
                        video = self.comfy.upload(seg, "moviemaker/sound")
                    else:       # the clip ends too soon after the offset for MMAudio to follow it: prompt only
                        self.log(f"{self.job['label']}: too little picture left in the clip, made from the prompt alone")
                g, save = workflows.sfx(prompt=s_.get("prompt", ""), negative=s_.get("negative", "speech, music"),
                                        duration=float(s_.get("duration", 4.0)), models=m, seed=int(s_.get("seed", 1)),
                                        prefix=f"{prefix}/{tag}", video=video)
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                record["file"] = self._take_audio(entry, save, folder / f"{tag}-{a['sig'][:8]}", "")

            def fn(x, key=key, record=record):
                x.setdefault("sound_assets", {})[key] = record
            self.p.update(fn)
            self.emit("asset", {"target": key, "file": record.get("file")})
            self.log(f"made {self.job['label']}")

    def _take_audio(self, entry: dict, node: str, stem: Path, text: str) -> str:
        files = self.comfy.outputs(entry, node)
        if not files:
            raise ComfyError(f"{self.job['label']}: ComfyUI returned no audio")
        dst = stem.with_suffix(Path(files[0]["filename"]).suffix or ".flac")
        self.comfy.download(files[0], dst)
        # TTS-Audio-Suite answers a failure with about a second of silence: catch that instead of using it
        secs = sound.duration(dst)
        if text and secs < 1.2 and len(text.split()) > 3:
            raise ComfyError(f"{self.job['label']}: the voice engine returned {secs:.1f} s for {len(text.split())} "
                             "words (it failed; see ComfyUI's log)")
        return self.p.rel(dst)

    def _film(self, plan: Plan) -> None:
        d = self.data()
        sp = specs(d, plan, self.settings, self.p.dir)
        if sp["film"]["current"]:
            return
        resources.require(self.settings)
        self.state(stage="film", message="assembling the film", progress=None)
        clips = []
        cut_shots, ranges = film_cuts(d, plan)
        joined = True                 # this clip follows the one before it in the plan (no shot cut in between)
        for scene, shot in plan.shots():
            if shot.id in cut_shots:
                joined = False
                continue
            c = d["shots"][shot.id]["clip"]
            clips.append((self.p.dir / c["file"], c.get("mode") == "fl2va", scene.id, shot.id,
                          int(c.get("trim_first", 0)), ranges.get(shot.id, []), joined))
            joined = True
        if cut_shots:
            self.log(f"left out of the film: {', '.join(s for s in cut_shots)}")
        title = SR.film_title(d, plan)        # an episode: '<Series> – E01 – <Episode>'
        out = unique_path(self.p.dir, film_filename(title), ".mp4")
        spec = sound.effective(d)
        assets = d.get("sound_assets") or {}
        if sound.is_default(spec):
            music = d["render"].get("music_file")
            _, timeline = asm.assemble(clips=clips, render=d["render"], size=workflows.final_size(d["render"]),
                                       title=title, work=self.p.dir / "work" / "assemble", out=out,
                                       music=self.p.dir / music if music else None, log=self.log)
        else:
            # the sound layers replace the old music option; each clip's own sound is whole, a stem, or silent
            revoiced = {r["shot"] for r in spec.get("revoice") or []}
            quiet = sound.silenced(spec)
            if sound.needs_stems(spec) or revoiced or quiet:
                mode = spec["video"]["mode"]
                swapped = []
                for c in clips:
                    path, fl2va, scene_id, shot_id = c[:4]
                    rest = c[4:]
                    rv = assets.get(f"revoice:{shot_id}") or {}
                    if shot_id in revoiced and rv.get("file") and mode in ("full", "dialogue"):
                        # the re-voiced speech (over the shot's own effects, or alone in dialogue mode)
                        f = rv["voice"] if mode == "dialogue" else rv["file"]
                        path = sound.clip_with_audio(path, self.p.dir / f, self.p.dir / "work" / "sound" /
                                                     f"{shot_id}-revoiced-{mode}-{rv['sig'][:8]}.mp4")
                        swapped.append((path, fl2va, scene_id, shot_id, *rest))
                        continue
                    if not sound.needs_stems(spec) and shot_id not in quiet:
                        swapped.append((path, fl2va, scene_id, shot_id, *rest))
                        continue
                    which = "file" if mode == "dialogue" and shot_id not in quiet else "rest"      # a quiet shot: its effects without the voices
                    a = assets.get(f"stem:{shot_id}") or {}
                    if a.get(which) and (self.p.dir / a[which]).is_file():
                        path = sound.clip_with_audio(path, self.p.dir / a[which], self.p.dir / "work" / "sound" /
                                                     f"{shot_id}-{mode}-{a['sig'][:8]}.mp4")
                    else:
                        self.log(f"{shot_id}: no separated sound yet; its whole sound is used", "warn")
                    swapped.append((path, fl2va, scene_id, shot_id, *rest))
                clips = swapped
            _, timeline = asm.assemble(clips=clips, render=dict(d["render"], audio="keep"),
                                       size=workflows.final_size(d["render"]), title=title,
                                       work=self.p.dir / "work" / "assemble", out=out, music=None, log=self.log)
            self.state(message="mixing the sound")
            sound.mix(film=out, timeline=timeline, spec=spec, pdir=self.p.dir, assets=assets, out=out, log=self.log)
        jpg = unique_path(self.p.dir, out.stem, ".jpg")
        poster(out, jpg)
        srt = None
        if d["render"].get("subtitles"):
            try:
                srt = subtitles.write(self.data(), plan, self.p.dir, out, timeline)
            except Exception as e:  # noqa: BLE001 - subtitles are a bonus: never fail the film
                self.log(f"no subtitles: {e}", "warn")

        def fn(x):
            x["film"] = {"sig": sp["film"]["sig"], "file": self.p.rel(out), "poster": self.p.rel(jpg),
                         "timeline": timeline, "t": time.time(), "subtitles": self.p.rel(srt) if srt else ""}
            x["film_file"] = self.p.rel(out)
        self.p.update(fn)
        self.emit("asset", {"target": "film", "file": self.p.rel(out)})
        if srt:
            self.log(f"wrote the subtitles {srt.name}")
        if d["agent"].get("story_check") == "after_film":
            from . import storycheck
            try:
                storycheck.run(self.p, self.settings, self.log)
            except Exception as e:  # noqa: BLE001 - a review aid: the film is done either way
                self.log(f"story check failed: {e}", "warn")


# =========================================================================================== worker
class Worker:
    """One GPU worker: tasks run one after another. Shared by the dashboard and the CLI."""

    def __init__(self, emit: Emit):
        self.emit = emit
        self.q: "queue.Queue[Task]" = queue.Queue()
        self.pending: list[Task] = []
        self.current: Runner | None = None
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="moviemaker-worker")
        self.thread.start()

    def submit(self, task: Task) -> None:
        with self.lock:
            if any(t.project == task.project for t in self.pending):
                # one queued run per project: merge the new request into it
                old = next(t for t in self.pending if t.project == task.project)
                old.until = task.until if (old.until and task.until) else None
                old.once.update(task.once)
                old.pin += task.pin
                return
            self.pending.append(task)
        Project(task.project).update(lambda d: d["state"].update(status="queued", error=""))
        self.emit(task.project, "state", {"state": Project(task.project).load()["state"]})
        self.q.put(task)

    def queue_list(self) -> list[str]:
        with self.lock:
            return [t.project for t in self.pending]

    def stop(self, project: str, how: str) -> bool:
        """how: 'pause' (after the current job) or 'cancel' (interrupt ComfyUI now)."""
        with self.lock:
            for t in list(self.pending):
                if t.project == project:
                    self.pending.remove(t)
                    p = Project(project)
                    p.update(lambda d: d["state"].update(status="paused" if how == "pause" else "cancelled"))
                    self.emit(project, "state", {"state": p.load()["state"]})
                    return True
            r = self.current
        if r and r.p.id == project:
            if how == "pause":
                r.pause.set()
            else:
                r.cancel.set()
                if r.comfy:
                    r.comfy.interrupt()
            return True
        return False

    def _loop(self) -> None:
        while True:
            task = self.q.get()
            with self.lock:
                if task not in self.pending:
                    continue
                self.pending.remove(task)
                self.current = Runner(task, config.load(), self.emit)
            try:
                self.current.run()
            except Exception:  # noqa: BLE001 - the worker thread must outlive any bug, or the queue stops for good
                log.exception("worker: run of %s crashed", task.project)
                try:
                    Project(task.project).update(lambda d: d["state"].update(
                        status="error", error="internal error: see the dashboard's server log", progress=None))
                    self.emit(task.project, "state", {"state": Project(task.project).load()["state"]})
                except Exception:  # noqa: BLE001
                    log.exception("worker: could not mark %s as failed", task.project)
            finally:
                with self.lock:
                    self.current = None


def recover_interrupted() -> None:
    """At start-up: a project left 'running' or 'queued' by a stopped server is marked paused."""
    from .project import list_projects
    for d in list_projects():
        if d["state"].get("status") in ("running", "queued"):
            Project(d["id"]).update(lambda x: x["state"].update(status="paused",
                                                                 message="the server restarted; press Resume"))


def propose(project: Project, instruction: str, settings: dict, log: Callable[[str], None]) -> dict:
    """Director chat: the LLM turns an instruction into plan operations (not applied yet)."""
    plan = project.plan()
    if plan is None:
        raise LLMError("there is no plan yet")
    d = project.load()
    llm = client(settings, d["llm"].get("planner") or settings["llm"]["planner"])

    def check(out) -> list[str]:
        try:
            new = apply_ops(plan, out.ops)
        except (StopIteration, ValueError, KeyError, AttributeError) as e:
            return [f"an operation refers to something that does not exist: {e}"]
        return plan_problems(new, d["render"])

    adult = rating.rate(plan, project.story(), Runner._notes(d))[0] == "adult"
    extra = G.block(G.used_ids(d, plan), "chat", adult)
    out = director(llm, plan.model_dump(mode="json"), instruction, log, check, extra=extra,
                   history=project.chat_load()[-6:])
    return {"summary": out.summary, "ops": [o.model_dump() for o in out.ops]}
