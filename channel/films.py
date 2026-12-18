"""Films of a channel other than the main one: finished movie-maker projects, approved by the owner, added to the channel's queue.

A film is queue/NN-<slug>/mm.json {"project": id, "title"} + `ready`, with stories/<slug>/clips/film.mp4 (a copy) and stories/<slug>/youtube.md
(the kit the posting scripts read). A post takes one film for one day: daily/<day>/slug plus a "DAY DONE <slug>" line, which is how
post_evening.sh finds it. One post per channel per day.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from . import paths, registry, schedule, settings, status

DAY = re.compile(r"^\d{4}-\d\d-\d\d$")
FIELDS = ("title", "description", "tags", "caption")


def _need_other() -> None:
    if paths.is_main():
        raise ValueError("the main channel takes its films from its story queue")


# ---- movie-maker projects ---------------------------------------------------------------------------------------------
def _project(pid: str) -> dict:
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,80}$", pid):
        raise ValueError("no such project")
    try:
        return json.loads((paths.REPO / "projects" / pid / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"no such movie-maker project: {pid}") from None


def _film_file(pid: str, p: dict) -> Path | None:
    name = (p.get("film") or {}).get("file")
    if not name or (p.get("state") or {}).get("status") != "done":
        return None
    f = paths.REPO / "projects" / pid / Path(name).name
    return f if f.is_file() else None


def available() -> list[dict]:
    """Finished movie-maker films, the channel's own series first, newest first. `added` = already in this channel."""
    _need_other()
    sid, have = settings.get("series"), {mm.get("project") for mm in _entries().values()}
    out = []
    root = paths.REPO / "projects"
    for d in root.iterdir() if root.is_dir() else []:
        try:
            p = _project(d.name)
        except ValueError:
            continue
        f = _film_file(d.name, p)
        if f:
            ser = (p.get("series") or {}).get("id")
            secs = sum(x.get("duration", 0) for x in p["film"].get("timeline", []))
            out.append({"project": d.name, "title": p.get("title") or d.name, "own_series": bool(sid) and ser == sid, "seconds": round(secs, 1),
                        "made": (p["film"].get("t") or 0), "added": d.name in have})
    return sorted(out, key=lambda x: (not x["own_series"], -x["made"]))


# ---- the kit ----------------------------------------------------------------------------------------------------------
def clean_kit(kit: dict) -> dict:
    k = {f: str(kit.get(f) or "").replace("\r\n", "\n").strip() for f in FIELDS}
    k["title"] = " ".join(k["title"].split())
    k["tags"] = ", ".join(t.strip() for t in re.split(r"[,\n]", k["tags"]) if t.strip())
    bad = []
    if not k["title"] or len(k["title"]) > 100:
        bad.append("the title needs 1-100 characters")
    if len(k["description"]) > 5000:
        bad.append("the description can have at most 5000 characters")
    if len(k["caption"]) > 2200:
        bad.append("the Instagram caption can have at most 2200 characters")
    if any("`" in v for v in k.values()):
        bad.append("the texts cannot contain the character `")
    if bad:
        raise ValueError("; ".join(bad))
    k["caption"] = k["caption"] or k["title"]
    k["description"] = k["description"] or k["title"]
    return k


def kit_text(kit: dict) -> str:
    return (f"# Post kit\n\n1. `{kit['title']}`\n\n## Description\n\n```\n{kit['description']}\n```\n\n"
            f"## Tags (the Tags field)\n\n```\n{kit['tags']}\n```\n\n## Instagram Reel\n\n```\n{kit['caption']}\n```\n")


def read_kit(slug: str) -> dict:
    try:
        t = (paths.STORIES / slug / "youtube.md").read_text(encoding="utf-8")
    except OSError:
        return {f: "" for f in FIELDS}
    block = lambda head: (m.group(1) if (m := re.search(re.escape(head) + r".*?```\n(.*?)\n```", t, re.S)) else "")
    m = re.search(r"^1\. `(.*?)`", t, re.M)
    return {"title": m.group(1) if m else "", "description": block("## Description"), "tags": block("## Tags"), "caption": block("## Instagram Reel")}


def save_kit(slug: str, kit: dict) -> dict:
    _need_other()
    if not (paths.STORIES / slug).is_dir() or Path(slug).name != slug:
        raise ValueError("no such film in this channel")
    k = clean_kit(kit)
    (paths.STORIES / slug / "youtube.md").write_text(kit_text(k), encoding="utf-8")
    return k


# ---- the channel's films ----------------------------------------------------------------------------------------------
def _entries() -> dict[str, dict]:
    out = {}
    for d in sorted(paths.QUEUE.iterdir()) if paths.QUEUE.is_dir() else []:
        if (d / "mm.json").is_file():
            out[d.name] = status._read_json(d / "mm.json")
    return out


