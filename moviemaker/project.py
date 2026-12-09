"""A project folder: project.json (settings snapshot + state), story.txt, plan.json, refs/, keyframes/, clips/."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import config
from .schema import Plan, SeriesBible

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _lock_for(pid: str) -> threading.RLock:
    with _locks_guard:
        return _locks.setdefault(pid, threading.RLock())


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]
    return s or "film"


_BAD_FILE_CHARS = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f]')


def film_filename(title: str) -> str:
    """The film's file name from its title: characters a filesystem refuses are removed, spaces and any
    Unicode script (Tamil included) kept, trimmed, at most 120 characters."""
    name = _BAD_FILE_CHARS.sub("", unicodedata.normalize("NFC", title or ""))
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    return (name[:120].rstrip() or "Untitled film")


def unique_path(folder: Path, stem: str, ext: str, keep: Path | None = None) -> Path:
    """folder/stem.ext, or 'stem (2).ext', 'stem (3).ext', ... when taken. `keep` is a path that may be reused."""
    p = folder / f"{stem}{ext}"
    n = 2
    while p.exists() and p != keep:
        p = folder / f"{stem} ({n}){ext}"
        n += 1
    return p


def sig(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


class Project:
    def __init__(self, pid: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", pid):
            raise ValueError(f"bad project id {pid!r}")
        self.id = pid
        self.dir = config.PROJECTS / pid
        self.lock = _lock_for(pid)

    # ---------------------------------------------------------------------------------------- files
    @property
    def json_path(self) -> Path:
        return self.dir / "project.json"

    def exists(self) -> bool:
        return self.json_path.is_file()

    def load(self) -> dict:
        with self.lock:
            return json.loads(self.json_path.read_text(encoding="utf-8"))

    def save(self, data: dict) -> None:
        with self.lock:
            data["updated"] = time.time()
            tmp = self.json_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.json_path)

    def update(self, fn) -> dict:
        """Read-modify-write under the project lock. fn(data) changes data in place."""
        with self.lock:
            data = self.load()
            fn(data)
            self.save(data)
            return data

    def story(self) -> str:
        p = self.dir / "story.txt"
        return p.read_text(encoding="utf-8") if p.is_file() else ""

    def write_story(self, text: str) -> None:
        (self.dir / "story.txt").write_text(text, encoding="utf-8")

    def plan(self) -> Plan | None:
        p = self.dir / "plan.json"
        if not p.is_file():
            return None
        return Plan.model_validate_json(p.read_text(encoding="utf-8"))

    def write_plan(self, plan: Plan) -> None:
        tmp = self.dir / "plan.tmp"
        tmp.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self.dir / "plan.json")

    @property
    def is_series(self) -> bool:
        return self.load().get("kind") == "series"

    def bible(self) -> SeriesBible | None:
        """A series' bible (bible.json): the style, cast and places every episode shares."""
        p = self.dir / "bible.json"
        if not p.is_file():
            return None
        return SeriesBible.model_validate_json(p.read_text(encoding="utf-8"))

    def write_bible(self, bible: SeriesBible) -> None:
        tmp = self.dir / "bible.tmp"
        tmp.write_text(bible.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self.dir / "bible.json")

    def path(self, rel: str) -> Path:
        """A path inside the project folder (refuses anything that escapes it)."""
        p = (self.dir / rel).resolve()
        if self.dir.resolve() not in p.parents and p != self.dir.resolve():
            raise ValueError("path outside the project")
        return p

    def rel(self, p: Path) -> str:
        return str(Path(p).resolve().relative_to(self.dir.resolve()))

    def log(self, msg: str, level: str = "info", **extra) -> dict:
        ev = {"t": time.time(), "level": level, "msg": msg, **extra}
        with open(self.dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev

    def chat_load(self) -> list[dict]:
        """The director chat history (chat.json)."""
        p = self.dir / "chat.json"
        if not p.is_file():
            return []
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return []

    def chat_save(self, items: list[dict]) -> None:
        with self.lock:
            tmp = self.dir / "chat.json.part"
            tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.dir / "chat.json")

    def events(self, limit: int = 300) -> list[dict]:
        p = self.dir / "events.jsonl"
        if not p.is_file():
            return []
        lines = p.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(l) for l in lines if l.strip()]


def new_project(*, title: str, input_kind: str, text: str, notes: str, run_mode: str, render: dict,
                models: dict, llm: dict, settings: dict, kind: str = "movie", series: dict | None = None,
                pid: str | None = None) -> Project:
    """A film (kind "movie", or an episode when `series` is {"id", "number"}) or a series (kind "series")."""
    config.PROJECTS.mkdir(parents=True, exist_ok=True)
    if pid is None:
        base = slugify(title or text[:40])
        pid, n = base, 2
        while (config.PROJECTS / pid).exists():
            pid, n = f"{base}-{n}", n + 1
    elif (config.PROJECTS / pid).exists():
        raise FileExistsError(pid)
    p = Project(pid)
    for sub in ("refs", "keyframes", "clips", "work", "uploads"):
        (p.dir / sub).mkdir(parents=True, exist_ok=True)
    data = {
        "id": pid,
        "kind": "series" if kind == "series" else "movie",
        "created": time.time(),
        "title": title.strip(),
        "film_file": "",
        "input": {"kind": input_kind, "text": text},
        "notes": notes,
        "run_mode": run_mode if run_mode in config.RUN_MODES else settings["agent"]["run_mode"],
        "llm": {"planner": llm.get("planner") or settings["llm"]["planner"],
                "reviewer": llm.get("reviewer", settings["llm"]["reviewer"])},
        # snapshot: later edits to the global settings don't change a film halfway through
        "render": render,
        "models": models,
        "previews": copy.deepcopy(settings["previews"]),
        "agent": copy.deepcopy(settings["agent"]),
        "rating": None,
        "rating_reasons": [],
        "refused": None,
        "approvals": {"plan": False, "keyframes": False},
        "state": {"stage": "intake", "status": "idle", "message": "", "error": "", "progress": None},
        "refs": {},        # "character:<id>" / "location:<id>" -> {file, sig, hard, pinned, user}
        "shots": {},       # shot id -> {keyframe:{...}, clip:{...}, seed_offset, review, candidates}
        "content_ok": [],  # hashes of prompts that passed the all-ages content check
        "guides": {"film": [], "pool": [], "pool_all": False},
        "sound": config.default_sound(),
    }
    if kind == "series":
        data["input"]["kind"] = "premise"
        data["episodes"] = []        # {id, number, title, logline, summary}: the "previously" context
    elif series:
        data["series"] = {"id": series["id"], "number": int(series["number"])}
    if input_kind == "story" and kind != "series":
        p.write_story(text)
    p.dir.mkdir(parents=True, exist_ok=True)
    p.save(data)
    p.log("series created" if kind == "series" else
          f"episode {data['series']['number']} created ({input_kind})" if series else f"project created ({input_kind})")
    return p


def list_projects() -> list[dict]:
    out = []
    if not config.PROJECTS.is_dir():
        return out
    for d in sorted(config.PROJECTS.iterdir()):
        f = d / "project.json"
        if f.is_file():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            out.append(data)
    out.sort(key=lambda d: d.get("updated", d.get("created", 0)), reverse=True)
    return out
