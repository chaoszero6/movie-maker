"""REST API of the Channel tab (/api/channel/*): a channel's status, settings, queue or films, schedule, posting, analytics, cleanup.

Every call works on one channel: ?channel=<id>, without it the main channel (hahakidstamil). /api/channels lists, adds, renames and archives channels.
The Tamil story writer and the 04:00 film job exist for the main channel only.
All logic lives in the `channel` package; this file only maps HTTP to it. Long browser tasks run as background jobs (GET /jobs/<id>).
"""
from __future__ import annotations

import contextvars
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response

from channel import analytics, browser, cleanup, engines, films, ha, heal, jobprog, llm, making, paths, poster, preflight, progress, registry, schedule, screen, settings, signin, status, timers, writer


async def _pick_channel(request: Request) -> None:
    """Point the channel package at the channel this request names. Async on purpose: the choice then reaches the (threaded) endpoint."""
    cid = request.query_params.get("channel") or registry.MAIN
    try:
        paths.set_current(None if cid == registry.MAIN else registry.folder(cid))
    except KeyError:
        raise HTTPException(404, f"there is no channel {cid[:40]}") from None


router = APIRouter(prefix="/api/channel", dependencies=[Depends(_pick_channel)])
list_router = APIRouter(prefix="/api/channels")
RUN_UNIT_DIR = Path("/run/systemd/system")          # transient (tmpfs) drop-ins only
UNITS = {"film": "hahakids-daily-film", "evening": "hahakids-evening-post", "noon": "hahakids-noon-post"}


def _units() -> dict[str, str]:
    """The channel's own jobs. Another channel has its film job (channel/making.py) and its post."""
    return UNITS if paths.is_main() else {"make": timers.film_unit(), "evening": timers.post_unit(), "noon": timers.noon_unit()}


def _main_only() -> None:
    if not paths.is_main():
        raise HTTPException(400, "only the main channel has this")


def _other_only() -> None:
    if paths.is_main():
        raise HTTPException(400, "the main channel takes its films from its story queue")


# ---------------------------------------------------------------------------------------------- the list of channels
@list_router.get("")
def channel_list():
    out = []
    for c in registry.channels(archived=True):
        with paths.use(None if c["main"] else registry.folder(c["id"])):
            out.append({**c, "platforms": {p: settings.platform_state(p) for p in preflight.PLATFORMS}, "series": settings.get("series")})
    return out


@list_router.get("/busy")
def channels_busy():
    """Who is using the posting browser and who is making a film now: {"browser": {"channel", "name", "at"} | null, "film": …}."""
    names = {c["id"]: c["name"] for c in registry.channels(archived=True)}
    out = {}
    for kind in browser.LOCKS:
        h = browser.holder(kind)
        out[kind] = h and {**h, "name": names.get(h["channel"], "")}
    return out


@list_router.get("/schedule")
def channels_schedule():
    """Every channel's film and post times, with notes where two start at the same time (they run one after the other)."""
    return making.overview_all()


@list_router.post("")
def channel_add(body: dict = Body(...)):
    """{"name", "instagram", "youtube" (links, may be empty), "series"}. A bad link stops it before anything is made."""
    links = {"instagram": str(body.get("instagram") or ""), "youtube": str(body.get("youtube") or "")}
    try:
        settings.parse_instagram(links["instagram"]); settings.parse_youtube(links["youtube"])
        c = registry.create(str(body.get("name") or ""), str(body.get("id") or ""))
        with paths.use(registry.folder(c["id"])):
            settings.save({"accounts": {k: {"link": v} for k, v in links.items()}, "series": str(body.get("series") or "")})
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return c


@list_router.patch("/{cid}")
def channel_change(cid: str, body: dict = Body(...)):
    """{"name"} renames, {"archived": true|false} hides or shows the channel. Archiving switches its timer off; no file is deleted."""
    try:
        with paths.use(None if cid == registry.MAIN else registry.folder(cid)):
            if body.get("archived"):
                if cid != registry.MAIN and status.running(own=True):
                    raise ValueError("a post of this channel is running")
                timers.switch_off()
            out = registry.update(cid, name=body.get("name"), archived=body.get("archived"))
            if body.get("archived") is not None:
                out["ha"] = ha.sync_quietly()
            return out
    except KeyError:
        raise HTTPException(404, "no such channel") from None
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e)) from None

