"""Settings: defaults <- .env <- data/settings.json (what the dashboard saves).

The dashboard owns the settings. `.env` only seeds the first run and fills in values the UI never set.
API keys live in data/settings.json (mode 0600) and leave this module only masked (see `public()`).
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PROJECTS = ROOT / "projects"
PROMPTS_DEFAULT = ROOT / "prompts"
PROMPTS_USER = DATA / "prompts"
SETTINGS_FILE = DATA / "settings.json"

STAGES = ("character", "location", "keyframe", "video_pass1", "video_pass2")
IMAGE_STAGES = ("character", "location", "keyframe")
RUN_MODES = ("autonomous", "pause_after_keyframes", "pause_after_plan_and_keyframes")
PACES = {
    "slow": {"wps": 2.0, "text": "Slow pace: one clear action per shot, room for pauses, glances and reactions; at most "
             "one short line of dialogue per shot; establishing and reaction shots are welcome; prefer the longer "
             "shot lengths."},
    "normal": {"wps": 2.5, "text": "Normal pace: one or two actions per shot; dialogue lines short enough to be said "
               "calmly."},
    "fast": {"wps": 3.0, "text": "Fast pace: two or three quick actions per shot, brisk exchanges, short reaction "
             "shots, prefer the shorter shot lengths."},
}
CLIP_MODES = ("auto", "i2va", "fl2va", "ref2va", "t2va")

_lock = threading.RLock()


def read_env(path: Path = ROOT / ".env") -> dict[str, str]:
    """KEY=VALUE lines; an unquoted value loses a trailing '  # comment'. Real environment variables win."""
    out: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) >= 2:
                value = value[1:-1]
            else:
                value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
            out[key] = value
    for key in list(out):
        if key in os.environ:
            out[key] = os.environ[key]
    return out


def _env_bool(v: str | None, default: bool) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _num(v, default, cast=float):
    try:
        return cast(v) if v not in (None, "") else default
    except ValueError:
        return default


QWEN_UNET = "qwen-image-2.1-UC-int8_convrot.safetensors"
H3_UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
H3_TURBO = "minimax/minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors"
QWEN_QMA = "qwen-image-2.1/qwen-image-2.1-qma-camera-angles.safetensors"
QWEN_TURBO = "qwen-image-2.1/chatrlabs-omni-turbo-8step-fp32.safetensors"
IDEOGRAM_UNET = "ideogram_4.6_int8_convrot.safetensors"
IDEOGRAM_MAGIC = "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors"


def default_edit_models() -> dict:
    """Image edits (paint, describe, zoom, panorama): Ideogram 4.6 Dev or the keyframe model (Qwen Image 2.1)."""
    return {"engine": "ideogram",          # ideogram | qwen
            "unet": IDEOGRAM_UNET, "clip": "qwen3vl_8b_int8_convrot.safetensors", "clip_type": "ideogram4",
            "vae": "flux2-vae.safetensors", "magic_lora": IDEOGRAM_MAGIC,
            "magic_prompt": True,           # the magic prompt LoRA writes the JSON edit caption (off = our own JSON)
            "steps": 12, "snapback": True, "loras": [],
            "panorama_width": 2048}         # the 360 panorama is panorama_width x panorama_width/2


def default_render() -> dict:
    """Render options of one project (the 'final' preset values)."""
    return {
        "quality": "final",
        "orientation": "16:9",          # 16:9 | 9:16 | custom
        "custom_width": 1280, "custom_height": 720,
        "pass1_resolution": "768p",     # 480p | 544p | 768p | custom (custom = custom_width x custom_height)
        "pass1_steps": 20, "sampler": "res_multistep", "scheduler": "simple",
        "pass2_enabled": True, "pass2_scale": 1.0, "pass2_steps": 4, "pass2_denoise": 0.35,
        "pass2_inherit_loras": True,    # pass 2 runs on pass 1's LoRA chain plus its own stack (as the workflow does)
        "ref_image_size": "match",      # match | max
        "seed_mode": "fixed", "base_seed": 1234,
        "target_length_s": 60, "shot_length_s": 5.0, "max_shot_length_s": 10.0,
        "length_mode": "auto",          # auto = the writer chooses the film and shot lengths; fixed = target_length_s
        "max_film_length_s": 0,         # auto mode: a cap on the whole film (0 = none)
        "end_state": True,              # the plan stores each person's state at the end of every shot (blocking_end)
        "clip_refs": "shot",            # H3 gets the pictures of everyone in the shot, the place and the props (off = none)
        "mid_frames": True,
        "location_views": 2,            # 2 = every place also gets a picture from the opposite side, for reverse shots
                                        # (1 = one picture; also what a project without the key does)
        "voice_refs": "auto",           # auto = keep a voice sample per speaker from their first solo line and give it to H3
                                        # in every later clip where they speak | off (also what a project without the key does)
        "speech_rate_s_per_word": 0.28, # talking shots are sized from their words (0 = no check; older projects: none)
        "ref_look_only": True,
        "character_sheet": "face",      # face = a face close-up; the prompts say the body, height and clothes |
                                        # outfit = full body in the usual outfit (also what a project without the key does)
        "lock_end_state": True,         # clothes change in a shot: paint its last frame in the end state and lock it
        "attire_boost": True,           # a keyframe whose clothes differ from the sheets: clothes first, real CFG, removed garments in the negative          # character sheets take only the film style's look, not objects it names             # paint and lock a shot's mid_keyframe (a set moment inside the shot)
        "reveal_fix": "end_keyframe",   # a face revealed mid-shot: refs = give H3 the sheet; end_keyframe = also paint
                                        # the last frame and render first-to-last (fl2va)
        "clip_mode": "auto",
        # one Qwen keyframe per scene: later shots continue from the previous clip (see render.shot_start)
        "keyframe_mode": "scene",       # scene | shot (shot = a keyframe for every shot, as before)
        "chain_overlap_frames": 22,     # frames (and their sound) of the previous clip given to the next; 1 = a still
        "chain_refs": "entering",       # entering = sheets only of people new to the shot | all = the whole cast
        "reangle_steps": 30, "reangle_cfg": 3.0,   # the camera-angle LoRA for `cut` shots (turbo settings if on)
        "prompt_rev": 3,                # 2 = cast lines (age, height, body, voice) and blocking in every prompt; 3 = also each person's wardrobe
        "pace": "normal",               # slow | normal | fast: how much dialogue and action a shot gets
        "keyframe_size": "auto",        # auto (~1 MP, film aspect) | pass1 | final | custom
        "keyframe_width": 1344, "keyframe_height": 768,
        "qwen_steps": 30, "qwen_cfg": 4.0, "qwen_sampler": "euler", "qwen_scheduler": "simple",
        "qwen_turbo": False,            # add the Qwen turbo LoRA (settings.models.qwen_turbo_lora) to every image stage
        "qwen_ref_resolution": 1024,
        "qwen_negative": "blurry, deformed face, asymmetric eyes, extra fingers, extra limbs, plastic skin, "
                         "low quality, watermark, text, logo, duplicate person",
        "keyframe_candidates": 1,
        # shots where people touch: bodies fuse unless the model has real CFG, enough steps and several tries
        "contact_boost": True, "contact_cfg": 3.0, "contact_steps": 20,
        "contact_candidates": 0,        # 0 = as many as keyframe_candidates (older projects stored 3)
        "contact_negative": "fused bodies, merged torsos, conjoined, extra limbs, missing limbs, extra arms, "
                            "extra legs, extra heads, tangled limbs, limbs without owner",
        "audio": "keep",                # keep | mute | music
        "music_file": "", "music_volume": 0.35,
        "output_resize": "none",        # none | 1080p | 4k
        "codec": "libx264", "crf": 18,
        "transition": "cut", "crossfade_s": 0.5,
        "smooth_joins": True,           # fade the sound across quiet chained joins (ambience only); off = plain joins
        "subtitles": True,              # write <Title>.srt next to the film from the planned lines and narration
        "title_card": False, "title_card_s": 2.5,
    }


QUALITY_PRESETS = {
    "draft": {"pass1_resolution": "480p", "pass1_steps": 12, "pass2_enabled": False, "qwen_steps": 8,
              "qwen_cfg": 1.0, "qwen_turbo": True, "keyframe_size": "pass1", "quality": "draft"},
    "final": {k: default_render()[k] for k in ("pass1_resolution", "pass1_steps", "pass2_enabled", "qwen_steps",
                                                "qwen_cfg", "qwen_turbo", "keyframe_size")} | {"quality": "final"},
    # "channel": the kids' channel look, the same output as the legacy 2-pass renderer (544x960 pass 1, 25 steps, no LoRA;
    # pass 2 at twice the size = 1088x1920, 4 steps, denoise 0.35) plus the new flow's extras: scene keyframes with
    # chained clips, 2 keyframe candidates (the vision reviewer redoes bad ones), full Qwen steps/CFG (no turbo LoRA).
    "channel": {"quality": "channel", "orientation": "9:16", "pass1_resolution": "544p", "pass1_steps": 25,
                "pass2_enabled": True, "pass2_scale": 2.0, "pass2_steps": 4, "pass2_denoise": 0.35,
                "output_resize": "none", "crf": 18,
                "qwen_steps": 30, "qwen_cfg": 4.0, "qwen_turbo": False, "keyframe_size": "auto", "keyframe_candidates": 2,
                "keyframe_mode": "scene", "length_mode": "auto", "max_shot_length_s": 8, "max_film_length_s": 75,
                "pace": "fast", "end_state": True, "clip_refs": "shot", "mid_frames": True, "reveal_fix": "end_keyframe",
                "character_sheet": "outfit"},
}


def _image_models() -> dict:
    return {"unet": QWEN_UNET, "clip": "qwen3vl_8b_int8_convrot.safetensors", "clip_type": "qwen_image",
            "vae": "qwen_image_2.1_vae_bf16.safetensors", "loras": []}


def default_sound() -> dict:
    """The film's sound: H3's own track plus music, narration and sound-effect layers placed on the timeline.
    A layer is anchored to a shot (`shot` + `offset` seconds into it), so it stays in sync when shots change."""
    return {
        "video": {"mode": "full", "volume": 1.0},     # full | dialogue (voices only) | effects (no voices) | off
        "music": [],          # {id, file, shot|None (film start), offset, length_s|None (to the end), volume, fade_in,
                              #  fade_out, loop}
        "narration": [],      # {id, shot, offset, text, voice, lang, speed, file (an uploaded recording), volume}
        "sfx": [],            # {id, shot, offset, file | prompt + duration (generated), match_picture, volume}
        "revoice": [],        # {shot, ref (a voice to match), ref_text, text}: the shot's speech said again in that voice
        "duck": {"enabled": True, "amount_db": 12.0},   # music dips under dialogue and narration
        "narration_ducks_video_db": 6.0,                 # H3's own sound dips under narration
        "loudnorm": True,
    }


def default_models(env: dict | None = None) -> dict:
    env = env or {}
    h3_unet = env.get("H3_UNET") or H3_UNET
    return {
        "character": _image_models() | {"unet": env.get("QWEN_UNET") or QWEN_UNET},
        "location": _image_models() | {"unet": env.get("QWEN_UNET") or QWEN_UNET},
        "keyframe": _image_models() | {"unet": env.get("QWEN_UNET") or QWEN_UNET},
        "video_pass1": {"unet": h3_unet, "clip": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "clip_type": "minimax",
                        "vae": "minimax_h3_video_vae_fp16.safetensors",
                        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors", "loras": []},
        "video_pass2": {"unet": h3_unet, "upscaler": "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors",
                        "loras": [{"name": H3_TURBO, "strength": 1.0, "enabled": True}]},
        "qwen_turbo_lora": {"name": QWEN_TURBO, "strength": 1.0},
        "reangle_lora": {"name": QWEN_QMA, "strength": 1.0},   # Qwen Image 2.1 multi-camera-angle LoRA, trigger <qma>
        "edit": default_edit_models(),
        # sound: voice separation (dialogue-only / effects-only), generated sound effects, narration voices
        "sound": {"separator": "MelBandRoformer_fp16.safetensors",
                  "sfx_model": "mmaudio_large_44k_v2_fp16.safetensors",
                  "sfx_vae": "mmaudio_vae_44k_fp16.safetensors",
                  "sfx_synchformer": "mmaudio_synchformer_fp16.safetensors",
                  "sfx_clip": "apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors",
                  "sfx_steps": 25, "sfx_cfg": 4.5,
                  "tts_voice": "voices_examples/female/female_01.wav", "tts_lang": "English",
                  "revoice_passes": 1},
    }


def default_settings(env: dict | None = None) -> dict:
    env = read_env() if env is None else env
    manager = env.get("LLM_MANAGER_URL") or "http://127.0.0.1:8600"
    profiles = {
        "claude": {"provider": "anthropic", "base_url": env.get("LLM_CLAUDE_BASE_URL", ""),
                   "model": env.get("LLM_CLAUDE_MODEL") or "claude-opus-5-5",
                   "api_key": env.get("LLM_CLAUDE_API_KEY") or env.get("ANTHROPIC_API_KEY", ""),
                   "api_key_file": "", "vision": True, "effort": "high", "max_tokens": 32000,
                   "timeout": 900, "refusal_fallback": True},
        "local": {"provider": "openai", "base_url": env.get("LLM_LOCAL_BASE_URL") or manager.rstrip("/") + "/v1",
                  "model": env.get("LLM_LOCAL_MODEL") or env.get("LOCAL_LLM_MODEL") or "current",
                  "api_key": env.get("LLM_LOCAL_API_KEY", ""),
                  "api_key_file": env.get("LLM_LOCAL_API_KEY_FILE") or env.get("LLM_MANAGER_KEY_FILE")
                  or "/etc/llm-manager/api-key",
                  "vision": _env_bool(env.get("LLM_LOCAL_VISION"), False), "effort": "", "max_tokens": 16000,
                  "timeout": 1800, "refusal_fallback": False},
    }
    cloud_url = env.get("LLM_CLOUD_BASE_URL") or env.get("CLOUD_LLM_BASE_URL")
    if cloud_url:
        profiles["cloud"] = {"provider": "openai", "base_url": cloud_url,
                             "model": env.get("LLM_CLOUD_MODEL") or env.get("CLOUD_LLM_MODEL", ""),
                             "api_key": env.get("LLM_CLOUD_API_KEY") or env.get("CLOUD_LLM_API_KEY", ""),
                             "api_key_file": "", "vision": _env_bool(env.get("LLM_CLOUD_VISION"), False),
                             "effort": "", "max_tokens": 16000, "timeout": 900, "refusal_fallback": False,
                             "headers": env.get("LLM_CLOUD_HEADERS") or env.get("CLOUD_LLM_HEADERS", "")}
    for prof in profiles.values():
        prof.setdefault("headers", "")
        prof.setdefault("fallback", "")
    # Claude counts even without an API key: the claude_code provider uses the `claude` CLI login,
    # and a machine with the CLI on PATH can always reach it. Otherwise a .env cloud key would
    # make every fresh install default its planner to the cloud profile.
    claude_ok = (bool(profiles["claude"]["api_key"])
                 or profiles["claude"].get("provider") == "claude_code"
                 or bool(shutil.which("claude")))
    if claude_ok:
        planner = "claude"
    elif "cloud" in profiles and profiles["cloud"]["api_key"]:
        planner = "cloud"
    else:
        planner = "local"
    planner = env.get("PLANNER_PROFILE") or planner
    reviewer = env.get("REVIEWER_PROFILE") or (planner if profiles.get(planner, {}).get("vision") else "")
    return {
        "connections": {
            "comfy_url": env.get("COMFY_URL") or "http://127.0.0.1:8188",
            "llm_manager_url": manager,
            "gpu_lock_file": env.get("GPU_LOCK_FILE") or str(DATA / "gpu.lock"),
            "clip_timeout_s": int(_num(env.get("CLIP_TIMEOUT"), 7200, int)),
            "comfy_dir": env.get("COMFY_DIR") or "/opt/comfyui/ComfyUI",
        },
        "llm": {"profiles": profiles, "planner": planner, "reviewer": reviewer},
        "models": default_models(env),
        "render": default_render(),
        "model_presets": {},
        "lora_library": {},
        "previews": {"enabled": True, "max_resolution": 640, "preview_frames": 8, "preview_fps": 8,
                     "jpeg_quality": 80},
        "agent": {"run_mode": "pause_after_keyframes", "review_keyframes": True, "max_redo": 2,
                  "hint_words": 120, "min_free_disk_gb": 30, "min_free_ram_gb": 8,
                  "story_check": "off"},     # after_film: the reviewer watches the finished film without the plan
        "dashboard": {"host": env.get("DASHBOARD_HOST") or "127.0.0.1",
                      "port": int(_num(env.get("DASHBOARD_PORT"), 8620, int)),
                      "token": env.get("DASHBOARD_TOKEN", "")},
    }


def _merge(base, over):
    """Deep merge: dicts merge, everything else (lists included) is replaced."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = _merge(base.get(k), v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


