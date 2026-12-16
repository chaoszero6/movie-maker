"""Which film runs on which date: pins, order, hold (data/channel/schedule.json). Pure functions, stdlib only.

story_queue.py `next --day D --slot N` calls pick(); with no schedule.json the result is the old behaviour (name order).
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from . import paths, settings


def load(path: Path | None = None) -> dict:
    try:
        d = json.loads((path or paths.SCHEDULE).read_text(encoding="utf-8"))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    d.setdefault("pins", {}); d.setdefault("order", []); d.setdefault("hold", []); d.setdefault("engine", {})
    return d


def save(d: dict, path: Path | None = None) -> None:
    path = path or paths.SCHEDULE
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {"pins": {day: {s: e for s, e in slots.items() if e} for day, slots in d["pins"].items()},
             "order": list(dict.fromkeys(d["order"])), "hold": sorted(set(d["hold"])), "engine": d["engine"]}
    clean["pins"] = {k: v for k, v in clean["pins"].items() if v}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def reserved_after(sched: dict, day: str) -> set[str]:
    """Entries pinned to a LATER date: they must not be taken early."""
    return {e for date, slots in sched["pins"].items() if date > day for s, e in slots.items() if s in ("1", "2") and e}


def pick(waiting: list[str], day: str, slot: int, sched: dict | None = None) -> str | None:
    sched = sched if sched is not None else load()
    pin = (sched["pins"].get(day) or {}).get(str(slot))
    if pin and pin in waiting:
        return pin
    held, res = set(sched["hold"]), reserved_after(sched, day)
    order = {n: i for i, n in enumerate(sched["order"])}
    cand = sorted((e for e in waiting if e not in held and e not in res), key=lambda e: (order.get(e, 10**6), e))
    return cand[0] if cand else None


def films_on(day: str) -> int:
    key = dt.date.fromisoformat(day).strftime("%a").lower()[:3]
    return int(settings.get(f"schedule.films_per_day.{key}", 1))


def predict(waiting: list[str], days: int = 21, start: str | None = None, sched: dict | None = None) -> list[dict]:
    """Simulate the picks for the next `days` days (today counts unless its film already started)."""
    sched = sched if sched is not None else load()
    today = dt.date.fromisoformat(start) if start else dt.date.today()
    if not start and (paths.DAILY / today.isoformat() / "started").exists():
        today += dt.timedelta(days=1)
    left = list(waiting)
    out = []
    for i in range(days):
        d = (today + dt.timedelta(days=i)).isoformat()
        slots = []
        for slot in range(1, films_on(d) + 1):
            e = pick(left, d, slot, sched)
            pinned = (sched["pins"].get(d) or {}).get(str(slot))
            if pinned and pinned not in left:
                slots.append({"slot": slot, "entry": None, "pinned": pinned, "reason": "pinned entry is not waiting"})
                continue
            if e:
                left.remove(e)
            slots.append({"slot": slot, "entry": e, "pinned": pinned if pinned == e else None,
                          "reason": "" if e else "queue empty: the writer makes a film (or the day fails)"})
        out.append({"date": d, "weekday": dt.date.fromisoformat(d).strftime("%a"), "slots": slots})
    return out


def two_post_days() -> list[str]:
    """Another channel: the posting days that get two posts (the second one at schedule.noon_time)."""
    fpd, days = settings.get("schedule.films_per_day", {}), settings.get("schedule.post_days", [])
    return [d for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun") if d in days and fpd.get(d) == 2]


def posts_on(day: str) -> int:
    """Another channel: how many films that day may take (2 on a two-post day, else 1, also for a day posted by hand)."""
    return 2 if dt.date.fromisoformat(day).strftime("%a").lower()[:3] in two_post_days() else 1


# -- edits (each returns the new schedule) --------------------------------------------------------------------------
def set_pin(date: str, slot: int, entry: str | None) -> dict:
    dt.date.fromisoformat(date)
    if slot not in (1, 2):
        raise ValueError("slot must be 1 or 2")
    d = load()
    if entry:                                           # an entry can be pinned once
        for day, slots in d["pins"].items():
            for s, e in list(slots.items()):
                if e == entry:
                    slots.pop(s)
        d["pins"].setdefault(date, {})[str(slot)] = entry
    else:
        d["pins"].get(date, {}).pop(str(slot), None)
    save(d)
    return load()


def set_order(order: list[str]) -> dict:
    d = load(); d["order"] = list(order); save(d); return load()


def set_hold(entry: str, held: bool) -> dict:
    d = load(); hold = set(d["hold"])
    (hold.add if held else hold.discard)(entry)
    d["hold"] = sorted(hold); save(d); return load()


def set_engine(entry: str, engine: str | None) -> dict:
    d = load()
    if engine in ("legacy", "moviemaker"):
        d["engine"][entry] = engine
    else:
        d["engine"].pop(entry, None)
    save(d); return load()
