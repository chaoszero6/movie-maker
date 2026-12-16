"""Turn a job's status.log into a step-by-step run: what is done, what is happening now, what failed, in plain words.

Pure functions (`parse`) read only the text of a log, so they can be tested on real logs. `live()` adds the files and the
unit state around it. Nothing here changes anything.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import paths, status

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)$")
POST_STEPS = [("start", "Started"), ("seo", "SEO keywords"), ("browser", "Browser"), ("preflight", "Account check"),
              ("instagram", "Instagram"), ("youtube", "YouTube"), ("pinterest", "Pinterest"), ("finish", "Finish")]
FILM_STEPS = [("start", "Started"), ("pick", "Story picked"), ("hook", "Hook check"), ("render", "Render"),
              ("listen", "Listening check"), ("review", "Frame review"), ("copy", "Copy to storage"), ("finish", "Done")]
MAKE_STEPS = [("start", "Started"), ("idea", "Idea"), ("render", "Film render"), ("finish", "Done")]
RUNNING_WORDS = ("claude is", "filling in", "posting the", "looking for", "checking", "waiting", "rendering", "reviewing", "(try ", "restarting")
URL = re.compile(r"https?://\S+")


def _classify_platform(msg: str) -> tuple[str, str] | None:
    """msg is the text after '<platform>: '. Returns (state, note)."""
    low = msg.lower()
    note = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", msg)).strip()[:90]       # the long detail stays in the log lines
    if "no link from the upload" in low and "looking" in low:
        return "running", "the upload gave no link: looking for the draft in Studio"
    if "uploaded" in low and "filling in" in low:
        return "running", "uploaded as Private: filling in the details"
    if "upload failed" in low:
        return "failed", "the upload failed (details in the log below)"
    if "switched off" in low or low.startswith("skipped") or " skipped" in low:
        return "skipped", note
    if any(w in low for w in ("claude is", "filling in", "posting the", "looking for")):
        return "running", note
    if "failed" in low or "could not" in low or "did not confirm" in low:
        return "failed", note
    if any(w in low for w in ("published", "already posted", "already pinned", "posted ", "pinned ", "healed")) or URL.search(msg):
        return "done", note
    return None


def _classify(kind: str, key: str, msg: str) -> tuple[str, str] | None:
    low = msg.lower()
    if kind == "post":
        if key == "start":
            return ("done", "") if msg.startswith("START") else None
        if key == "seo" and low.startswith("seo:"):
            return ("running", "checking the keywords") if "checking" in low else ("done", msg[4:].strip()[:100])
        if key == "browser":
            if "extension connected" in low:
                return "done", "Claude-in-Chrome connected"
            if "browser: dsh" in low:
                return "done", "dsh (local model)"
            if "x control" in low and "posting with" in low:
                return "done", "X control (extension not connected)"
            if low.startswith("browser: waiting"):
                return "running", "waiting: another channel is using the browser"
            if "not connected yet" in low or "restarting the claude-desktop" in low or "recreating it" in low:
                return "running", msg[:120]
        if key == "preflight" and low.startswith("preflight:"):
            if "checking" in low:
                return "running", "looking at the signed-in accounts"
            if "not ready" in low:
                return "failed", msg[10:].strip()[:200]
            if "nothing is posted to" in low:
                return "failed", "the right account is not open: " + msg[10:].strip()[:120]
            return "done", msg[10:].strip()[:100]
        for plat in ("instagram", "youtube", "pinterest"):
            if key == plat and low.startswith(plat + ":"):
                return _classify_platform(msg[len(plat) + 1:].strip())
            m = re.match(rf"heal {plat} \(attempt (\d+)\): (.*)", msg)
            if key == plat and m:
                return "running", f"self-heal attempt {m.group(1)}: {m.group(2)[:100]}"
            if key == plat and low.startswith(plat + ": healed"):
                return "done", "healed"
        return None
    if kind == "make":
        if key == "start":
            return ("done", "") if msg.startswith("START") else None
        if key == "idea":
            if low.startswith("waiting:"):
                return "running", msg[:120]
            if "other film is finished" in low:
                return "running", "writing the idea"
            if low.startswith(("idea:", "the writer ai")):
                return "done", msg[:120]
        if key == "render" and (low.startswith("movie-maker project") or low.startswith("carrying on")):
            return "running", msg[:120]
        return None
    # film
    if key == "start":
        return ("done", "") if "DAY START" in msg else None
    if key == "pick" and "story queue: taking" in low:
        return "done", msg.split("taking", 1)[1].strip()[:100]
    if key == "pick" and "auto-writ" in low:
        return "running", msg[:120]
    if key == "hook" and low.startswith("hook check"):
        return ("failed" if "fail" in low or "no hook" in low else "done"), msg[11:].strip()[:120]
    if key == "render":
        if "rendering (" in low or "rendering in" in low:
            return "running", "rendering"
        if low.startswith("rendered:"):
            return "done", msg[9:].strip()[:100]
    if key == "listen" and low.startswith("listening check:"):
        return "done", msg[16:].strip()[:140]
    if key == "review":
        if low.startswith("reviewing:"):
            return "running", msg[10:].strip()[:100]
        if "review written" in low:
            return "done", msg.split("review written:", 1)[-1].strip()[:140]
    if key == "copy" and ("copied to 245" in low or "copy to 245" in low):
        return ("failed" if "fail" in low else "done"), msg[:120]
    return None


def _secs(a: str, b: datetime) -> int:
    return max(0, int((b - datetime.strptime(a, "%Y-%m-%d %H:%M:%S")).total_seconds()))


def ago(s: int | None) -> str:
    if s is None:
        return ""
    return f"{s} s" if s < 90 else f"{round(s / 60)} min" if s < 5400 else f"{s / 3600:.1f} h"


def parse(text: str, kind: str, now: datetime | None = None) -> dict:
    """kind: 'post' (evening/noon), 'film' (film/film2) or 'make' (another channel's film). Returns the newest run in the log."""
    now = now or datetime.now()
    rows = []
    for ln in text.splitlines():
        m = LINE.match(ln)
        if m and "dry run" not in ln.lower() and "dry-run" not in ln.lower():
            rows.append((m.group(1), re.sub(r"^film 2: ", "", m.group(2))))
    start_re = re.compile(r"^DAY START\b" if kind == "film" else r"^START\b")
    si = max((i for i, (_, m) in enumerate(rows) if start_re.search(m)), default=0)
    run = rows[si:]
    defs = {"post": POST_STEPS, "film": FILM_STEPS, "make": MAKE_STEPS}[kind]
    steps = {k: {"key": k, "label": lab, "state": "pending", "note": "", "at": ""} for k, lab in defs}
    result = None
    for at, msg in run:
        if msg.startswith("DONE") or msg.startswith("DAY DONE"):
            result = ("done", msg)
        elif msg.startswith("FAILED") or msg.startswith("DAY FAILED"):
            result = ("failed", msg)
        elif msg.startswith("STOPPED") or msg.startswith("DAY STOPPED"):
            result = ("stopped", msg)
        elif msg.startswith(("paused from the dashboard", "nothing to post:", "nothing to make:", "film making is off")):
            result = ("stopped", "STOPPED: " + msg)
        for key in steps:
            if key == "finish":
                continue
            c = _classify(kind, key, msg)
            if c:
                steps[key].update(state=c[0], note=c[1], at=at)
    # a step that began but whose next one has already started is over (unless it failed)
    order = [k for k, _ in defs]
    last_touched = max((i for i, k in enumerate(order) if steps[k]["state"] != "pending" and k != "finish"), default=-1)
    for i, k in enumerate(order):
        if steps[k]["state"] == "running" and i < last_touched and k not in ("instagram", "youtube", "pinterest"):
            steps[k]["state"] = "done"
            if any(w in steps[k]["note"].lower() for w in RUNNING_WORDS):
                steps[k]["note"] = "done"
    state = "running" if run else "waiting"
    if result:
        state = result[0]
        fin = steps["finish"]
        fin.update(state={"done": "done", "stopped": "skipped"}.get(result[0], "failed"), note=re.sub(r"^(DAY )?(DONE|FAILED|STOPPED):?\s*", "", result[1])[:200], at=run[-1][0])
        for s in steps.values():
            if s["state"] == "running" and result[0] == "stopped":
                s.update(state="skipped", note="stopped here")
            elif s["state"] == "running":
                s["state"] = "done" if result[0] == "done" else "failed"
            elif s["state"] == "pending" and result[0] in ("failed", "stopped"):
                s["state"] = "skipped" if s["key"] != "finish" else s["state"]
    started = run[0][0] if run else ""
    until = datetime.strptime(run[-1][0], "%Y-%m-%d %H:%M:%S") if result else now      # a finished run stops counting
    last_at = run[-1][0] if run else ""
    lst = list(steps.values())
    cur = next((s for s in lst if s["state"] == "running"), None)
    idle = _secs(last_at, now) if last_at else None
    if result:
        headline = {"done": "Finished", "stopped": "Stopped"}.get(result[0], "Failed") + (": " + steps["finish"]["note"] if steps["finish"]["note"] else "")
    elif cur:
        headline = f"{cur['label']}: {cur['note'] or 'working'}" + (f" (since {ago(_secs(cur['at'], now))})" if cur["at"] else "")
        if idle is not None and idle > 300:
            headline += f". No new log line for {ago(idle)}: the browser task may be slow, nothing is wrong yet"
    elif run:
        nxt = next((x for x in lst if x["state"] == "pending"), None)
        lastdone = next((x for x in reversed(lst) if x["state"] == "done" and x["key"] != "start"), None)
        headline = (f"{lastdone['label']} done. " if lastdone else "Started. ") + (f"Next: {nxt['label']}" if nxt else "Finishing")
        if idle is not None and idle > 300:
            headline += f". No new log line for {ago(idle)}"
    else:
        headline = "Waiting for the first log line"
    done_n = sum(1 for s in lst if s["state"] in ("done", "skipped"))
    return {"state": state, "started": started, "elapsed_s": _secs(started, until) if started else 0, "last_update_s": idle,
            "headline": headline, "steps": lst, "step_no": min(done_n + (0 if result else 1), len(lst)), "step_total": len(lst),
            "lines": [{"at": a[11:], "msg": m[:220]} for a, m in run[-14:]]}


# ------------------------------------------------------------------------------------------------ files around it
def _log_for(day: str, slot: str) -> tuple[Path, str, Path, str]:
    """(status.log, kind, folder of the run, slug)"""
    base = paths.DAILY / day
    sub = {"film": base, "film2": base / "film2", "evening": base / "evening", "noon": base / "noon", "make": base / "make"}[slot]
    slugf = (base / "film2" / "slug") if slot in ("film2", "noon") else (sub / "slug") if slot == "make" else (base / "slug")
    slug = slugf.read_text().strip() if slugf.is_file() else ""
    return sub / "status.log", ("film" if slot in ("film", "film2") else "make" if slot == "make" else "post"), sub, slug


def _unit(day: str, slot: str) -> dict:
    name = f"{status.unit_prefix()}repost-{day}-{slot}.service"
    try:
        out = subprocess.run(["systemctl", "show", name, "-p", "ActiveState,Result,ExecMainStatus", "--no-pager"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    d = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
    return {"name": name, "active": d.get("ActiveState", ""), "result": d.get("Result", ""), "exit": d.get("ExecMainStatus", "")}


def _task() -> str:
    """The browser task of the current channel (the browser is shared: another channel's task is not ours)."""
    try:
        out = subprocess.run(["pgrep", "-fa", r"chrome_run\.sh|dsh --profile"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for ln in out.splitlines():
        if "pgrep" in ln or "/bin/bash -c" in ln or status._channel_of(ln.split(" ", 1)[0]) != str(paths.data()):
            continue
        m = re.search(r"chrome_run\.sh (\S+)", ln)
        if m:
            return m.group(1)
        if "dsh --profile" in ln:
            return "dsh browser task"
    return ""


def live(day: str, slot: str, now: datetime | None = None) -> dict:
    log, kind, folder, slug = _log_for(day, slot)
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    out = parse(text, kind, now)
    out.update(day=day, slot=slot, slug=slug, kind=kind, unit=_unit(day, slot) if kind == "post" else {})
    # the unit failed before it wrote anything: say so instead of "waiting"
    u = out["unit"]
    if u and out["state"] in ("waiting", "running") and u.get("result") not in ("", "success", None) and u.get("active") in ("failed", "inactive"):
        out["state"] = "failed"
        out["headline"] = f"The run could not start (systemd: {u.get('result')}, exit {u.get('exit')}). See the journal of {u.get('name')}."
    if kind == "film" and slug:
        fi = status.film_info(slug)
        out["render"] = {k: fi[k] for k in ("clips", "clips_done", "latest_clip", "latest_frame", "planned_s", "film")}
        rs = next((s for s in out["steps"] if s["key"] == "render"), None)
        if rs and rs["state"] == "running" and fi["clips"]:
            rs["note"] = f"clip {min(fi['clips_done'] + 1, fi['clips'])} of {fi['clips']} ({fi['clips_done']} done)"
            out["headline"] = f"Render: {rs['note']}"
        elif rs and out["state"] == "stopped" and rs["note"] == "stopped here":
            rs["note"] = f"stopped: {fi['clips_done']} of {fi['clips']} clips done"
            out["headline"] += f". {fi['clips_done']} of {fi['clips']} clips are done and kept"
    heal = []
    hf = folder / "heal.jsonl"
    if kind == "post" and hf.is_file():
        for ln in hf.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(ln)
            except ValueError:
                continue
            if row.get("at", "") >= out["started"]:
                heal.append({k: row.get(k) for k in ("at", "platform", "attempt", "diagnosis", "action", "result")})
    out["heal"] = heal[-6:]
    br = next((s for s in out["steps"] if s["key"] == "browser"), None)
    out["waiting_browser"] = out["state"] == "running" and bool(br) and br["state"] == "running" and br["note"].startswith("waiting:")
    out["task"] = _task() if out["state"] == "running" and kind == "post" and not out["waiting_browser"] else ""
    out["running"] = out["state"] == "running" and bool((folder / "started").exists() or status.running(own=True))
    return out


def active(now: float | None = None) -> list[dict]:
    """Runs that are going now, or that wrote their log in the last 10 minutes; else the one that finished last."""
    # another channel's film/status.log only records which film a day was given: its own jobs are "make" and "evening"
    slots = ("film", "film2", "noon", "evening") if paths.is_main() else ("make", "noon", "evening")
    found, newest = [], None                                                    # newest = (mtime, day, slot)
    for d in status.days(4):
        for slot in slots:
            j = d.get(slot)
            if not j:
                continue
            log = _log_for(d["date"], slot)[0]
            mtime = log.stat().st_mtime if log.is_file() else 0
            if j["state"] == "running" or (mtime and time.time() - mtime < 600):
                found.append(live(d["date"], slot))
            elif mtime and j["state"] in ("done", "failed", "stopped") and (newest is None or mtime > newest[0]):
                newest = (mtime, d["date"], slot)
    if found:
        return found
    return [live(*newest[1:])] if newest else []