def load() -> dict:
    """The effective settings. Profiles saved in the UI replace the seeded ones wholesale."""
    with _lock:
        base = default_settings()
        saved = {}
        if SETTINGS_FILE.is_file():
            try:
                saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                saved = {}
        merged = _merge(base, saved)
        if "llm" in saved and "profiles" in saved["llm"]:
            defaults = merged["llm"]["profiles"]
            merged["llm"]["profiles"] = copy.deepcopy(saved["llm"]["profiles"])
            for name, prof in merged["llm"]["profiles"].items():
                prof.setdefault("headers", defaults.get(name, {}).get("headers", ""))
        return merged


def save(settings: dict) -> None:
    with _lock:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
        os.replace(tmp, SETTINGS_FILE)
        os.chmod(SETTINGS_FILE, 0o600)


def parse_headers(text: str) -> dict[str, str]:
    """'Name: value; Other: value' (or one per line) → {Name: value, ...}."""
    out = {}
    for part in re.split(r"[;\n]", text or ""):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def mask(key: str) -> str:
    if not key:
        return ""
    return (key[:3] + "…" + key[-4:]) if len(key) > 10 else "…" + key[-2:]


def public(settings: dict) -> dict:
    """Settings for the browser: every API key masked, never sent in full."""
    out = copy.deepcopy(settings)
    for p in out["llm"]["profiles"].values():
        key = p.pop("api_key", "")
        p["api_key_masked"] = mask(key)
        p["has_key"] = bool(key) or bool(p.get("api_key_file"))
    return out