# ---------------------------------------------------------------------------------------------- background jobs
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _bg(kind: str, fn, *args, **kw) -> dict:
    cid = registry.current()["id"]
    with _lock:
        for j in _jobs.values():
            if j["kind"] == kind and j["channel"] == cid and j["state"] == "running":
                return j
        jid = uuid.uuid4().hex[:8]
        job = {"id": jid, "kind": kind, "channel": cid, "state": "running", "started": time.strftime("%F %T"), "result": None, "error": None}
        _jobs[jid] = job

    def run():
        jobprog.bind(job)
        try:
            job["result"] = fn(*args, **kw)
            job["state"] = "done"
        except Exception as e:                              # noqa: BLE001
            job["state"], job["error"] = "failed", str(e)[:500]
        job["finished"] = time.strftime("%F %T")
    ctx = contextvars.copy_context()                         # the thread works on the channel of this request
    threading.Thread(target=ctx.run, args=(run,), daemon=True, name=f"channel-{kind}").start()
    return job


def _view(j: dict) -> dict:
    """The job plus what the page needs to show progress: elapsed time and, for a browser task, where it is (queued / running / finished)."""
    v = dict(j)
    v["steps"] = [dict(s) for s in j.get("steps", [])]
    t0 = time.mktime(time.strptime(j["started"], "%Y-%m-%d %H:%M:%S"))
    v["elapsed_s"] = int((time.mktime(time.strptime(j["finished"], "%Y-%m-%d %H:%M:%S")) if j.get("finished") else time.time()) - t0)
    if j.get("task") and j["state"] == "running":
        v["browser"] = screen.task_phase(j["task"], j.get("mode", ""))
    return v


_TASK_KINDS = (("metrics_", "analytics", "Reading the Instagram and YouTube numbers"), ("preflight_", "preflight", "Checking the accounts"),
               ("detect_", "detect", "Looking at the signed-in accounts"), ("poster_test_", "poster-test", "Testing the browser"))


def _task_channel(name: str) -> tuple[str, str]:
    """(channel id, data folder) a browser task belongs to: of the host process that runs it, else of whoever has the browser."""
    try:
        ps = subprocess.run(["pgrep", "-fa", r"chrome_run\.sh|dsh --profile"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        ps = ""
    for ln in ps.splitlines():
        if name in ln and "pgrep" not in ln:
            folder = Path(status._channel_of(ln.split(" ", 1)[0]))
            with paths.use(folder):
                return registry.current()["id"], str(folder)
    cid = (browser.holder("browser") or {}).get("channel") or browser.last_owner() or registry.MAIN
    try:
        return cid, str(registry.folder(cid))
    except KeyError:
        return registry.MAIN, str(paths.MAIN_DATA)


def _orphans() -> list[dict]:
    """Browser tasks that are running in the container but belong to no job of this server process (for example the dashboard was restarted
    while Sync numbers was running). They are shown like jobs so progress is still visible; their result is not saved by the page."""
    owned = {j.get("task") for j in _jobs.values() if j["state"] == "running"}
    out = []
    for ln in screen._container_ps().splitlines():
        for pre, kind, label in _TASK_KINDS:
            m = re.search(rf"\b({pre}[A-Za-z0-9_.-]+)", ln)
            if m and m.group(1) not in owned and "pgrep" not in ln:
                name = m.group(1)
                cid, folder = _task_channel(name)
                if cid != registry.current()["id"]:
                    break
                if any("post_evening" in r for r in status.running(own=True)):     # that run's own card shows it
                    break
                md = paths.WORKSPACE / f"{name}.md"
                t0 = md.stat().st_mtime if md.is_file() else time.time()
                out.append({"id": f"task:{name}", "kind": kind, "state": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)), "result": None, "error": None,
                            "task": name, "mode": "x" if "xcontrol_run" in ln else "ext", "orphan": True,
                            "steps": [{"key": "browser", "label": "Browser task", "state": "running", "note": f"{label}: started from an earlier page session, still running", "at": time.strftime("%H:%M:%S", time.localtime(t0))}]})
                break
    return out


