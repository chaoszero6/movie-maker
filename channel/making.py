"""A channel other than the main one can make its own films: one movie-maker film per run, added to the channel's Films.

When (settings `making.when`):
  off         nothing is made; films are added by hand in the Films tab
  after_main  run_daily.sh starts it when hahakidstamil's 04:00 job has finished (`python -m channel start-followers`)
  time        its own timer, mmchan-<id>-film.timer, at `making.time` on `making.days`
What: the first of `making.ideas`; with none left and `making.when_empty` = auto, the writer AI makes one up from "What this channel is"
(the claude backend may search the web for what is trending), or else movie-maker's own hint step does. A linked series makes its next episode.

Only one film is made at a time, whichever channel it belongs to: every film job (run_daily.sh too) holds data/channels/film.lock while it
works, and a second one waits for it. Posts queue the same way on the browser lock (channel/browser.py).

Log: daily/<day>/make/status.log (START / DONE / FAILED lines, read by status.day) and a copy of each line in daily/status.log.
    python -m channel make-film [--force]      the job (the unit mmchan-<id>-film.service runs it)
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import re
import subprocess
import time
from pathlib import Path

from moviemaker import guides

from . import browser, engines, films, llm, paths, registry, review, schedule, settings, status

WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
LOCK_WAIT_H = 12


def film_unit() -> str:
    return status.unit_prefix() + "film"


def lock_file() -> Path:
    return paths.CHANNELS / "film.lock"


def job_dir(day: str) -> Path:
    return paths.DAILY / day / "make"


def _today() -> str:
    return time.strftime("%Y-%m-%d")


class _Log:
    def __init__(self, day: str):
        self.dir = job_dir(day)
        self.dir.mkdir(parents=True, exist_ok=True)

    def __call__(self, msg: str) -> None:
        line = f"{time.strftime('%F %T')} {msg}"
        print(line, flush=True)
        with open(self.dir / "status.log", "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        with open(paths.DAILY / "status.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%F %T')} film: {msg}\n")


# ---- what to make ------------------------------------------------------------------------------------------------------
def shape_notes(m: dict, series: bool = False) -> str:
    """The length and shot rules as a directing note."""
    out = []
    if m.get("single_shot"):
        out.append("Exactly ONE continuous shot in ONE scene: no cuts, no second location, one camera move at most.")
    lo, hi = int(m.get("min_s") or 0), int(m["length_s"])
    out.append(f"The whole film lasts {lo}-{hi} seconds." if lo else f"The whole film lasts at most {hi} seconds.")
    return " ".join(out)


def series_cast(sid: str) -> str:
    """The series' title, style, cast and places in a few lines, for the idea writer. Empty when the bible can't be read."""
    b = status._read_json(paths.REPO / "projects" / sid / "bible.json")
    if not b:
        return ""
    lines = [f"Series: {b.get('title', sid)}. {b.get('logline', '')}".strip(), f"Look: {b.get('style', '')}".strip()]
    lines += [f"- {c.get('name', c.get('id'))} ({c.get('age', '?')}): {c.get('description', '')}" for c in b.get("characters", [])]
    lines += [f"- place: {l.get('name', l.get('id'))}: {l.get('description', '')}" for l in b.get("locations", [])]
    return "\n".join(x for x in lines if x)


def _made_titles(n: int = 30) -> list[str]:
    """Titles of the channel's films so far, newest last: the idea writer must not repeat them."""
    rows = []
    for e in status.queue():
        rows.append(films.read_kit(e["slug"])["title"] or e["slug"])
    return rows[-n:]


