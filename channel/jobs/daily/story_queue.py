#!/usr/bin/env python3
"""story_queue.py: the queue of ready-made films for the 04:00 job (user's request, 2026-11-30).

The stories are written ahead of time (Claude, in a session with the user), one folder each in
data/channel/queue/NN-<slug>/ (film.py, tamil_check.md), with the built plan and kit in data/channel/stories/<slug>/.
run_daily.sh renders them in order, one a day (two on Saturday and Sunday), instead of asking a model for a story.

  story_queue.py next [--day D --slot N]   print "<entry> <slug>" for the next film to render; exit 3 when there is none.
                                      With a schedule (data/channel/schedule.json: pins, order, hold) the film pinned to that day and
                                      slot comes first; with no schedule it is the first waiting entry in name order, as always
  story_queue.py engine <entry>       print legacy (film.py) or moviemaker (mm.json) for the entry
  story_queue.py hold|unhold <entry>  keep a film out of the picks / put it back (the schedule, not the state file)
  story_queue.py left                 print how many films are still waiting (held ones are not counted)
  story_queue.py list                 print every entry and its state
  story_queue.py take   <entry> <job> note that a run has started on it
  story_queue.py done   <entry>       rendered, reviewed and copied: never taken again
  story_queue.py fail   <entry> <why> the run failed; the entry is tried once more on a later day, then skipped
  story_queue.py reject <entry> <why> the plan itself is not valid; never taken again

An entry waits when it has a `ready` file (written last, after every check passed), its plan
stories/<slug>/movie.json exists (a moviemaker entry has mm.json instead of film.py and needs no plan), and its `state` file has no "done" or "rejected" line and fewer than two
"failed" lines. Entries are taken in name order. QUEUE_DIR overrides the queue folder (for tests).
"""
import os, re, sys, time
from pathlib import Path
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))   # repo root, for `channel`
from channel import paths as CH

DAILY = Path(__file__).resolve().parent
QUEUE = Path(os.environ.get("QUEUE_DIR") or CH.QUEUE)
MAX_FAILS = 2


def entries():
    return sorted(p for p in QUEUE.iterdir() if p.is_dir() and re.match(r"\d\d-[a-z0-9-]+$", p.name)) if QUEUE.is_dir() else []


def slug_of(entry):
    return entry.name[3:]


def state_of(entry):
    f = entry / "state"
    words = [line.split()[0] for line in f.read_text(encoding="utf-8").splitlines() if line.strip()] if f.is_file() else []
    if not (entry / "ready").is_file():
        return "draft"
    if "done" in words:
        return "done"
    if "rejected" in words:
        return "rejected"
    if words.count("failed") >= MAX_FAILS:
        return "skipped"
    if not (entry / "mm.json").is_file() and not (CH.STORIES / slug_of(entry) / "movie.json").is_file():
        return "no-plan"
    return "waiting"


def engine_of(entry):
    """legacy (film.py: built by common_q, rendered by the channel's own 2-pass renderer) or moviemaker (mm.json: a movie-maker project)."""
    if (entry / "mm.json").is_file() and not (entry / "film.py").is_file():
        return "moviemaker"
    if (entry / "film.py").is_file():
        return "legacy"
    try:
        from channel import settings as ST
        return ST.get("engine.default", "legacy")
    except Exception:  # noqa: BLE001
        return "legacy"


def _schedule():
    try:
        from channel import schedule as SCH
        return SCH
    except Exception:  # noqa: BLE001  a broken schedule module must never stop the day
        return None


def held():
    SCH = _schedule()
    try:
        return set(SCH.load()["hold"]) if SCH else set()
    except Exception:  # noqa: BLE001
        return set()


def pick(day, slot):
    """The entry to render for this day and slot (see the module doc). Falls back to the first waiting entry."""
    w = waiting()
    SCH = _schedule()
    if SCH is not None:
        try:
            name = SCH.pick([e.name for e in w], day, slot)
            return next((e for e in w if e.name == name), None)
        except Exception:  # noqa: BLE001
            pass
    return w[0] if w else None


def waiting():
    return [e for e in entries() if state_of(e) == "waiting"]


def note(name, word, text=""):
    entry = QUEUE / name
    if not entry.is_dir():
        sys.exit(f"no such queue entry: {name}")
    with open(entry / "state", "a", encoding="utf-8") as f:
        f.write(f"{word} {time.strftime('%F %T')} {text}".rstrip() + "\n")


def _opt(args, name, default):
    if name in args:
        i = args.index(name)
        v = args[i + 1] if i + 1 < len(args) else default
        del args[i:i + 2]
        return v
    return default


def main():
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else ""), list(sys.argv[2:])
    day, slot = _opt(args, "--day", time.strftime("%Y-%m-%d")), int(_opt(args, "--slot", 1))
    if cmd == "next":
        e = pick(day, slot)
        if e is None:
            sys.exit(3)
        print(e.name, slug_of(e))
    elif cmd == "engine" and args:
        e = QUEUE / args[0]
        print(engine_of(e) if e.is_dir() else "legacy")
    elif cmd in ("hold", "unhold") and args:
        SCH = _schedule()
        if SCH is None:
            sys.exit("the schedule module is not available")
        SCH.set_hold(args[0], cmd == "hold")
    elif cmd == "left":
        h = held()
        print(len([e for e in waiting() if e.name not in h]))
    elif cmd == "list":
        for e in entries():
            print(f"{e.name:34} {state_of(e)}")
    elif cmd in ("take", "done", "fail", "reject") and args:
        note(args[0], {"take": "taken", "done": "done", "fail": "failed", "reject": "rejected"}[cmd], " ".join(args[1:]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
