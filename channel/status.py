"""Read-only views of the channel: today's jobs, the queue, the films, the posted links, the timers, live tails."""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import paths, registry, schedule, settings

URL = re.compile(r"https?://[^\s)]+")
DATE = re.compile(r"^\d{4}-\d\d-\d\d$")
UNITS = {"film": "hahakids-daily-film", "film2": "hahakids-daily-film", "evening": "hahakids-evening-post", "noon": "hahakids-noon-post"}


def unit_prefix() -> str:
    """systemd units of the current channel: hahakids-* for the main one, mmchan-<id>-* for the others."""
    return "hahakids-" if paths.is_main() else f"mmchan-{registry.current()['id']}-"


def _lines(path: Path, tail: int | None = None) -> list[str]:
    try:
        ls = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return ls[-tail:] if tail else ls


def slugs() -> set[str]:
    out = set()
    for base in (paths.STORIES,):
        if base.is_dir():
            out |= {p.name for p in base.iterdir() if p.is_dir()}
    return out


def posted() -> dict[str, dict]:
    """{slug: {"ig": url, "yt": url, "pin": url}} from the three posted logs (the source of truth)."""
    known = slugs()
    out: dict[str, dict] = {}
    for key, log in (("ig", paths.INSTAGRAM / "posted.log"), ("yt", paths.YOUTUBE / "uploads_ok.txt"), ("pin", paths.PINTEREST_LOG)):
        for line in _lines(log):
            m = URL.search(line)
            slug = next((t for t in line.split() if t in known), None)
            if m and slug:
                out.setdefault(slug, {})[key] = m.group(0)
    return out


