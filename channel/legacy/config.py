#!/usr/bin/env python3
"""Settings for every script, read from the .env file in this directory.

    import config
    config.get("COMFY_URL")

A variable already set in the real environment wins over .env, so
`COMFY_URL=http://other:8188 python3 make_film.py ...` overrides it for one run.
A variable missing from both falls back to DEFAULTS below; one set to nothing
(`COMFY_SERVICE=`) stays empty, which switches that feature off.

render_batch.sh reads the same settings through:
    python3 config.py --export COMFY_URL COMFY_SERVICE ...
which prints `export NAME='value'` lines for eval.
"""
import os
import re
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The channel moved into movie-maker (2026-12): code is channel/legacy, data is data/channel (CHANNEL_DATA overrides).
DATA = Path(os.environ.get("CHANNEL_DATA") or HERE.parents[1] / "data" / "channel")
# Settings come from data/channel/.env (root-only, gitignored); a .env next to this file is the fallback.
ENV_FILE = DATA / ".env" if (DATA / ".env").is_file() else HERE / ".env"

DEFAULTS = {
    "STORIES_DIR": str(DATA / "stories"),
    # ComfyUI
    "COMFY_URL": "http://127.0.0.1:8188",
    "COMFY_SERVICE": "comfyui.service",
    "COMFY_DIR": "",
    "COMFY_START_TIMEOUT": "180",
    "VIDEO_RESOLUTION_MP": "0.6",
    "VIDEO_STEPS": "8",
    "VIDEO_LOCK": "dual",
    "VIDEO_REF_SIZE": "match",
    "VIDEO_TURBO_LORA": "minimax/minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
    "VIDEO_TURBO_STRENGTH": "1.0",
    "VIDEO_UNLOCK_LORA": "",
    "VIDEO_UNLOCK_STRENGTH": "0.45",
    "CLIP_TIMEOUT": "7200",
    # GPU handover around a render batch
    "GPU_STOP_UNITS": "tts-idle-monitor.service strata-orca-iq3-xxs.service",
    "GPU_START_UNITS": "strata-orca-iq3-xxs.service tts-idle-monitor.service",
    "GPU_MIN_FREE_MB": "20000",
    # Local LLM: story -> movie.json
    "LOCAL_LLM_BASE_URL": "http://127.0.0.1:8322/v1",
    "LOCAL_LLM_MODEL": "strata-orca-flash-next-uncensored",
    "LOCAL_LLM_API_KEY": "unused",
    "LOCAL_LLM_EFFORT": "high",
    "LOCAL_LLM_MAX_TOKENS": "32768",
    "LOCAL_LLM_THINKING_BUDGET": "0",
    "LOCAL_LLM_TIMEOUT": "3600",
    "LOCAL_LLM_SERVICE": "strata-orca-iq3-xxs.service",
    "LOCAL_LLM_START_TIMEOUT": "300",
    "PLAN_ATTEMPTS": "3",
    "DEFAULT_ASPECT_RATIO": "16:9",
    # Prompt-writing instruction appended to write_plan.py's clip rules ("" = none).
    "PROMPT_INSTRUCTION": "",
    # fl2va start images (keyframes): Qwen Image 2.1 ref2i with the present
    # characters' face plates (workflow: comfyui/qwen21_ref2i_generic.json).
    # Default = the quality path of comfyui/qwen21_ref2i.py (the repo's
    # local copy of the reference script): the base model at 30 steps /
    # CFG 4 (no LoRA). The chatrlabs omni turbo LoRA with
    # 8 steps / CFG 1 is the ~4.5x faster, softer-detail alternative.
    "START_REF2I_UNET": "qwen-image-2.1-UC-int8_convrot.safetensors",
    "START_REF2I_LORA": "",
    "START_REF2I_STRENGTH": "1.0",
    "START_REF2I_STEPS": "30",
    "START_REF2I_CFG": "4.0",
    # Cloud LLM: operator agent
    "CLOUD_LLM_BASE_URL": "",
    "CLOUD_LLM_MODEL": "",
    "CLOUD_LLM_API_KEY": "",
    "CLOUD_LLM_EFFORT": "",
    "CLOUD_LLM_HEADERS": "",
    "CLOUD_LLM_TIMEOUT": "300",
}


def load_env(path: Path = ENV_FILE) -> None:
    """KEY=VALUE lines; '#' comments; optional quotes; an optional leading 'export '."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        else:
            value = re.sub(r"(^|\s+)#.*$", "", value).strip()  # trailing comment
        os.environ.setdefault(key, value)


load_env()


def get(name: str) -> str:
    if name == "VIDEO_UNLOCK_LORA":
        return ""  # never the unlocked LoRA (owner's rule, 2026-11-20): not a setting, whatever the environment says
    return os.environ.get(name, DEFAULTS.get(name, ""))  # set-but-empty stays empty (= disabled)


def stories_dir() -> Path:
    """Where story folders live (STORIES_DIR; relative paths are relative to this directory)."""
    p = Path(get("STORIES_DIR")).expanduser()
    return p if p.is_absolute() else HERE / p


def get_int(name: str) -> int:
    try:
        return int(get(name))
    except ValueError:
        raise SystemExit(f"[config] {name} must be a whole number, got {get(name)!r}")


def get_float(name: str) -> float:
    try:
        return float(get(name))
    except ValueError:
        raise SystemExit(f"[config] {name} must be a number, got {get(name)!r}")


# The three plan anchor modes (.env FIRST_FRAME_LOCK), one per way a plan locks
# where each clip starts — and, in fl2va mode, also where it ends.
FRAME_LOCK_MODES = ("first", "prompt", "fl2va")


def first_frame_lock() -> str:
    """Plan mode (.env FIRST_FRAME_LOCK; default "first"): how a plan anchors the
    start of each clip. Returns one of FRAME_LOCK_MODES.

    "first"  FIRST-FRAME ANCHOR plans: clip N>=2 carries the previous clip's last
             frame (frames/clip_{N-1:03d}_last.png) as a "first_frame" anchor
             reference image, which the render pipeline pins as frame 0.
    "prompt" NO-FIRST-FRAME ANCHOR plans: no anchor image — the clip's prompt
             states the scene state at the end of the previous clip in its own
             text and proceeds from there.
    "fl2va"  FL2VA ANCHOR plans: the pipeline first generates every clip's own
             start image (frames/clip_NNN_start.png, from the clip's
             start_image_prompt) and pins that one image as BOTH the clip's
             first frame and its last frame (first-last-frame-to-video).

    Unset = "first". The old booleans keep their meaning: true/yes/on/1 =
    "first", and an explicit empty value or false/0/no/off = "prompt".
    Anything else must be one of FRAME_LOCK_MODES.
    """
    raw = os.environ.get("FIRST_FRAME_LOCK")  # raw read: unset means "use the default"
    if raw is None:
        return "first"
    v = raw.strip().lower()
    if not v or v in ("false", "0", "no", "off"):
        return "prompt"
    if v in ("true", "yes", "1", "on"):
        return "first"
    if v in FRAME_LOCK_MODES:
        return v
    raise SystemExit(f"[config] FIRST_FRAME_LOCK must be one of "
                     f"{', '.join(FRAME_LOCK_MODES)} (or true/false), got {raw!r}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--export":
        for name in sys.argv[2:]:
            print(f"export {name}={shlex.quote(get(name))}")
    else:
        print(__doc__.strip())
        sys.exit(2)