@router.get("/jobs")
def jobs():
    cid = registry.current()["id"]
    mine = [j for j in _jobs.values() if j["channel"] == cid]
    return [_view(j) for j in sorted(mine, key=lambda j: j["started"], reverse=True)[:20]] + [_view(o) for o in _orphans()]


@router.get("/jobs/{jid}")
def job(jid: str):
    if jid.startswith("task:"):
        o = next((x for x in _orphans() if x["id"] == jid), None)
        if o:
            return _view(o)
        return {"id": jid, "kind": "task", "state": "done", "started": time.strftime("%Y-%m-%d %H:%M:%S"), "steps": [], "result": None, "elapsed_s": 0, "orphan": True,
                "note": "the browser task ended; its report is in the workspace"}
    if jid not in _jobs:
        raise HTTPException(404, "no such job")
    return _view(_jobs[jid])


def _bad(e: Exception, code: int = 400):
    raise HTTPException(code, str(e))


# ---------------------------------------------------------------------------------------------- overview, settings
@router.get("/signins")
def signins():
    return signin.status()


@router.get("/overview")
def overview():
    o = status.overview()
    o["channel"] = {**registry.current(), "platforms": {p: settings.platform_state(p) for p in preflight.PLATFORMS}}
    if not paths.is_main():
        o["films"] = films.films()
    o["preflight"] = preflight.latest()
    o["writers"] = writer.list_requests(5)
    o["settings"] = {k: settings.get(k) for k in ("engine", "paused", "schedule", "platforms", "making")}
    o["ha_enabled"] = settings.get("ha.enabled")
    return o


@router.get("/settings")
def get_settings():
    s = settings.load()
    return {"settings": s, "secrets": settings.secrets_masked(), "problems": settings.validate(s), "backends": list(settings.BACKENDS),
            "roles": list(settings.ROLES), "claude_only": settings.CLAUDE_ONLY, "poster_backends": list(settings.POSTER_BACKENDS), "novnc": preflight.NOVNC, "ha_guide": _read(paths.REPO / "docs" / "channel" / "runbook" / "home-assistant.md")}


@router.get("/offline-status")
def offline_status():
    from channel import offline
    return offline.status()


@router.put("/settings")
def put_settings(body: dict = Body(...)):
    try:
        return {"settings": settings.save(body)}
    except ValueError as e:
        _bad(e)


@router.put("/secrets")
def put_secret(body: dict = Body(...)):
    try:
        for k, v in body.items():
            settings.set_secret(k, str(v))
    except ValueError as e:
        _bad(e)
    return settings.secrets_masked()


@router.get("/llm/models")
def llm_models(backend: str, endpoint: str | None = None):
    try:
        return {"models": llm.models(backend, endpoint)}
    except llm.LLMError as e:
        _bad(e, 502)


@router.post("/llm/test")
def llm_test(body: dict = Body(...)):
    return _bg("llm-test-" + str(body.get("role")), llm.test, str(body.get("role")))


@router.post("/poster/test")
def poster_test(body: dict = Body(default={})):
    """A read-only browser task with the chosen poster (Claude or dsh): open YouTube Studio and report who is signed in."""
    mode = body.get("mode")
    if mode not in (None, "ext", "x", "dsh"):
        _bad(ValueError("mode must be ext, x or dsh"))
    if status.running():
        _bad(ValueError("a post or render is running: " + status.running()[0][:80]), 409)
    return _bg("poster-test", poster.test, mode)


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


# ---------------------------------------------------------------------------------------------- live status, pause, stop, run
@router.get("/tail")
def tail(job: str, since: int = 0):
    try:
        return status.tail(job, since)
    except ValueError as e:
        _bad(e)