def apply_update(current: dict, update: dict) -> dict:
    """Merge a settings update from the browser. A profile's api_key is changed only when the browser sends
    a new one (`api_key`) or asks to clear it (`api_key_clear`); the masked value it was shown is ignored."""
    new = _merge(current, {k: v for k, v in update.items() if k != "llm"})
    if "llm" in update:
        llm = update["llm"]
        new["llm"]["planner"] = llm.get("planner", current["llm"]["planner"])
        new["llm"]["reviewer"] = llm.get("reviewer", current["llm"]["reviewer"])
        if "profiles" in llm:
            # The Settings page sends every profile (profiles_complete): one it leaves out was deleted. Any other
            # caller changes only the profiles and fields it names; the rest are kept.
            complete = bool(llm.get("profiles_complete"))
            profiles = {} if complete else copy.deepcopy(current["llm"]["profiles"])
            for name, p in llm["profiles"].items():
                name = re.sub(r"[^a-zA-Z0-9_-]", "", name)[:40]
                if not name:
                    continue
                old = current["llm"]["profiles"].get(p.get("_old_name") or name, {})
                clean = dict(old) | {k: v for k, v in p.items() if k not in ("api_key_masked", "has_key",
                                                                             "api_key_clear", "_old_name")}
                if p.get("api_key_clear"):
                    clean["api_key"] = ""
                elif not p.get("api_key"):
                    clean["api_key"] = old.get("api_key", "")
                profiles[name] = clean
            new["llm"]["profiles"] = profiles
    for section in ("lora_library", "model_presets"):     # whole-object sections: the browser sends all of it
        if section in update:
            new[section] = copy.deepcopy(update[section])
    for stage in STAGES:
        if stage in update.get("models", {}) and "loras" in update["models"][stage]:
            new["models"][stage]["loras"] = copy.deepcopy(update["models"][stage]["loras"])
    return new