# ------------------------------------------------------------------------------------------------ the queue
def _queue_mod():
    import importlib.util
    f = paths.CODE / "jobs" / "daily" / "story_queue.py"
    spec = importlib.util.spec_from_file_location("channel_story_queue", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.QUEUE = paths.QUEUE
    return m


def queue() -> list[dict]:
    q = _queue_mod()
    sched = _read_json(paths.SCHEDULE)
    held = set(sched.get("hold", []))
    pins: dict[str, list] = {}
    for day, slots in (sched.get("pins") or {}).items():
        for slot, entry in slots.items():
            if slot in ("1", "2") and entry:
                pins.setdefault(entry, []).append(f"{day}#{slot}")
    out = []
    for e in q.entries():
        st = q.state_of(e)
        out.append({"entry": e.name, "slug": q.slug_of(e), "state": "held" if (st == "waiting" and e.name in held) else st,
                    "engine": q.engine_of(e) if hasattr(q, "engine_of") else ("moviemaker" if (e / "mm.json").is_file() else "legacy"),
                    "film": (paths.STORIES / q.slug_of(e) / "clips" / "film.mp4").is_file(),
                    "pins": pins.get(e.name, []), "ready": (e / "ready").is_file(),
                    "log": _lines(e / "state", 3)})
    order = {n: i for i, n in enumerate(sched.get("order", []))}
    out.sort(key=lambda d: (order.get(d["entry"], 10_000), d["entry"]))
    return out


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if default is None else default


# ------------------------------------------------------------------------------------------------ jobs
def _is_dry(line: str) -> bool:
    low = line.lower()
    return "dry run" in low or "dry-run" in low


def _job_state(log: Path, started: Path, kind: str, paused: bool) -> dict:
    """pending | running | done | failed | stopped | skipped | paused. Dry-run lines never count; running needs the `started` marker."""
    lines = [ln for ln in _lines(log) if not _is_dry(ln)]
    res = None
    res_i = -1
    for i in range(len(lines) - 1, -1, -1):
        ln = lines[i]
        if kind in ("film", "film2"):
            m = re.search(r"DAY (DONE|FAILED|STOPPED)\b:?\s*(.*)", ln)
        else:
            m = re.match(r"^\S+ \S+ (DONE|FAILED|STOPPED)\b:?\s*(.*)", ln)
        if m:
            res = (m.group(1), m.group(2).strip())
            res_i = i
            break
    # a start line newer than the last result is a run in progress (a retry after a failure must not show the old FAILED)
    start_re = re.compile(r"DAY START\b" if kind in ("film", "film2") else r"^\S+ \S+ START\b")
    start_i = max((i for i, ln in enumerate(lines) if start_re.search(ln)), default=-1)
    if res and start_i > res_i and started.exists():
        res = None
    skip_line = next((ln for ln in reversed(lines[-4:]) if "paused from the dashboard" in ln or ("catch-up" in ln and "skipped" in ln) or "; skipped" in ln), None)
    if res and res[0] == "DONE":
        state = "done"
    elif res and res[0] == "STOPPED":
        state = "stopped"
    elif res:
        state = "failed"
    elif skip_line:
        state = "skipped"
    elif started.exists():
        state = "running"
    else:
        state = "paused" if paused else "pending"
    if state == "skipped":
        detail = skip_line[20:160]
    elif state in ("pending", "paused"):
        detail = ""
    else:
        detail = res[1] if res else (lines[-1][20:160] if lines else "")
    return {"state": state, "detail": detail, "last": lines[-1][:200] if lines else "", "log": str(log.relative_to(paths.DATA)) if log.exists() else ""}


def day(date: str) -> dict:
    d = paths.DAILY / date
    paused = settings.get("paused", {})
    slug = lambda p: (p.read_text().strip() if p.is_file() else "")
    return {
        "date": date,
        "film": {"slug": slug(d / "slug"), **_job_state(d / "status.log", d / "started", "film", paused.get("film", False))},
        "film2": {"slug": slug(d / "film2" / "slug"), **_job_state(d / "film2" / "status.log", d / "film2" / "started", "film2", False)}
        if (d / "film2").exists() else None,
        "evening": {"slug": slug(d / "slug"), **_job_state(d / "evening" / "status.log", d / "evening" / "started", "evening", paused.get("evening", False))},
        "noon": {"slug": slug(d / "film2" / "slug"), **_job_state(d / "noon" / "status.log", d / "noon" / "started", "noon", paused.get("noon", False))}
        if (d / "noon").exists() or (d / "film2").exists() or (not paths.is_main() and schedule.posts_on(date) == 2) else None,
        # the film job of a channel other than the main one (channel/making.py)
        "make": None if paths.is_main() else {"slug": slug(d / "make" / "slug"), **_job_state(d / "make" / "status.log", d / "make" / "started", "make", paused.get("make", False))},
    }


def mark_stopped(date: str, slot: str) -> None:
    """Close a run the owner stopped: a killed script can't write its own last line, and without one it looks like it is still running."""
    d = paths.DAILY / date
    log = {"film": d, "film2": d / "film2", "evening": d / "evening", "noon": d / "noon", "make": d / "make"}[slot] / "status.log"
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%F %T')} {'DAY ' if slot in ('film', 'film2') else ''}STOPPED: from the dashboard\n")


def days(n: int = 14) -> list[dict]:
    names = sorted(p.name for p in paths.DAILY.iterdir() if p.is_dir() and DATE.match(p.name)) if paths.DAILY.is_dir() else []
    return [day(x) for x in names[-n:]][::-1]


def film_info(slug: str) -> dict:
    d = paths.STORIES / slug
    movie = _read_json(d / "movie.json")
    clips = movie.get("clips", []) if isinstance(movie, dict) else []
    frames = sum(c.get("duration_frames", 0) for c in clips)
    mp4 = d / "clips" / "film.mp4"
    done = len(list((d / "clips").glob("clip_*.mp4"))) if (d / "clips").is_dir() else 0
    num = lambda g, pat: max([int(m.group(1)) for f in g if (m := re.match(pat, f.name))] or [0])
    latest_clip = num((d / "clips").glob("clip_*.mp4"), r"clip_(\d+)\.mp4$") if (d / "clips").is_dir() else 0
    latest_frame = num((d / "frames").glob("clip_*_last.png"), r"clip_(\d+)_last\.png$") if (d / "frames").is_dir() else 0
    return {"slug": slug, "latest_clip": latest_clip, "latest_frame": latest_frame, "clips": len(clips), "clips_done": done, "planned_s": round(frames / 24) if frames else None,
            "film": mp4.is_file(), "film_mb": round(mp4.stat().st_size / 1e6, 1) if mp4.is_file() else None,
            "listen": "", "review": ""}


def _summaries(log: Path) -> dict:
    """The listening-check and review verdict lines the 04:00 job wrote into the day's status.log."""
    listen = review = ""
    for ln in _lines(log):
        if "listening check:" in ln:
            listen = ln.split("listening check:", 1)[1].strip()[:200]
        elif "review written:" in ln:
            review = ln.split("review written:", 1)[1].strip()[:240]
    return {"listen": listen, "review": review}


def stories(n: int = 30) -> list[dict]:
    post = posted()
    ds = days(60)
    rows: list[dict] = []
    seen: set[str] = set()
    for d in ds:
        for key in ("film", "film2"):
            j = d.get(key)
            if j and j.get("slug") and j["slug"] not in seen:
                seen.add(j["slug"])
                info = film_info(j["slug"])
                info.update(_summaries(paths.DAILY / d["date"] / ("film2" if key == "film2" else "") / "status.log"))
                rows.append({"date": d["date"], "slot": key, "status": j["state"], "detail": j["detail"],
                             **info, "posted": post.get(j["slug"], {})})
    return rows[:n]


def unposted(skip: set[str]) -> list[dict]:
    """Another channel's films that no day has been given yet. Its days only record the films handed to a post, so without
    these the Overview's film list would miss every film that is made and still waiting."""
    rows = []
    for e in queue():
        if e["state"] not in ("waiting", "held") or e["slug"] in skip or not e["film"]:
            continue
        ready = _lines(paths.QUEUE / e["entry"] / "ready", 1)
        info = film_info(e["slug"])
        info.update(listen="", review="")
        rows.append({"date": ready[0][:10] if ready else "", "slot": "", "status": e["state"], "detail": "", **info, "posted": {}})
    return rows


# ------------------------------------------------------------------------------------------------ processes, timers, tails
def _channel_of(pid: str) -> str:
    """The data folder a running job was started for (units of other channels set CHANNEL_DATA)."""
    try:
        env = dict(x.split("=", 1) for x in Path(f"/proc/{pid}/environ").read_bytes().decode("utf-8", "replace").split("\0") if "=" in x)
    except OSError:
        env = {}
    return env.get("CHANNEL_DATA") or str(paths.MAIN_DATA)


def running(own: bool = False) -> list[str]:
    """Channel jobs that are running now; `own`: only those of the current channel."""
    try:
        out = subprocess.run(["pgrep", "-fa", r"run_daily|post_evening|post_ig\.sh|render_batch|render_movie|channel (writer|engine|make-film)"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [ln for ln in out.splitlines() if "pgrep" not in ln and "/bin/bash -c" not in ln]
    return [ln[:160] for ln in rows if not own or _channel_of(ln.split(" ", 1)[0]) == str(paths.DATA)]


def timers() -> list[dict]:
    try:
        out = subprocess.run(["systemctl", "list-timers", unit_prefix() + "*", "--all", "--output=json", "--no-pager"],
                             capture_output=True, text=True, timeout=10).stdout
        rows = json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    res = []
    for r in rows:
        if not paths.is_main() and not re.match(r"(post|noon|film|repost-\d{4})", str(r.get("unit"))[len(unit_prefix()):]):
            continue                                         # a channel whose id starts with this one's
        nxt = r.get("next") or 0
        res.append({"unit": r.get("unit"), "activates": r.get("activates"),
                    "next": time.strftime("%Y-%m-%d %H:%M", time.localtime(nxt / 1e6)) if nxt else "",
                    "left_s": int(nxt / 1e6 - time.time()) if nxt else None})
    return sorted(res, key=lambda x: (x["next"] == "", x["next"]))


def tail(job: str, since: int = 0) -> dict:
    """job = '<date>/<slot>' with slot in film|film2|evening|noon. Returns new bytes of its status.log plus render progress."""
    m = re.match(r"^(\d{4}-\d\d-\d\d)/(film|film2|evening|noon|make)$", job)
    if not m:
        raise ValueError("job must look like 2026-12-12/evening")
    date, slot = m.groups()
    base = paths.DAILY / date
    log = {"film": base / "status.log", "film2": base / "film2" / "status.log", "evening": base / "evening" / "status.log",
           "noon": base / "noon" / "status.log", "make": base / "make" / "status.log"}[slot]
    data = log.read_bytes() if log.is_file() else b""
    since = since if 0 <= since <= len(data) else 0
    out = {"offset": len(data), "text": data[since:].decode("utf-8", "replace"), "render": None}
    slug = ""
    sf = (base / "film2" / "slug") if slot in ("film2", "noon") else (base / "slug")
    if sf.is_file():
        slug = sf.read_text().strip()
    if slug and slot in ("film", "film2"):
        out["render"] = film_info(slug)
        rl = _lines(paths.STORIES / slug / "render.log", 1)
        out["render"]["last"] = rl[0][:160] if rl else ""
    return out


def disk() -> dict:
    import shutil
    u = shutil.disk_usage("/")
    return {"free_gb": round(u.free / 1e9, 1), "total_gb": round(u.total / 1e9)}


def overview() -> dict:
    q = queue()
    waiting = [e for e in q if e["state"] == "waiting"]
    today = time.strftime("%Y-%m-%d")
    films = stories(30)
    if not paths.is_main():
        films = sorted(unposted({r["slug"] for r in films}) + films, key=lambda r: r["date"], reverse=True)
    return {"now": time.strftime("%Y-%m-%d %H:%M:%S"), "today": today, "queue_left": len(waiting), "queue": q,
            "warn_below": settings.get("stories.min_queue_warn", 4), "days": days(14), "timers": timers(), "running": running(own=True),
            "disk": disk(), "paused": settings.get("paused", {}), "stories": films}