def write_idea(s: dict, log) -> dict | None:
    """One new idea from the writer AI: {"title", "idea"}. None when the AI fails (the caller falls back to movie-maker's hint step)."""
    m, about = s["making"], s["about"]
    system = ("You come up with ideas for short vertical videos for a social media channel. Answer with ONLY a JSON object "
              '{"title": "<a short catchy title, at most 80 characters, no hashtags>", "idea": "<the video in 2-4 plain sentences: who, where, '
              'what happens moment by moment, and the funny payoff>", "hook": "<1-2 short lines for the YouTube description that make the '
              'channel\'s audience watch and comment: a teaser that does not give the payoff away, then a question to the viewers; one or two '
              'emoji at most, no hashtags>"}.')
    rules = "".join(f"{g['body']}\n" for g in map(guides.get, m.get("guides", [])) if g)
    cast = series_cast(s["series"]) if s.get("series") else ""
    user = (f"The channel: {about['channel']}. One video: {about['film']}.\n"
            + (f"Every video is an episode of this series; use only its characters and places (pick one or two characters):\n{cast}\n" if cast else "")
            + (f"About the channel, its audience and what to avoid:\n{about['text']}\n" if about.get("text") else "")
            + (f"Directing notes:\n{m['notes']}\n" if m.get("notes") else "")
            + f"Shape: {shape_notes(m)}\n"
            + (f"Rules the video must follow:\n{rules}" if rules else "")
            + "First check what is trending this week on YouTube Shorts, TikTok and Instagram Reels for this audience (search the web if you can), "
              "and build the idea on one of those trends. It must be new: not one of the channel's earlier videos:\n"
            + "\n".join(f"- {t}" for t in _made_titles()) + "\n"
            + "The idea must be something an AI video model can show in that time: one place, few people, clear physical action. No real people, "
              "brands, logos, game titles or readable text in the picture.")
    try:
        r = llm.ask("writer", system, user, timeout=1800, web=True)
    except llm.LLMError as e:
        log(f"the writer AI made no idea ({str(e)[:160]}); movie-maker's story writer makes one up instead")
        return None
    title, idea = str((r or {}).get("title", "")).strip()[:100], str((r or {}).get("idea", "")).strip()
    hook = str((r or {}).get("hook", "")).strip()[:500]
    if not idea:
        log("the writer AI gave an empty idea; movie-maker's story writer makes one up instead")
        return None
    return {"title": title, "idea": idea, "hook": hook}


def pick(s: dict, log) -> dict | None:
    """{"text", "title", "from_list": bool} for the next film, or None when there is nothing to make."""
    m = s["making"]
    if m.get("prepared"):
        x = m["prepared"][0]
        return {"text": x.get("text", ""), "title": x.get("title", ""), "hook": x.get("hook", ""), "project": x["project"], "from_list": False}
    if m["ideas"]:
        return {"text": m["ideas"][0].strip(), "title": "", "from_list": True}
    if m["when_empty"] != "auto":
        return None
    idea = write_idea(s, log)
    if idea:
        log(f"idea: {idea['title'] or idea['idea'][:80]}")
        return {"text": idea["idea"], "title": idea["title"], "hook": idea.get("hook", ""), "from_list": False}
    if s["series"]:
        return {"text": "The next episode: a new situation the earlier episodes have not used, with the same cast and the same humour.", "title": "", "from_list": False}
    return {"text": f"Make up a new {s['about']['film']} for {s['about']['channel']}.", "title": "", "from_list": False}


def payload(s: dict, src: dict) -> tuple[str, dict]:
    """(API path, body) that starts the movie-maker project."""
    m = s["making"]
    notes = "\n".join(x for x in (s["about"].get("text", "") if not s["series"] else "", m.get("notes", ""), shape_notes(m)) if x)
    render: dict = {}
    if m.get("quality") or not s["series"]:
        q = m.get("quality") or "final"
        try:
            render.update(engines._api("GET", "/api/defaults")["quality_presets"][q])
        except (KeyError, TypeError):
            raise engines.EngineError(f"movie-maker has no quality preset {q!r}") from None
    if m.get("single_shot"):
        render["max_shot_length_s"] = float(m["length_s"])
    render.update({"length_mode": "auto", "max_film_length_s": float(m["length_s"]), "target_length_s": float(m["length_s"])})
    if m.get("single_shot") and int(m.get("min_s") or 0) >= m["length_s"] - 1:      # a set length, not "as long as it takes"
        render.update({"length_mode": "fixed", "shot_length_s": float(m["length_s"])})
    if not s["series"]:
        render["orientation"] = m["orientation"]                # a series keeps its own
    body = {"text": src["text"], "input_kind": "hint", "title": src["title"], "notes": notes, "run_mode": "autonomous", "render": render, "start": True}
    if m.get("guides"):
        body["guides"] = {"film": list(m["guides"]), "pool": [], "pool_all": False}
    return (f"/api/projects/{s['series']}/episodes" if s["series"] else "/api/projects"), body