@router.post("/pause")
def pause(body: dict = Body(...)):
    j = body.get("job")
    if j not in _units():
        _bad(ValueError("job must be one of: " + ", ".join(_units())))
    settings.save({"paused": {j: bool(body.get("paused"))}})
    return {"paused": settings.get("paused")}


def _unit_active(unit: str) -> bool:
    return subprocess.run(["systemctl", "is-active", "--quiet", f"{unit}.service"]).returncode == 0


def _unit_running(unit: str) -> bool:
    """A oneshot job is 'activating' for as long as it runs, which `is-active` does not count as active."""
    r = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", f"{unit}.service"], capture_output=True, text=True)
    return (r.stdout or "").strip() in ("active", "activating", "reloading", "deactivating")


def _gpu_lock_held() -> bool:
    f = paths.REPO / "data" / "gpu.lock"
    if not f.exists():
        return False
    fd = os.open(f, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


@router.post("/stop")
def stop(body: dict = Body(...)):
    j = body.get("job")
    if j not in _units():
        _bad(ValueError("job must be one of: " + ", ".join(_units())))
    today = time.strftime("%Y-%m-%d")
    day = status.day(today)
    slots = [s for s in (("film", "film2") if j == "film" else (j,)) if (day.get(s) or {}).get("state") == "running"] if _unit_running(_units()[j]) or not paths.is_main() else []
    cancelled = None
    entry = _read(paths.DAILY / time.strftime("%Y-%m-%d") / "queue_entry").strip()
    pid = _read(paths.QUEUE / entry / "project_id").strip() if entry else ""
    if j == "make":
        pid = _read(making.job_dir(today) / "project_id").strip()
    if j in ("film", "make") and pid:
        try:
            engines._api("POST", f"/api/projects/{pid}/cancel", {})
            cancelled = pid
        except engines.EngineError:
            pass
    names = [f"{_units()[j]}.service"] if paths.is_main() or j == "make" else [f"{_units()[j]}.service", f"{status.unit_prefix()}repost-{today}-{j}.service"]
    names = names if paths.is_main() else [n for n in names if _unit_running(n.removesuffix(".service"))]
    if not names:
        _bad(ValueError("nothing is running"), 409)
    r = subprocess.run(["systemctl", "stop", *names], capture_output=True, text=True, timeout=120)
    if r.returncode == 0:
        for s in slots:
            if status.day(today)[s]["state"] == "running":       # it may have finished by itself meanwhile
                status.mark_stopped(today, s)
    with open(paths.HANDOFF if paths.is_main() else paths.DATA / "notes.md", "a", encoding="utf-8") as fh:
        fh.write(f"- {time.strftime('%F %H:%M')} (dashboard, owner): stopped {', '.join(names)}\n")
    return {"stopped": r.returncode == 0, "detail": r.stderr.strip()[:200], "project_cancelled": cancelled}


@router.post("/run")
def run_now(body: dict = Body(...)):
    j = body.get("job")
    if not paths.is_main() and j != "make":                   # another channel posts with /films/post
        _bad(ValueError("another channel posts with Films → Post now"))
    if j not in _units():
        _bad(ValueError("job must be one of: " + ", ".join(_units())))
    unit = _units()[j]
    if j == "make" and not (timers.UNIT_DIR / f"{unit}.service").is_file():
        _bad(ValueError("switch film making on in Schedule and press Apply first"), 409)
    if _unit_active(unit):
        _bad(ValueError(f"{unit} is already running"), 409)
    # Only this channel's own jobs refuse it: behind another channel a post waits for the browser and a film for the film lock.
    busy = status.running(own=True) if j != "make" else []
    if busy:
        _bad(ValueError("a render or post of this channel is running: " + busy[0][:80]), 409)
    if j == "film" and _gpu_lock_held() and not browser.holder("film"):
        _bad(ValueError("the GPU is busy (data/gpu.lock is held by another render)"), 409)
    today = paths.DAILY / time.strftime("%Y-%m-%d")
    guard = {"film": today / "started", "evening": today / "evening" / "started", "noon": today / "noon" / "started", "make": today / "make" / "started"}[j]
    if guard.exists() and not (j == "make" and (today / "make" / "finished").exists()):      # a finished film job may run again: it carries on with that day's project
        _bad(ValueError(f"today's {j} run already started ({guard.relative_to(paths.DATA)}); rename that file to run it again"), 409)
    d = RUN_UNIT_DIR / f"{unit}.service.d"
    d.mkdir(parents=True, exist_ok=True)
    (d / "force.conf").write_text("[Service]\nEnvironment=FORCE_RUN=1\n" + ("ExecStart=\nExecStart=/usr/bin/python3 -m channel make-film --force\n" if j == "make" else ""))
    try:
        subprocess.run(["systemctl", "daemon-reload"], check=True, timeout=60)
        subprocess.run(["systemctl", "start", "--no-block", f"{unit}.service"], check=True, timeout=60)
        for _ in range(20):                                  # the process has its environment once the unit is active
            if _unit_active(unit):
                break
            time.sleep(0.5)
    finally:
        (d / "force.conf").unlink(missing_ok=True)           # a transient file of ours: later timer runs must not be forced
        subprocess.run(["systemctl", "daemon-reload"], timeout=60)
    return {"started": unit, "day": time.strftime("%Y-%m-%d"), "slot": j}


# ---------------------------------------------------------------------------------------------- films of a channel other than the main one
@router.get("/films")
def films_list():
    _other_only()
    return {"films": films.films(), "available": films.available(), "today": time.strftime("%Y-%m-%d"), "today_film": films.day_film(time.strftime("%Y-%m-%d")),
            "today_slot": films.free_slot(time.strftime("%Y-%m-%d")), "today_posts": schedule.posts_on(time.strftime("%Y-%m-%d")),
            "series": settings.get("series"), "schedule": settings.get("schedule"), "platforms": {p: settings.platform_state(p) for p in preflight.PLATFORMS}}


@router.post("/films")
def films_add(body: dict = Body(...)):
    try:
        return films.add(str(body.get("project") or ""), body.get("kit") or {})
    except ValueError as e:
        _bad(e)


@router.put("/films/{slug}/kit")
def films_kit(slug: str, body: dict = Body(...)):
    try:
        return films.save_kit(slug, body)
    except ValueError as e:
        _bad(e)


@router.post("/films/post")
def films_post(body: dict = Body(...)):
    """Post a waiting film now, or at {"at": "YYYY-MM-DD HH:MM"}. It becomes the film of that day."""
    _other_only()
    if "on" not in (settings.platform_state("instagram"), settings.platform_state("youtube")):
        _bad(ValueError("set the Instagram or YouTube link first (Settings)"))
    at = str(body.get("at") or "")
    day = at[:10] if at else time.strftime("%Y-%m-%d")
    try:
        if at and time.mktime(time.strptime(at, "%Y-%m-%d %H:%M")) < time.time() + 60:
            raise ValueError("pick a time in the future")
        if not at and status.running(own=True):
            raise ValueError("a post of this channel is already running")
        slot = films.free_slot(day)
        if not slot:
            raise ValueError(f"{day} already has its {'two films' if schedule.posts_on(day) == 2 else 'film'}")
        films.assign(day, str(body.get("entry") or ""), slot)
        r = timers.schedule_repost(day, slot, at) if at else timers.retry_now(day, slot)
    except (ValueError, RuntimeError) as e:
        _bad(e)
    return {**r, "day": day, "slot": slot, **({"ha": ha.sync_quietly()} if at else {})}


# ---------------------------------------------------------------------------------------------- stories: queue, schedule, writer
def _entry(name: str) -> Path:
    e = paths.QUEUE / name
    if "/" in name or not e.is_dir():
        raise HTTPException(404, "no such queue entry")
    return e


@router.get("/schedule")
def get_schedule():
    q = status.queue()
    waiting = [e["entry"] for e in q if e["state"] == "waiting"]
    sched = schedule.load()
    return {"schedule": sched, "queue": q, "predict": schedule.predict([e for e in waiting if e not in sched["hold"] or True], 21),
            "writers": writer.list_requests(8), "engine_default": settings.get("engine.default")}


@router.put("/schedule/pin")
def pin(body: dict = Body(...)):
    try:
        return schedule.set_pin(str(body["date"]), int(body["slot"]), body.get("entry") or None)
    except (ValueError, KeyError) as e:
        _bad(e)


@router.put("/schedule/order")
def order(body: dict = Body(...)):
    return schedule.set_order([str(x) for x in body.get("order", [])])


@router.post("/schedule/hold")
def hold(body: dict = Body(...)):
    _entry(str(body.get("entry")))
    return schedule.set_hold(str(body["entry"]), bool(body.get("held")))


@router.get("/queue/{name}")
def queue_detail(name: str):
    e = _entry(name)
    slug = name.split("-", 1)[1]
    st = paths.STORIES / slug
    return {"entry": name, "slug": slug, "files": sorted(p.name for p in e.iterdir()),
            "story": _read(st / "story.txt")[:20000], "youtube_md": _read(st / "youtube.md") or _read(e / "youtube.md"),
            "tamil_check": _read(e / "tamil_check.md")[:20000], "mm_json": _read(e / "mm.json"), "film_py": _read(e / "film.py")[:30000],
            "state": _read(e / "state"), "built": (st / "movie.json").is_file()}


@router.post("/queue/{name}/build")
def queue_build(name: str):
    _main_only()
    e = _entry(name)
    if not (e / "film.py").is_file():
        _bad(ValueError("this entry has no film.py"))
    rc, out = writer._run([sys.executable, "film.py"], e, timeout=600)
    return {"ok": rc == 0, "output": out}


@router.post("/queue/{name}/checks")
def queue_checks(name: str):
    _main_only()
    ok, out = writer.check_entry(_entry(name))
    return {"ok": ok, "output": out}


@router.post("/queue/{name}/approve")
def queue_approve(name: str):
    _main_only()
    e = _entry(name)
    ok, out = writer.check_entry(e)
    if not ok:
        raise HTTPException(409, "the checks do not pass, so it is not marked ready:\n" + out)
    (e / "ready").write_text(time.strftime("%F %T") + " approved in the Channel tab\n", encoding="utf-8")
    return {"ok": True, "output": out}


@router.post("/queue/{name}/reject")
def queue_reject(name: str, body: dict = Body(...)):
    _entry(name)
    why = str(body.get("reason", "")).strip()
    if not why:
        _bad(ValueError("give a reason"))
    status._queue_mod().note(name, "rejected", why)
    return {"ok": True}


@router.post("/writer/start")
def writer_start(body: dict = Body(...)):
    _main_only()
    try:
        return writer.start(kind="hint", engine=body.get("engine"), hint=str(body.get("hint", "")), count=int(body.get("count", 1)), auto_ready=False)
    except ValueError as e:
        _bad(e)


@router.get("/writer")
def writer_list():
    return writer.list_requests(12)


# ---------------------------------------------------------------------------------------------- schedule settings, HA, repost
@router.post("/timers/preview")
def timers_preview(body: dict = Body(default={})):
    s = settings.load()
    if body.get("schedule"):
        s = settings.deep_merge(s, {"schedule": body["schedule"]})
    return {"diff": timers.diff(), "ha": {"enabled": s["ha"]["enabled"]}, "problems": settings.validate(s)}


@router.post("/timers/apply")
def timers_apply():
    """Rewrite this channel's timers, then make Home Assistant match every channel's schedule."""
    try:
        res = timers.apply()
    except RuntimeError as e:
        _bad(e, 500)
    return {"timers": res, "ha": ha.sync_quietly()}


@router.get("/ha/schedule")
def ha_schedule():
    """What Home Assistant should hold now: every job's switch-on time and switch-off URL."""
    cfg = ha.config()
    return {"enabled": cfg["enabled"], "host": cfg["host"], "jobs": ha.plan()}


@router.post("/ha/refresh")
def ha_refresh():
    try:
        return ha.sync()
    except ha.HAError as e:
        _bad(e, 502)


@router.post("/ha/test")
def ha_test():
    try:
        return ha.test()
    except ha.HAError as e:
        _bad(e, 502)


@router.post("/repost")
def repost(body: dict = Body(...)):
    try:
        r = timers.schedule_repost(str(body["day"]), str(body["slot"]), str(body["at"]))
    except (ValueError, KeyError, RuntimeError) as e:
        _bad(e)
    r.update(day=str(body["day"]), slot=str(body["slot"]), ha=ha.sync_quietly())
    return r


@router.post("/retry")
def retry(body: dict = Body(...)):
    busy = status.running(own=True)                          # another channel's post just waits for the browser
    if busy:
        _bad(ValueError("something is running: " + busy[0][:80]), 409)
    try:
        return timers.retry_now(str(body["day"]), str(body["slot"]))
    except (ValueError, KeyError, RuntimeError) as e:
        _bad(e)


# ---------------------------------------------------------------------------------------------- live progress of a run
@router.get("/live")
def live_runs():
    """Every run going now (or finished in the last 10 min), with its steps; else the newest finished one."""
    return progress.active()


@router.get("/live/{day}/{slot}")
def live_run(day: str, slot: str):
    if slot not in ("film", "film2", "evening", "noon", "make") or not re.match(r"^\d{4}-\d\d-\d\d$", day):
        raise HTTPException(404, "no such run")
    return progress.live(day, slot)


# ---------------------------------------------------------------------------------------------- posting: accounts, preflight, heal, screen
@router.get("/posting")
def posting(n: int = 7):
    out = []
    for d in status.days(n):
        for slot in ("evening", "noon"):
            j = d.get(slot)
            if not j or j["state"] in ("pending",) and slot == "noon" and not d.get("film2"):
                continue
            hl = paths.DAILY / d["date"] / slot / "heal.jsonl"
            heals = [json.loads(x) for x in _read(hl).splitlines() if x.strip()] if hl.is_file() else []
            out.append({"date": d["date"], "slot": slot, **j, "heal": heals, "posted": status.posted().get(j["slug"], {}) if j.get("slug") else {}})
    return {"runs": out, "preflight": preflight.latest(), "accounts": settings.get("accounts"), "platforms": {p: settings.platform_state(p) for p in preflight.PLATFORMS}, "novnc": preflight.NOVNC, "detected": preflight.detected(), "disk": status.disk()}


@router.post("/preflight")
def preflight_now(body: dict = Body(default={})):
    plats = tuple(p for p in body.get("platforms", preflight.PLATFORMS) if p in preflight.PLATFORMS)
    return _bg("preflight", preflight.check, plats, True)


@router.post("/accounts/detect")
def accounts_detect():
    return _bg("detect", preflight.detect)


@router.get("/heal-shot")
def heal_shot(path: str):
    """A screenshot the healer took (daily/<date>/<slot>/heal/*.jpg), nothing else."""
    f = (paths.DATA / path).resolve()
    if not (f.is_file() and f.suffix == ".jpg" and f.parent.name == "heal" and paths.DAILY.resolve() in f.parents):
        raise HTTPException(404, "no such screenshot")
    return FileResponse(f)


@router.get("/screen.jpg")
def screen_jpg():
    try:
        jpg = screen.shot()
        return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Picture-Age": str(int(screen.age()))})
    except RuntimeError as e:
        _bad(e, 502)


@router.get("/screen/info")
def screen_info():
    return screen.info()


# ---------------------------------------------------------------------------------------------- analytics
@router.get("/analytics")
def analytics_get():
    lat = analytics.latest()
    rows = []
    for slug, d in lat.items():
        ig, yt = d.get("ig") or {}, d.get("yt") or {}
        v, vw = ig.get("views"), ig.get("viewers")
        rows.append({"slug": slug, "ig": ig, "yt": yt, "views_per_viewer": round(v / vw, 2) if v and vw else None})
    return {"rows": sorted(rows, key=lambda r: (r["ig"].get("views") or 0), reverse=True), "experiments": analytics.experiments(), "ideas": analytics.ideas(),
            "history": [{"slug": h["slug"], "platform": h["platform"], "views": h.get("views"), "read_at": h.get("read_at")} for h in analytics.history()][-400:],
            "due": [e["id"] for e in analytics.due()]}


@router.post("/analytics/sync")
def analytics_sync(body: dict = Body(default={})):
    return _bg("analytics", analytics.sync, body.get("scope", "recent"))


@router.post("/ideas/propose")
def ideas_propose(body: dict = Body(default={})):
    return _bg("ideas", analytics.propose, int(body.get("n", 5)))


@router.post("/ideas/{iid}/draft")
def idea_draft(iid: str, body: dict = Body(default={})):
    _main_only()
    it = next((i for i in analytics.ideas() if i["id"] == iid), None)
    if not it:
        raise HTTPException(404, "no such idea")
    r = writer.start(kind="idea", engine=body.get("engine") or it.get("engine"), hint=it.get("hint", ""), count=1, auto_ready=False, idea=it)
    analytics.set_idea(iid, status="drafting", writer=r["id"])
    return r


@router.post("/ideas/{iid}/dismiss")
def idea_dismiss(iid: str):
    try:
        return analytics.set_idea(iid, status="dismissed")
    except KeyError:
        raise HTTPException(404, "no such idea")


@router.post("/experiments/judge")
def experiments_judge():
    def go():
        return [analytics.judge(e) for e in analytics.due()]
    return _bg("judge", go)


# ---------------------------------------------------------------------------------------------- branding
@router.post("/branding/preview")
def branding_preview(body: dict = Body(...)):
    from channel import branding
    try:
        return _bg("branding", branding.preview, str(body["slug"]), body.get("branding") or {})
    except (KeyError, ValueError) as e:
        _bad(e)


@router.get("/video/{slug}")
def film_video(slug: str, clip: int = Query(0, ge=0, le=99)):
    """The finished film (or one clip of it) for the in-page player. Range requests work, so it can be scrubbed."""
    if Path(slug).name != slug or slug.startswith("."):
        raise HTTPException(404, "no such film")
    d = paths.STORIES / slug / "clips"
    f = d / (f"clip_{clip:03d}.mp4" if clip else "film.mp4")
    if not f.is_file():
        raise HTTPException(404, "that film is not rendered yet" if not clip else "no such clip")
    return FileResponse(f, media_type="video/mp4", headers={"Cache-Control": "no-cache"})


@router.get("/frame/{slug}")
def film_frame(slug: str, n: int = Query(..., ge=1, le=99), w: int = Query(360, ge=64, le=1080)):
    """The last frame of clip n: what the render has reached (shown as the progress preview)."""
    if Path(slug).name != slug or slug.startswith("."):
        raise HTTPException(404, "no such film")
    f = paths.STORIES / slug / "frames" / f"clip_{n:03d}_last.png"
    if not f.is_file():
        raise HTTPException(404, "no such frame")
    try:  # a small JPEG: the full 1080x1920 PNG is ~4 MB, far too much for a thumbnail on a phone
        import io
        from PIL import Image
        im = Image.open(f).convert("RGB")
        im.thumbnail((w, w * 2))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
        return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})
    except Exception:
        return FileResponse(f, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.get("/preview/{name}")
def preview_file(name: str):
    f = paths.PREVIEW / Path(name).name
    if not f.is_file():
        raise HTTPException(404, "no such preview")
    return FileResponse(f, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------------------------- cleanup
@router.get("/cleanup")
def cleanup_get():
    return {"scan": cleanup.last_scan(), "disk": status.disk()}


@router.post("/cleanup/scan")
def cleanup_scan():
    return _bg("cleanup-scan", cleanup.scan)


@router.post("/cleanup/delete")
def cleanup_delete(body: dict = Body(...)):
    sel, conf = [str(p) for p in body.get("paths", [])], str(body.get("confirm", ""))
    if not sel:
        _bad(ValueError("nothing selected"))
    if conf != f"DELETE {len(sel)} files":                  # refuse at once; the slow part (a fresh scan, ~20 s) runs as a background job
        _bad(ValueError(f'type exactly "DELETE {len(sel)} files" to confirm'))
    return _bg("cleanup-delete", cleanup.delete, sel, conf)