def _free_slug(title: str) -> str:
    """Film names are file names in the browser's shared workspace, so they must be unique across all channels."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    base = base if re.match(r"^[a-z][a-z0-9-]{2,}$", base) else registry.current()["id"]
    taken = lambda s: (any((registry.folder(c["id"]) / "stories" / s).exists() for c in registry.channels(archived=True))
                       or (paths.WORKSPACE / "yt" / f"{s}.mp4").exists())
    slug, n = base, 2
    while taken(slug):
        slug, n = f"{base}-{n}", n + 1
    return slug


def add(pid: str, kit: dict) -> dict:
    """Copy a finished film into the channel and write its kit. It waits in the queue until it is posted."""
    _need_other()
    src = _film_file(pid, _project(pid))
    if not src:
        raise ValueError("that project has no finished film yet")
    if any(mm.get("project") == pid for mm in _entries().values()):
        raise ValueError("that film is already in this channel")
    k = clean_kit(kit)
    nums = [int(d.name[:2]) for d in paths.QUEUE.iterdir() if re.match(r"^\d\d-", d.name)] if paths.QUEUE.is_dir() else []
    nn = max(nums, default=0) + 1
    if nn > 99:
        raise ValueError("the queue has used all numbers 01-99")
    slug = _free_slug(k["title"])
    story, entry = paths.STORIES / slug, paths.QUEUE / f"{nn:02d}-{slug}"
    (story / "clips").mkdir(parents=True)
    shutil.copy2(src, story / "clips" / "film.mp4")
    (story / "youtube.md").write_text(kit_text(k), encoding="utf-8")
    entry.mkdir(parents=True)
    (entry / "mm.json").write_text(json.dumps({"project": pid, "title": k["title"], "film": src.name}, ensure_ascii=False, indent=1), encoding="utf-8")
    (entry / "ready").write_text(time.strftime("%F %T") + " added in the Channel tab\n", encoding="utf-8")
    return {"entry": entry.name, "slug": slug}


def films() -> list[dict]:
    """Every film of the channel: the waiting ones in posting order, then the posted ones."""
    _need_other()
    posted, mm = status.posted(), _entries()
    given = {}
    for d in status.days(400):
        for film, post in (("film", "evening"), ("film2", "noon")):
            if d[film] and d[film]["slug"]:
                given[d[film]["slug"]] = (d["date"], (d[post] or {}).get("state", "pending"))
    rows = []
    for e in status.queue():
        day, post_state = given.get(e["slug"], ("", ""))
        rows.append({**{k: e[k] for k in ("entry", "slug", "state", "film")}, "title": read_kit(e["slug"])["title"] or e["slug"], "project": mm.get(e["entry"], {}).get("project", ""),
                     "day": day, "post_state": post_state, "posted": posted.get(e["slug"], {}), "kit": read_kit(e["slug"]),
                     "review": status._read_json(paths.QUEUE / e["entry"] / "review.json") or None})
    return rows


# ---- giving a day its film --------------------------------------------------------------------------------------------
def _slot_dir(day: str, slot: str) -> Path:
    """Where a day's film is noted: the day itself for the main post, film2/ for the second post (post_evening.sh POST_SLOT=noon)."""
    return paths.DAILY / day / "film2" if slot == "noon" else paths.DAILY / day


def day_film(day: str, slot: str = "evening") -> str:
    f = _slot_dir(day, slot) / "slug"
    return f.read_text(encoding="utf-8").strip() if f.is_file() else ""


def free_slot(day: str) -> str:
    """The post of `day` that has no film yet, the earlier one first; '' when the day is full."""
    sc = settings.get("schedule")
    slots = ["evening"] if schedule.posts_on(day) == 1 else sorted(["evening", "noon"], key=lambda s: sc[f"{s}_time"])
    return next((s for s in slots if not day_film(day, s)), "")


def assign(day: str, entry: str, slot: str = "evening") -> str:
    """Give this post of `day` this film. Refuses a second film for the same post."""
    _need_other()
    if not DAY.match(day):
        raise ValueError("the day must look like 2026-12-14")
    row = next((e for e in status.queue() if e["entry"] == entry), None)
    if not row or row["state"] not in ("waiting", "held"):
        raise ValueError("that film is not waiting")
    if not (paths.STORIES / row["slug"] / "clips" / "film.mp4").is_file():
        raise ValueError("the film file is missing")
    if day_film(day, slot):
        raise ValueError(f"{day} already has a film ({day_film(day, slot)}): " + ("one post a day" if schedule.posts_on(day) == 1 else "that post is taken"))
    d = _slot_dir(day, slot)
    d.mkdir(parents=True, exist_ok=True)
    (d / "slug").write_text(row["slug"] + "\n", encoding="utf-8")
    with open(d / "status.log", "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%F %T')} DAY START {day}\n{time.strftime('%F %T')} DAY DONE {row['slug']}\n")
    status._queue_mod().note(entry, "done", f"given to {day}")
    return row["slug"]


def take_next(day: str, slot: str = "evening") -> str:
    """The film of a scheduled post: the one given to it, else the next waiting one. '' when nothing waits."""
    _need_other()
    if day_film(day, slot):
        return day_film(day, slot)
    waiting = [e["entry"] for e in status.queue() if e["state"] == "waiting"]
    e = schedule.pick(waiting, day, 2 if slot == "noon" else 1)
    return assign(day, e, slot) if e else ""
