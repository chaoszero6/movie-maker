"""Channel settings: one JSON file (data/channel/settings.json) merged over DEFAULTS, plus secrets.json (mode 600).

Every key is editable in the dashboard's Channel tab. `python -m channel get <dotted.key> [default]` prints one value for
bash scripts and prints the default when anything fails, so a broken settings file never stops a job.
The defaults reproduce the constants the scripts had before the settings existed.

Those defaults belong to hahakidstamil, the main channel. Every other channel (channel/registry.py) starts from NEUTRAL instead: no accounts, no
Tamil, nothing scheduled. It uses the main channel's AI models, endpoints, keys and browser until it saves its own.
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from typing import Any

from . import paths, registry

BACKENDS = ("claude", "openai", "llm-manager")
ROLES = ("writer", "healer", "analyst", "title", "reviewer", "poster")
POSTER_BACKENDS = ("claude", "dsh")             # the browser poster: Claude (extension, X-control fallback) or dsh (local model)
AGENT_BACKENDS = ("claude", "dsh")             # roles that run as an agent with tools (they read frames, write files): Claude Code, or dsh with a local model
CLAUDE_ONLY: dict[str, str] = {}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

DEFAULTS: dict[str, Any] = {
    "engine": {"default": "legacy"},                       # legacy | moviemaker (an entry or a date pin may override)
    "moviemaker": {
        "render": {"quality": "final", "orientation": "9:16", "length_mode": "auto", "max_shot_length_s": 8,
                   "max_film_length_s": 75, "pace": "fast"},
        "notes": ("Tamil dialogue for small children, bright high-key Pixar-style 3D animation, a fun story with a moral a child "
                  "can say in one line, a hook with the magic and a big face in the first 1.5 s, no on-screen text."),
        "run_mode": "autonomous",
        "url": "http://127.0.0.1:8620",               # the dashboard API (the token, if one is set, is secret "moviemaker_token")
        "stall_min": 45,
    },
    "paused": {"film": False, "evening": False, "noon": False, "make": False},       # make: the film job of a channel other than the main one
    "schedule": {
        "film_time": "04:00", "evening_time": "19:30", "noon_time": "12:35",
        "films_per_day": {"mon": 1, "tue": 1, "wed": 1, "thu": 1, "fri": 1, "sat": 2, "sun": 2},
        "ha_lead_min": 5,
    },
    "stories": {"auto_write_when_empty": True, "min_queue_warn": 4},
    "platforms": {"instagram": True, "youtube": True, "pinterest": True},
    "accounts": {
        "instagram": {"handle": "hahakidstamil", "profile_url": "https://www.instagram.com/hahakidstamil/"},
        "youtube": {"channel_id": "UCN0njnnMnQq1dzaCwpz2Axg", "channel_name": "Haha Kids Tamil",
                    "handle": "@HahaKidsEntertainmentTamil", "playlist": "நீதிக் கதைகள் | Tamil Moral Stories for Kids"},
        "pinterest": {"profile": "yonivex", "board": "Tamil Kids Stories | தமிழ் குழந்தைகள் கதைகள்"},
        "browser": {"device_id": "8448602a-89a2-46e0-b137-b07071de9069"},
        "preflight": {"enabled": True, "enforce": False, "max_age_min": 60},
    },
    "branding": {"logo": True, "logo_pos": "top-right", "logo_scale": 0.15, "logo_opacity": 0.85, "logo_from_s": 2.6,
                 "title": "kit", "title_secs": 2.6, "title_size": 1.0, "title_pos": "top"},
    "offline": {"mode": "auto", "model": "qwen4-ou-basalt-500k", "vision_model": "lfm3-vl-q8_0"},   # see channel/offline.py
    "llm": {
        "writer": {"backend": "claude", "model": "claude-opus-5-5", "effort": "high"},
        "healer": {"backend": "claude", "model": "claude-sonnet-5-5", "effort": "medium"},
        "analyst": {"backend": "claude", "model": "claude-opus-5-5", "effort": "high"},
        "title": {"backend": "claude", "model": "claude-sonnet-5-5", "effort": "low"},
        "reviewer": {"backend": "claude", "model": "claude-opus-5-5", "effort": "high", "dsh": {"profile": "headless", "model": "current", "effort": "high"}},
        "poster": {"backend": "claude", "model": "claude-sonnet-5-5", "effort": "medium", "dsh_on_limit": False,
                   "dsh": {"profile": "headless", "timeout_s": 3600, "key_env": "LLM_MANAGER_API_KEY", "model": "current", "effort": "low"}},
    },
    "llm_endpoints": {},       # {"name": {"base_url", "vision", "timeout_s"}}; the key is in secrets.json as "llm_key:<name>"
    "llm_manager": {"base_url": "http://127.0.0.1:8600/v1", "vision": True, "timeout_s": 1800},
    "heal": {"enabled": True, "max_attempts": 3},
    "analytics": {"auto_sync": False, "judge_after_h": 60},      # auto_sync: read the numbers after the morning film (a read-only browser task)
    "ha": {"enabled": False, "url": "http://192.168.0.245:8123",       # channel/ha.py: the PC plug automations follow the schedules
           "host": "root@192.168.0.245", "config_dir": "/root/smart-home/config", "container": "homeassistant"},
    "posting": {"name": "Haha Kids Tamil", "made_for_kids": True, "language": "Tamil", "seo": True,
                "ig_tags": ["#hahakidstamil", "#shorts"],             # always in the Instagram caption, first
                "ig_share_line": "உங்க குட்டிக்கு அப்புறம் காட்ட Save பண்ணுங்க, மத்த அம்மா அப்பாக்களுக்கு Share பண்ணுங்க! 💛"},
    "about": {"film": "a kids' film", "channel": "a Tamil kids' film channel", "text": ""},       # how the AI prompts describe the channel
    "series": "",              # the movie-maker series whose finished episodes are offered first (channels other than the main one)
    # A channel other than the main one can make its own films (channel/making.py): one movie-maker film per run, added to its Films.
    "making": {
        "when": "off",             # off | after_main (when hahakidstamil's 04:00 job has finished) | time (its own timer)
        "time": "03:00",           # with when=time
        "days": list(DAYS),        # the days a film is made
        "ideas": [],               # one idea per item, the first is made next (it is removed once its film is in Films)
        "when_empty": "auto",      # auto: the series' next episode, or a film made up from `about` | skip: make nothing
        "quality": "",             # a movie-maker quality preset; "" = the series' own settings, or "final" for a single film
        "orientation": "9:16",     # single films only (a series has its own)
        "length_s": 40,            # single films only: at most this long
        "min_s": 0,                # single films only: at least this long (0 = no minimum)
        "single_shot": False,      # one continuous shot, no cuts
        "notes": "",               # directing notes for every film (a series adds its own notes first)
        "prepared": [],            # planned movie-maker projects {"project","title","text","hook"}: taken first, only rendered
        "guides": [],              # movie-maker guide ids the story and prompt writers follow
        "review_guide": "",        # a guide id: a model checks each finished film with it, a failed one stays on hold; "" = no check
        "review_llm": "local",     # the movie-maker LLM profile (with vision) that checks
        "hold": True,              # a new film waits on hold in Films until the owner releases it
    },
}

# What a channel other than the main one starts from (merged over DEFAULTS, then the shared settings, then its own file).
NEUTRAL: dict[str, Any] = {
    "engine": {"default": "moviemaker"},
    "moviemaker": {"notes": ""},
    "schedule": {"evening_time": "19:00", "noon_time": "12:00", "films_per_day": {d: 1 for d in DAYS}, "post_days": []},      # post_days empty = posts only when asked
    "stories": {"auto_write_when_empty": False, "min_queue_warn": 1},
    "platforms": {"instagram": True, "youtube": True, "pinterest": False},
    "accounts": {
        "instagram": {"link": "", "handle": "", "profile_url": ""},
        "youtube": {"link": "", "channel_id": "", "channel_name": "", "handle": "", "playlist": ""},
        "pinterest": {"profile": "", "board": ""},
        "preflight": {"enabled": True, "enforce": True, "max_age_min": 60},
    },
    "branding": {"logo": False, "title": "off"},
    "analytics": {"auto_sync": False},
    "ha": {"enabled": False},
    "posting": {"name": "", "made_for_kids": False, "language": "English", "seo": False, "ig_tags": [], "ig_share_line": "", "yt_lines": ""},
    "about": {"film": "a short film", "channel": "a short-film channel", "text": ""},
}
SHARED = ("llm", "llm_endpoints", "llm_manager", "offline")             # whole sections a channel takes from the main channel until it saves its own

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("llm_endpoints",):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _read(path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _base() -> dict:
    """The settings a channel has before its own file is read."""
    if paths.is_main():
        return DEFAULTS
    main = _read(paths.MAIN_DATA / "settings.json")
    base = deep_merge(deep_merge(DEFAULTS, {k: main[k] for k in SHARED if k in main}), NEUTRAL)
    for dotted in (("accounts", "browser"), ("moviemaker", "url")):
        v = main.get(dotted[0], {}).get(dotted[1])
        if v:
            base[dotted[0]][dotted[1]] = copy.deepcopy(v)
    base["posting"]["name"] = registry.current()["name"]
    return base


def load() -> dict:
    return deep_merge(_base(), _read(paths.SETTINGS))


# ---- the two links of a channel ---------------------------------------------------------------------------------------
def parse_instagram(link: str) -> dict:
    """An Instagram profile link or @name → {"link", "handle", "profile_url"}; empty in, empty out."""
    s = link.strip()
    if not s:
        return {"link": "", "handle": "", "profile_url": ""}
    m = re.match(r"^(?:https?://)?(?:www\.)?instagram\.com/([A-Za-z0-9._]{1,30})/?(?:[?#].*)?$", s) or re.match(r"^@?([A-Za-z0-9._]{1,30})$", s)
    if not m or m.group(1).lower() in ("p", "reel", "reels", "stories", "explore", "accounts") or "instagram.com" in m.group(1).lower():
        raise ValueError("the Instagram link must be a profile, like https://www.instagram.com/yourname/")
    h = m.group(1).lower()
    return {"link": s, "handle": h, "profile_url": f"https://www.instagram.com/{h}/"}


def parse_youtube(link: str) -> dict:
    """A YouTube channel link (…/@name or …/channel/UC…) or @name. The channel id of an @name is read by the first account check."""
    s = link.strip()
    out = {"link": s, "handle": "", "channel_id": "", "channel_name": ""}
    if not s:
        return out
    m = re.match(r"^(?:https?://)?(?:www\.|m\.|studio\.)?youtube\.com/channel/(UC[A-Za-z0-9_-]{22})(?:[/?#].*)?$", s) or re.match(r"^(UC[A-Za-z0-9_-]{22})$", s)
    if m:
        return {**out, "channel_id": m.group(1)}
    m = re.match(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/@([^/?#\s]{3,60})(?:[/?#].*)?$", s) or re.match(r"^@([^/?#\s]{3,60})$", s)
    if m:
        return {**out, "handle": "@" + m.group(1)}
    raise ValueError("the YouTube link must be a channel, like https://www.youtube.com/@yourname or https://www.youtube.com/channel/UC…")


def _apply_links(patch: dict, cur: dict) -> dict:
    """Fill handle, id and URLs from the links in a patch. An unchanged link keeps what the account check has found out."""
    acc = patch.get("accounts")
    if not isinstance(acc, dict):
        return patch
    patch = copy.deepcopy(patch)
    for plat, fn in (("instagram", parse_instagram), ("youtube", parse_youtube)):
        a = patch["accounts"].get(plat)
        if isinstance(a, dict) and "link" in a:
            if str(a["link"]).strip() == cur["accounts"][plat].get("link", ""):
                a.pop("link")
            else:
                patch["accounts"][plat] = {**a, **fn(str(a["link"]))}
    return patch


def platform_state(name: str) -> str:
    """on | off (switched off in the settings) | unset (no account link yet, so nothing can be posted there)."""
    s = load()
    if not s["platforms"].get(name, False):
        return "off"
    a = s["accounts"].get(name, {})
    have = {"instagram": a.get("profile_url"), "youtube": a.get("channel_id") or a.get("handle"), "pinterest": a.get("profile") and a.get("board")}.get(name)
    return "on" if have else "unset"


def validate(s: dict) -> list[str]:
    bad: list[str] = []
    for k in ("film_time", "evening_time", "noon_time"):
        if not _TIME.match(str(s["schedule"].get(k, ""))):
            bad.append(f"schedule.{k} must be HH:MM")
    for d in DAYS:
        if s["schedule"]["films_per_day"].get(d) not in (1, 2):
            bad.append(f"schedule.films_per_day.{d} must be 1 or 2")
    for role in ROLES:
        r = s["llm"].get(role, {})
        if role == "reviewer":
            if r.get("backend") not in AGENT_BACKENDS:
                bad.append(f"llm.reviewer.backend must be one of {', '.join(AGENT_BACKENDS)}")
            elif (r.get("dsh") or {}).get("effort", "high") not in ("off", "low", "high", "xhigh") or not re.match(r"^[A-Za-z0-9_.:-]{1,60}$", str((r.get("dsh") or {}).get("model", "current"))):
                bad.append("llm.reviewer.dsh: model must be a simple id, effort one of off/low/high/xhigh")
            continue
        if role == "poster":
            if r.get("backend") not in POSTER_BACKENDS:
                bad.append(f"llm.poster.backend must be one of {', '.join(POSTER_BACKENDS)}")
            elif not re.match(r"^[A-Za-z0-9_-]{1,40}$", str((r.get("dsh") or {}).get("profile", "headless"))) or not re.match(r"^[A-Z][A-Z0-9_]{2,40}$", str((r.get("dsh") or {}).get("key_env", "LLM_MANAGER_API_KEY"))):
                bad.append("llm.poster.dsh: profile and key_env must be simple names")
            elif not re.match(r"^[A-Za-z0-9_.:-]{1,60}$", str((r.get("dsh") or {}).get("model", "current"))) or (r.get("dsh") or {}).get("effort", "low") not in ("off", "low", "medium", "high", "xhigh"):
                bad.append("llm.poster.dsh: model must be a simple id, effort one of off/low/medium/high/xhigh")
            continue
        if r.get("backend") not in BACKENDS:
            bad.append(f"llm.{role}.backend must be one of {', '.join(BACKENDS)}")
        elif r["backend"] == "openai" and r.get("endpoint") not in s["llm_endpoints"]:
            bad.append(f"llm.{role}: pick a cloud endpoint (Settings → Cloud endpoints)")
        if role in CLAUDE_ONLY and r.get("backend") != "claude":
            bad.append(f"llm.{role} must be claude ({CLAUDE_ONLY[role]})")
    o = s.get("offline", {})
    if o.get("mode") not in ("auto", "on", "off"):
        bad.append("offline.mode must be auto, on or off")
    for k in ("model", "vision_model"):
        if not re.match(r"^[A-Za-z0-9_.:-]{1,80}$", str(o.get(k, ""))):
            bad.append(f"offline.{k} must be a simple llm-manager model id")
    if s["engine"]["default"] not in ("legacy", "moviemaker"):
        bad.append("engine.default must be legacy or moviemaker")
    if s["branding"]["title"] not in ("kit", "llm", "off"):
        bad.append("branding.title must be kit, llm or off")
    if any(d not in DAYS for d in s["schedule"].get("post_days", [])):
        bad.append("schedule.post_days must be a list of mon … sun")
    if not isinstance(s["posting"]["made_for_kids"], bool):
        bad.append("posting.made_for_kids must be true or false")
    if len(str(s["posting"].get("yt_lines") or "")) > 1500 or "`" in str(s["posting"].get("yt_lines") or ""):
        bad.append("posting.yt_lines: at most 1500 characters, without the character `")
    if not all(re.match(r"^#[^\s#]{1,60}$", str(x)) for x in s["posting"]["ig_tags"]) or len(s["posting"]["ig_tags"]) > 5:
        bad.append("posting.ig_tags: at most 5 hashtags, each starting with # and without spaces")
    m = s["making"]
    if m.get("when") not in ("off", "after_main", "time"):
        bad.append("making.when must be off, after_main or time")
    if not _TIME.match(str(m.get("time", ""))):
        bad.append("making.time must be HH:MM")
    if not isinstance(m.get("days"), list) or any(d not in DAYS for d in m["days"]):
        bad.append("making.days must be a list of mon … sun")
    if not isinstance(m.get("ideas"), list) or len(m["ideas"]) > 100 or any(not isinstance(x, str) or not x.strip() or len(x) > 2000 for x in m["ideas"]):
        bad.append("making.ideas: at most 100 ideas, each 1-2000 characters")
    if m.get("when_empty") not in ("auto", "skip"):
        bad.append("making.when_empty must be auto or skip")
    if not re.match(r"^[a-z0-9_-]{0,30}$", str(m.get("quality", ""))):
        bad.append("making.quality must be a quality preset name")
    if m.get("orientation") not in ("9:16", "16:9", "1:1"):
        bad.append("making.orientation must be 9:16, 16:9 or 1:1")
    if not isinstance(m.get("length_s"), (int, float)) or isinstance(m.get("length_s"), bool) or not 10 <= m["length_s"] <= 300:
        bad.append("making.length_s must be 10-300 seconds")
    if not isinstance(m.get("min_s"), (int, float)) or isinstance(m.get("min_s"), bool) or not 0 <= m["min_s"] <= m.get("length_s", 0):
        bad.append("making.min_s must be 0 or more and not longer than making.length_s")
    gid = re.compile(r"^[a-z0-9-]{0,80}$")
    if not isinstance(m.get("prepared"), list) or len(m["prepared"]) > 100 or any(
            not isinstance(x, dict) or not x.get("project") or not gid.match(str(x["project"])) for x in m["prepared"]):
        bad.append("making.prepared must be a list of planned projects")
    if not isinstance(m.get("guides"), list) or any(not isinstance(x, str) or not gid.match(x) for x in m["guides"]):
        bad.append("making.guides must be a list of guide ids")
    if not gid.match(str(m.get("review_guide", ""))) or not str(m.get("review_llm", "")).strip():
        bad.append("making.review_guide must be a guide id or empty, making.review_llm an LLM profile name")
    if not isinstance(m.get("single_shot"), bool):
        bad.append("making.single_shot must be true or false")
    if not isinstance(m.get("hold"), bool) or len(str(m.get("notes", ""))) > 4000:
        bad.append("making.hold must be true or false, making.notes at most 4000 characters")
    if s["series"] and not re.match(r"^[a-z0-9][a-z0-9-]{0,80}$", str(s["series"])):
        bad.append("series must be a movie-maker project id")
    for name, e in s["llm_endpoints"].items():
        if not re.match(r"^[A-Za-z0-9_-]{1,32}$", name) or not str(e.get("base_url", "")).startswith(("http://", "https://")):
            bad.append(f"llm_endpoints.{name}: needs a simple name and an http(s) base_url")
    return bad


def save(patch: dict) -> dict:
    """Merge `patch` over the saved settings. Raises ValueError listing every problem; writes atomically."""
    if not paths.is_main():
        patch = _apply_links(patch, load())
    unknown = [k for k in patch if k not in DEFAULTS]
    if unknown:
        raise ValueError(f"unknown settings: {', '.join(unknown)}")
    merged = deep_merge(load(), patch)
    if "llm_endpoints" in patch:                      # replaced as a whole, so endpoints can be removed
        merged["llm_endpoints"] = copy.deepcopy(patch["llm_endpoints"])
    problems = validate(merged)
    if problems:
        raise ValueError("; ".join(problems))
    stored = deep_merge(_read(paths.SETTINGS), patch)
    if "llm_endpoints" in patch:
        stored["llm_endpoints"] = copy.deepcopy(patch["llm_endpoints"])
    _atomic(paths.SETTINGS, stored, backup=True)
    return merged


def _atomic(path, data, backup=False, mode=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        bak = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d')}")
        if not bak.exists():
            bak.write_bytes(path.read_bytes())
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def get(dotted: str, default: Any = None) -> Any:
    cur: Any = load()
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


# ---- secrets: never returned unmasked, never logged ------------------------------------------------------------------
def secret(name: str) -> str:
    own = str(_read(paths.SECRETS).get(name, ""))
    return own if own or paths.is_main() else str(_read(paths.MAIN_DATA / "secrets.json").get(name, ""))       # shared, like the AI models


def set_secret(name: str, value: str) -> None:
    if not re.match(r"^[A-Za-z0-9_:.-]{1,64}$", name):
        raise ValueError("bad secret name")
    d = _read(paths.SECRETS)
    if value:
        d[name] = value
    else:
        d.pop(name, None)
    _atomic(paths.SECRETS, d, mode=0o600)


def secrets_masked() -> dict:
    d = _read(paths.SECRETS)
    if not paths.is_main():
        d = {**_read(paths.MAIN_DATA / "secrets.json"), **d}
    return {k: ("set" if v else "") for k, v in d.items()}