def api_key(profile: dict) -> str:
    if profile.get("api_key"):
        return profile["api_key"]
    path = profile.get("api_key_file")
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


# ----------------------------------------------------------------------------------------------- prompt files
PROMPT_NAMES = ("planner", "shot_prompt_guide", "reviewer", "hint", "content_check", "director", "fix_planner",
                "series", "story_check")


def prompt_text(name: str) -> str:
    if name not in PROMPT_NAMES:
        raise KeyError(name)
    user = PROMPTS_USER / f"{name}.md"
    if user.is_file():
        return user.read_text(encoding="utf-8")
    return (PROMPTS_DEFAULT / f"{name}.md").read_text(encoding="utf-8")


def prompt_is_custom(name: str) -> bool:
    return (PROMPTS_USER / f"{name}.md").is_file()


def save_prompt(name: str, text: str) -> None:
    if name not in PROMPT_NAMES:
        raise KeyError(name)
    PROMPTS_USER.mkdir(parents=True, exist_ok=True)
    (PROMPTS_USER / f"{name}.md").write_text(text, encoding="utf-8")


def reset_prompt(name: str) -> None:
    """Back to the shipped default. The user's copy is kept as a .bak beside it, never deleted."""
    if name not in PROMPT_NAMES:
        raise KeyError(name)
    user = PROMPTS_USER / f"{name}.md"
    if user.is_file():
        user.replace(user.with_suffix(".md.bak"))
