"""Where the channels' code and data live.

CODE is this package (tracked). DATA is the data folder of the CURRENT channel (gitignored: stories, queue, logs, settings, secrets):
data/channel/ for hahakidstamil (the main channel), data/channels/<id>/ for every other one (channel/registry.py).

The current channel is, in this order: the one chosen with `use()` / `set_current()` (the dashboard does this for each request), the
CHANNEL_DATA environment variable (bash scripts, child processes, tests), else the main channel. DATA, STORIES, SETTINGS … are looked up
each time they are used, so one server process can work on several channels: write `paths.STORIES` at the moment of use and never keep
it in a module constant. Pass `env()` to every child process, or it would work on the main channel.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

CODE = Path(__file__).resolve().parent
REPO = CODE.parent
MAIN_DATA = REPO / "data" / "channel"                                          # hahakidstamil
CHANNELS = Path(os.environ.get("CHANNELS_DIR") or REPO / "data" / "channels")  # the other channels, and the files all channels share
MARKER = "channel.json"                                                        # a data folder with this file is NOT the main channel

HANDOFF = REPO / "docs" / "channel" / "HANDOFF.md"
WORKSPACE = Path("/opt/claude-desktop/workspace")   # the browser container's shared folder (shared by all channels)

# name -> path inside the current channel's data folder
_IN_DATA = {
    "DATA": "",
    "STORIES": "stories",
    "QUEUE": "queue",
    "DAILY": "daily",                       # status.log, <date>/ job folders, lock files
    "INSTAGRAM": "instagram",               # posted.log, queue, STOP
    "YOUTUBE": "youtube",                   # uploads_ok.txt, chrome_queue.log, work/
    "NOTIFY": "notify",                     # notify.log, out/
    "PINTEREST_LOG": "pinterest-posted.log",
    "USED_IDEAS": "used_ideas.md",
    "SETTINGS": "settings.json",
    "SECRETS": "secrets.json",              # mode 600; never returned unmasked
    "SCHEDULE": "schedule.json",            # pins, order, hold, per-entry engine
    "ANALYTICS": "analytics",
    "PREFLIGHT": "preflight",
    "WRITER": "writer",
    "IDEAS": "ideas.json",
    "EXPERIMENTS": "experiments.json",
    "REPOSTS_LOG": "reposts.log",
    "PREVIEW": "preview",
    "CLEANUP": "cleanup",
}

_current: ContextVar[Path | None] = ContextVar("channel_data", default=None)


def data() -> Path:
    cur = _current.get()
    if cur is not None:
        return cur
    return Path(os.environ["CHANNEL_DATA"]) if os.environ.get("CHANNEL_DATA") else MAIN_DATA


def __getattr__(name: str) -> Path:                          # module attribute lookup: paths.STORIES → the current channel's folder
    if name in _IN_DATA:
        rel = _IN_DATA[name]
        return data() / rel if rel else data()
    raise AttributeError(f"module 'channel.paths' has no attribute {name!r}")


def is_main(folder: Path | None = None) -> bool:
    """Is this the main channel (hahakidstamil)? Every other channel's folder carries the marker file or sits in CHANNELS, so a damaged
    settings file can never make another channel look like the main one."""
    d = folder or data()
    return not ((d / MARKER).exists() or d.parent == CHANNELS)


def set_current(folder: Path | None) -> None:
    _current.set(folder)


@contextmanager
def use(folder: Path | None):
    """Work on another channel's data folder inside the `with` block (this thread / request only)."""
    tok = _current.set(folder)
    try:
        yield
    finally:
        _current.reset(tok)


def env(**extra: str) -> dict[str, str]:
    """The environment for a child process that must work on the current channel."""
    return {**os.environ, "CHANNEL_DATA": str(data()), "CHANNELS_DIR": str(CHANNELS), **extra}
