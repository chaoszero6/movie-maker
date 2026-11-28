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
ENV_FILE = HERE / ".env"

DEFAULTS = {
    "STORIES_DIR": "stories",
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


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--export":
        for name in sys.argv[2:]:
            print(f"export {name}={shlex.quote(get(name))}")
    else:
        print(__doc__.strip())
        sys.exit(2)
