"""The list of channels. hahakidstamil is the main channel (data/channel/); every other channel is a folder data/channels/<id>/ with a
channel.json {"id", "name", "created", "archived"}. Its settings, films, queue, logs and accounts are all inside that folder.

Archiving hides a channel and stops its timer; nothing is ever deleted here.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import paths

MAIN = "hahakidstamil"
TABS = {"overview", "stories", "films", "schedule", "posting", "analytics", "cleanup", "settings"}      # taken by the dashboard addresses #/channel/<tab>
ID = re.compile(r"^[a-z][a-z0-9-]{1,30}$")


def _read(folder: Path) -> dict | None:
    try:
        d = json.loads((folder / paths.MARKER).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(folder: Path, d: dict) -> None:
    tmp = folder / (paths.MARKER + ".tmp")
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, folder / paths.MARKER)


def _row(folder: Path) -> dict:
    d = _read(folder) or {}
    return {"id": folder.name, "name": str(d.get("name") or folder.name), "archived": bool(d.get("archived")), "main": False, "created": str(d.get("created", ""))}


def main_row() -> dict:
    return {"id": MAIN, "name": MAIN, "archived": False, "main": True, "created": ""}


def channels(archived: bool = False) -> list[dict]:
    """Every channel, the main one first."""
    rows = [main_row()]
    if paths.CHANNELS.is_dir():
        rows += [_row(p) for p in sorted(paths.CHANNELS.iterdir()) if p.is_dir() and ID.match(p.name) and (p / paths.MARKER).is_file()]
    return [r for r in rows if archived or not r["archived"]]


def multi() -> bool:
    """Is there more than one channel? Then the browser is shared by several accounts and an unconfirmed account must stop a post."""
    return len(channels()) > 1


def folder(cid: str) -> Path:
    """The data folder of a channel. KeyError when there is no such channel."""
    if cid == MAIN:
        return paths.MAIN_DATA
    p = paths.CHANNELS / cid
    if not ID.match(cid) or not (p / paths.MARKER).is_file():
        raise KeyError(cid)
    return p


def current() -> dict:
    """The channel that paths.DATA points at now."""
    d = paths.data()
    return main_row() if paths.is_main(d) else _row(d)


def make_id(name: str) -> str:
    cid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30].strip("-")
    return cid if ID.match(cid) else ""


def create(name: str, cid: str = "") -> dict:
    name = " ".join(str(name).split())[:60]
    if not name:
        raise ValueError("give the channel a name")
    cid = cid or make_id(name)
    if not ID.match(cid):
        raise ValueError("the channel id needs 2-31 lowercase letters, digits or dashes, starting with a letter")
    if cid in TABS:
        raise ValueError(f"a channel cannot be called {cid}: it is the name of a tab")
    if cid == MAIN or (paths.CHANNELS / cid).exists():
        raise ValueError(f"there is already a channel {cid}")
    f = paths.CHANNELS / cid
    f.mkdir(parents=True)
    _write(f, {"id": cid, "name": name, "created": time.strftime("%F %T"), "archived": False})
    for sub in ("stories", "queue", "daily", "instagram", "youtube", "notify", "preflight", "analytics"):
        (f / sub).mkdir()
    return _row(f)


def update(cid: str, name: str | None = None, archived: bool | None = None) -> dict:
    if cid == MAIN:
        raise ValueError("the main channel cannot be renamed or archived here")
    f = folder(cid)
    d = _read(f) or {"id": cid}
    if name is not None:
        name = " ".join(str(name).split())[:60]
        if not name:
            raise ValueError("give the channel a name")
        d["name"] = name
    if archived is not None:
        d["archived"] = bool(archived)
    _write(f, d)
    return _row(f)