def series_hashtags(sid: str) -> list[str]:
    """The hashtags set on the series (its Cast & places tab)."""
    tags = status._read_json(paths.REPO / "projects" / sid / "project.json").get("hashtags") if sid else None
    return [str(x) for x in tags if str(x).startswith("#")][:30] if isinstance(tags, list) else []


def kit_for(s: dict, title: str, src: dict) -> dict:
    """The post texts of a new film: its title; as description the writer's teaser for viewers (else the idea), the channel's
    lines for every description (Settings → Posting: subscribe line, fan-made note) and the series' hashtags (YouTube shows the
    first three above the title)."""
    tags = series_hashtags(s.get("series", ""))
    line = " ".join(tags)
    idea = src["text"] if src.get("text") and not src["text"].startswith(("The next episode:", "Make up a new")) else ""
    lead = str(src.get("hook") or "").strip() or idea
    extra = str((s.get("posting") or {}).get("yt_lines") or "").strip()
    return {"title": title, "caption": "\n\n".join(x for x in (title, line) if x)[:2200],
            "description": "\n\n".join(x for x in (lead, extra, line) if x)[:5000],
            "tags": ", ".join(t.lstrip("#") for t in tags)[:480]}


def _drop_idea(text: str) -> None:
    ideas = list(settings.get("making.ideas", []))
    for i, x in enumerate(ideas):
        if x.strip() == text:
            ideas.pop(i)
            settings.save({"making": {"ideas": ideas}})
            return


def _move_prepared(pid: str, again: bool = False) -> None:
    """Take a prepared project off the list; `again`: put it last, so one broken project does not block every day."""
    rows = list(settings.get("making.prepared", []))
    mine = [x for x in rows if x.get("project") == pid]
    settings.save({"making": {"prepared": [x for x in rows if x.get("project") != pid] + (mine if again else [])}})


# ---- the job -------------------------------------------------------------------------------------------------------------
def _lock(log):
    paths.CHANNELS.mkdir(parents=True, exist_ok=True)
    fh = open(lock_file(), "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except BlockingIOError:
        pass
    log("waiting: another channel is making a film (one film at a time)")
    end = time.time() + LOCK_WAIT_H * 3600
    while time.time() < end:
        time.sleep(20)
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            log("the other film is finished; starting")
            return fh
        except BlockingIOError:
            continue
    fh.close()
    raise engines.EngineError(f"another channel's film kept the GPU for {LOCK_WAIT_H} hours")


def _resume_today(jd: Path, log, n: str = "") -> tuple[str, dict | None]:
    """(project id, idea) of today's project when an earlier run of today left it unfinished; it is resumed. ('', None) otherwise."""
    pf = jd / f"project_id{n}"
    pid = pf.read_text(encoding="utf-8").strip() if pf.is_file() else ""
    if not pid or (jd / f"slug{n}").is_file():                  # none yet, or its film is already in Films
        return "", None
    try:
        p = engines._api("GET", f"/api/projects/{pid}")
    except engines.EngineError:
        return "", None
    src = status._read_json(jd / f"idea{n}.json") or {"text": str(p.get("text") or ""), "title": "", "from_list": False}
    st = (p.get("state") or {}).get("status", "")
    if st in ("error", "cancelled", "paused", "idle", "refused"):
        engines._api("POST", f"/api/projects/{pid}/resume", {})
        log(f"carrying on with today's project {pid} (it had stopped as {st})")
    else:
        log(f"carrying on with today's project {pid} ({st or 'unknown state'})")
    return pid, src


def _one_film(s: dict, jd: Path, day: str, n: str, log) -> str | None:
    """Make one film and add it to Films; `n` = "" for the day's first, "2" for its second. None when there is nothing to make."""
    fh = _lock(log)
    try:
        browser.note_holder("film")
        pid, src = _resume_today(jd, log, n)          # a run again on the same day carries on with that day's project
        if not pid:
            src = pick(s, log)
            if not src:
                return None
            if src.get("project"):                     # planned earlier: only render it
                pid = src["project"]
            else:
                path, body = payload(s, src)
                pid = engines._api("POST", path, body)["id"]
            (jd / f"project_id{n}").write_text(pid + "\n")
            (jd / f"idea{n}.json").write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
            log(f"movie-maker project {pid} started ({'episode of ' + s['series'] if s['series'] else 'a single film'}): {src['text'][:120]}")
        try:
            if src.get("project"):
                engines._api("POST", f"/api/projects/{pid}/resume", {})
            p = engines.wait_done(pid, log)
        except engines.EngineError:
            if src.get("project"):
                _move_prepared(pid, again=True)
            raise
        if src.get("project"):
            _move_prepared(pid)
        title = (p.get("title") or src["title"] or f"{registry.current()['name']} {day}")[:100]
        added = films.add(pid, kit_for(s, title, src))
        checked, hold = bool(s["making"].get("review_guide")), s["making"]["hold"]
        if hold or checked:                        # held first: a post must never take a film that is still being checked
            schedule.set_hold(added["entry"], True)
        (jd / f"slug{n}").write_text(added["slug"] + "\n")
        if checked:                                # still under the film lock: one heavy job at a time
            if not review.check(added["entry"], log):
                hold = True
            elif not hold:
                schedule.set_hold(added["entry"], False)
    finally:
        fh.close()
    if src["from_list"]:
        _drop_idea(src["text"])
    return f"{added['slug']}: “{title}” is in Films" + (", on hold until you release it" if hold else ", waiting for its post")


def run(force: bool = False) -> int:
    if paths.is_main():
        print("the main channel makes its films with run_daily.sh", flush=True)
        return 2
    day = _today()
    jd = job_dir(day)
    if (jd / "started").exists() and not force:
        print(f"{day}: this channel's film already ran today; not started again", flush=True)
        return 0
    log = _Log(day)
    (jd / "started").write_text(time.strftime("%F %T") + "\n")
    log(f"START {registry.current()['name']}: film of {day}")
    try:
        s = settings.load()
        if s["paused"].get("make") and not force:
            log("paused from the dashboard; skipped")
            return 0
        if s["making"]["when"] == "off" and not force:
            log("film making is off (Schedule); skipped")
            return 0
        count = schedule.posts_on(day)                   # a day with two posts needs two films
        made = []
        for n in ("", "2")[:count]:
            if count > 1 and (jd / f"slug{n}").is_file():      # made by an earlier run of today
                continue
            done = _one_film(settings.load(), jd, day, n, log)
            if done is None:
                break
            made.append(done)
        if not made:
            log("nothing to make: the list of films to make is empty; skipped")
            return 0
        log("DONE " + "; ".join(made))
        return 0
    except (engines.EngineError, ValueError, OSError) as e:
        log(f"FAILED: {str(e)[:300]}")
        return 1
    finally:
        (jd / "finished").write_text(time.strftime("%F %T") + "\n")


# ---- after hahakidstamil's 04:00 job -----------------------------------------------------------------------------------
def followers(day: str | None = None) -> list[str]:
    """Channels whose film is made after the main channel's 04:00 job on `day`, in channel order."""
    wd = WD[dt.date.fromisoformat(day or _today()).weekday()]
    out = []
    for c in registry.channels():
        if c["main"]:
            continue
        with paths.use(registry.folder(c["id"])):
            m = settings.get("making", {})
            if m.get("when") == "after_main" and wd in m.get("days", []):
                out.append(c["id"])
    return out


def start_followers(dry: bool = False) -> list[str]:
    """Start the film job of every follower (they queue on the film lock). Returns log lines for run_daily.sh."""
    lines = []
    for cid in followers():
        unit = f"mmchan-{cid}-film.service"
        if not (Path("/etc/systemd/system") / unit).is_file():
            lines.append(f"{cid}: film after this job is chosen, but its unit is missing (press Apply in its Schedule)")
            continue
        if dry:
            lines.append(f"(dry run) would start {unit}")
            continue
        r = subprocess.run(["systemctl", "start", "--no-block", unit], capture_output=True, text=True, timeout=60)
        if r.returncode:
            lines.append(f"{cid}: could not start {unit}: {(r.stderr or r.stdout).strip()[:160]}")
            continue
        for _ in range(20):                                   # wait until systemd shows it, so the power-off wait sees it running
            st = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", unit], capture_output=True, text=True, timeout=10).stdout.strip()
            if st in ("activating", "active"):
                break
            time.sleep(0.5)
        lines.append(f"started the film of channel {cid} ({unit})")
    return lines


# ---- every channel's times, for the Schedule pages ------------------------------------------------------------------------
def _days_label(days: list[str]) -> str:
    days = [d for d in WD if d in days]
    return "every day" if len(days) == 7 else "no day" if not days else ", ".join(d.capitalize() for d in days)


def overview_all() -> list[dict]:
    """Each channel's film and post times, with a note where two of them would start at the same time (they run one after the other)."""
    rows, main_film = [], "04:00"
    for c in registry.channels():
        with paths.use(None if c["main"] else registry.folder(c["id"])):
            s = settings.load()
            sc = s["schedule"]
            second = [] if c["main"] else schedule.two_post_days()
            if c["main"]:
                main_film = sc["film_time"]
                two = [d for d in WD if sc["films_per_day"].get(d) == 2]
                film = {"kind": "time", "time": sc["film_time"], "days": list(WD), "label": f"{sc['film_time']} every day" + (f" (2 films on {_days_label(two)})" if two else "")}
                posts = [{"time": sc["evening_time"], "days": list(WD), "label": f"{sc['evening_time']} every day"}]
                if two:
                    posts.append({"time": sc["noon_time"], "days": two, "label": f"{sc['noon_time']} on {_days_label(two)}"})
            else:
                m = s["making"]
                film = ({"kind": "off", "time": "", "days": [], "label": "off"} if m["when"] == "off" else
                        {"kind": "after_main", "time": "", "days": m["days"], "label": f"after hahakidstamil's film, {_days_label(m['days'])}"} if m["when"] == "after_main" else
                        {"kind": "time", "time": m["time"], "days": m["days"], "label": f"{m['time']} {_days_label(m['days'])}"})
                pd = sc.get("post_days", [])
                posts = [{"time": sc["evening_time"], "days": pd, "label": f"{sc['evening_time']} {_days_label(pd)}"}] if pd else []
                if second:
                    posts.append({"time": sc["noon_time"], "days": second, "label": f"{sc['noon_time']} on {_days_label(second)}"})
            rows.append({"id": c["id"], "name": c["name"], "main": c["main"], "film": film, "posts": posts, "notes": []})
    after = [r for r in rows if r["film"]["kind"] == "after_main"]
    for i, r in enumerate(after):
        r["notes"].append(f"film starts when hahakidstamil's {main_film} job is done" + (f", after {', '.join(x['name'] for x in after[:i])}" if i else ""))
    for i, a in enumerate(rows):
        for b in rows[:i]:
            fa, fb = a["film"], b["film"]
            if fa["kind"] == fb["kind"] == "time" and fa["time"] == fb["time"] and set(fa["days"]) & set(fb["days"]):
                a["notes"].append(f"film at the same time as {b['name']}: one waits until the other is done")
            for pa in a["posts"]:
                if any(pa["time"] == pb["time"] and set(pa["days"]) & set(pb["days"]) for pb in b["posts"]):
                    a["notes"].append(f"post at {pa['time']}, the same time as {b['name']}: it posts right after it")
    return rows
