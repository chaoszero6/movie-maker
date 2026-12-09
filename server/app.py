"""Dashboard: REST + Server-Sent Events, serves static/, runs the one GPU worker.

    python -m moviemaker serve          (host/port/token from Settings → Dashboard)
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from moviemaker import agent, config, poses, rating, resources, sound, workflows
from moviemaker import series as SR
from moviemaker import guides as G
from moviemaker.comfy import Comfy
from moviemaker.gpu import Manager
from moviemaker.llm import LLMError, client
from moviemaker.planner import clean_required
from moviemaker.project import Project, film_filename, list_projects, new_project, unique_path
from moviemaker.reviewer import Op
from moviemaker.schema import QMA_DISTANCES, QMA_ELEVATIONS, QMA_VIEWS, Plan, SeriesBible, bible_problems, continuity_problems, plan_problems

STATIC = Path(__file__).parent / "static"
OBJECT_INFO_CACHE = config.DATA / "object_info.json"
MODELS_DIR = Path("/opt/comfyui/models")


# ============================================================================================= events
class Bus:
    def __init__(self):
        self.subs: list[tuple[asyncio.Queue, Optional[str]]] = []
        self.loop: asyncio.AbstractEventLoop | None = None
        self.latest_preview: dict[str, dict] = {}
        self.latest_job: dict[str, dict] = {}
        self._last_sent: dict[str, float] = {}
        self.lock = threading.Lock()

    def emit(self, project: str, kind: str, data: dict) -> None:
        if kind == "preview":
            with self.lock:
                self.latest_preview[project] = data
                now = time.time()
                if now - self._last_sent.get(project, 0) < 0.25:
                    return
                self._last_sent[project] = now
        elif kind in ("job", "progress"):
            if data.get("job") is None:
                self.latest_job.pop(project, None)
                self.latest_preview.pop(project, None)
            else:
                self.latest_job[project] = data["job"]
        msg = {"project": project, "kind": kind, "data": data}
        if self.loop:
            self.loop.call_soon_threadsafe(self._fanout, msg)

    def _fanout(self, msg: dict) -> None:
        for q, only in list(self.subs):
            if only and only != msg["project"] and msg["kind"] not in ("state", "job"):
                continue
            if q.qsize() > 200:            # a slow browser: drop previews first
                if msg["kind"] == "preview":
                    continue
            q.put_nowait(msg)


bus = Bus()
worker = agent.Worker(bus.emit)


@asynccontextmanager
async def _lifespan(_app):
    bus.loop = asyncio.get_running_loop()
    agent.recover_interrupted()
    yield


app = FastAPI(title="Movie Maker", lifespan=_lifespan)


# ============================================================================================== auth
@app.middleware("http")
async def _auth(request: Request, call_next):
    token = config.load()["dashboard"].get("token")
    if token and request.url.path.startswith("/api/"):
        given = (request.headers.get("x-token") or request.query_params.get("token")
                 or request.cookies.get("mm_token"))
        if given != token:
            return JSONResponse({"detail": "token required"}, status_code=401)
    return await call_next(request)


# ============================================================================================ helpers
def _project(pid: str) -> Project:
    try:
        p = Project(pid)
    except ValueError:
        raise HTTPException(404, "no such project")
    if not p.exists():
        raise HTTPException(404, "no such project")
    return p


def _view(p: Project) -> dict:
    d = p.load()
    if d.get("kind") == "series":
        return _series_view(p, d)
    plan = p.plan()
    s = config.load()
    try:
        imp = agent.impact(d, plan, s, p.dir)
    except Exception as e:  # noqa: BLE001 - a broken plan must not break the page
        imp = {"error": str(e)}
    d["story"] = p.story()
    d["plan"] = plan.model_dump(mode="json") if plan else None
    d["continuity_warnings"] = continuity_problems(plan) if plan else []
    d["impact"] = imp
    d["sizes"] = {"pass1": workflows.pass1_size(d["render"]), "final": workflows.final_size(d["render"]),
                  "keyframe": workflows.keyframe_size(d["render"]), "output": workflows.output_size(d["render"])}
    d["queue_position"] = (worker.queue_list().index(p.id) + 1) if p.id in worker.queue_list() else None
    d["job"] = bus.latest_job.get(p.id)
    sp = SR.series_of(d)
    if sp is not None:
        sd = sp.load()
        b = sp.bible()
        d["series_info"] = {"id": sp.id, "title": sd.get("title") or (b.title if b else sp.id),
                            "number": d["series"]["number"],
                            "keys": [f"character:{c.id}" for c in b.characters] + [f"location:{l.id}" for l in b.locations]
                            if b else []}
    return d


def _series_view(p: Project, d: dict) -> dict:
    b = p.bible()
    s = config.load()
    try:
        imp = agent.impact(d, b.as_plan() if b else None, s, p.dir)
    except Exception as e:  # noqa: BLE001
        imp = {"error": str(e)}
    d["bible"] = b.model_dump(mode="json") if b else None
    d["plan"] = None
    d["story"] = ""
    d["impact"] = imp
    d["episode_list"] = SR.summary(p)["episodes"]
    d["sizes"] = {"keyframe": workflows.keyframe_size(d["render"])}
    d["queue_position"] = (worker.queue_list().index(p.id) + 1) if p.id in worker.queue_list() else None
    d["job"] = bus.latest_job.get(p.id)
    return d


def _emit_state(p: Project) -> None:
    bus.emit(p.id, "state", {"state": p.load()["state"]})
    bus.emit(p.id, "project", {})


def _stop_and_wait(p: Project, seconds: float = 90) -> None:
    """Cancel this project's running or queued work (ComfyUI is interrupted) and wait until the worker lets go."""
    worker.stop(p.id, "cancel")
    end = time.time() + seconds
    while time.time() < end:
        cur = worker.current
        if not (cur and cur.p.id == p.id) and p.id not in worker.queue_list():
            return
        time.sleep(0.5)
    raise HTTPException(409, "the running job did not stop in time; try again in a moment")


def _submit(p: Project, until: str | None = None, once: dict | None = None, pin: list | None = None) -> dict:
    worker.submit(agent.Task(project=p.id, until=until, once=once or {}, pin=pin or []))
    return {"ok": True, "queued": worker.queue_list()}


def _object_info(refresh: bool = False) -> dict:
    s = config.load()
    c = Comfy(s["connections"]["comfy_url"])
    if refresh or not OBJECT_INFO_CACHE.is_file():
        if c.alive():
            info = c.object_info(refresh=True)
            config.DATA.mkdir(parents=True, exist_ok=True)
            OBJECT_INFO_CACHE.write_text(json.dumps(info))
            return info
    if OBJECT_INFO_CACHE.is_file():
        return json.loads(OBJECT_INFO_CACHE.read_text())
    return {}


def _opts(info: dict, node: str, field: str) -> list:
    spec = info.get(node, {}).get("input", {})
    for sect in ("required", "optional"):
        v = spec.get(sect, {}).get(field)
        if v:
            if isinstance(v[0], list):
                return v[0]
            if v[0] == "COMBO":
                return v[1].get("options", [])
    return []


def _scan(sub: str) -> list[str]:
    root = MODELS_DIR / sub
    if not root.is_dir():
        return []
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.suffix in (".safetensors", ".gguf", ".pt",
                                                                                    ".pth", ".ckpt"))


# ============================================================================================ events
@app.get("/api/events")
async def events(request: Request, project: Optional[str] = None):
    q: asyncio.Queue = asyncio.Queue()
    entry = (q, project)
    bus.subs.append(entry)

    async def gen():
        try:
            if project and project in bus.latest_job:
                yield f"data: {json.dumps({'project': project, 'kind': 'job', 'data': {'job': bus.latest_job[project]}})}\n\n"
            if project and project in bus.latest_preview:
                yield f"data: {json.dumps({'project': project, 'kind': 'preview', 'data': bus.latest_preview[project]})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            bus.subs.remove(entry)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ============================================================================================ status
@app.get("/api/status")
def status():
    s = config.load()
    cur = worker.current
    return {"manager": Manager(s["connections"]["llm_manager_url"]).status(),
            "queue": worker.queue_list(),
            "current": cur.p.id if cur else None,
            "job": bus.latest_job.get(cur.p.id) if cur else None,
            "resources": resources.snapshot(s)}


@app.get("/api/defaults")
def defaults():
    s = config.load()
    return {"render": s["render"], "models": s["models"], "quality_presets": config.QUALITY_PRESETS,
            "model_presets": s.get("model_presets", {}), "run_mode": s["agent"]["run_mode"],
            "llm": {"planner": s["llm"]["planner"], "reviewer": s["llm"]["reviewer"],
                    "profiles": {k: {"model": v.get("model"), "vision": v.get("vision"), "provider": v.get("provider")}
                                 for k, v in s["llm"]["profiles"].items()}},
            "run_modes": config.RUN_MODES, "paces": list(config.PACES), "clip_modes": config.CLIP_MODES, "sizes": workflows.SIZES}


@app.post("/api/sizes")
def sizes(render: dict = Body(...)):
    r = config.default_render() | render
    from moviemaker.schema import frames_for
    return {"pass1": workflows.pass1_size(r), "final": workflows.final_size(r),
            "keyframe": workflows.keyframe_size(r), "output": workflows.output_size(r),
            "shot_frames": frames_for(float(r.get("shot_length_s", 5))),
            "shot_seconds": round(frames_for(float(r.get("shot_length_s", 5))) / 24, 3)}


# ============================================================================================ projects
@app.get("/api/projects")
def projects():
    out = []
    for d in list_projects():
        film = d.get("film") or {}
        thumb = film.get("poster") or next((st.get("keyframe", {}).get("file") for st in d.get("shots", {}).values()
                                            if st.get("keyframe")), None)
        out.append({"id": d["id"], "kind": d.get("kind", "movie"), "series": d.get("series"),
                    "episode_count": len(SR.episodes(d["id"])) if d.get("kind") == "series" else None,
                    "title": d.get("title") or d["id"], "state": d["state"], "rating": d.get("rating"),
                    "run_mode": d.get("run_mode"), "film": film.get("file"), "thumb": thumb,
                    "updated": d.get("updated"), "orientation": d["render"].get("orientation"),
                    "queue_position": (worker.queue_list().index(d["id"]) + 1) if d["id"] in worker.queue_list()
                    else None})
    return out


@app.post("/api/projects")
def create(body: dict = Body(...)):
    s = config.load()
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "write a story or a hint")
    kind = body.get("input_kind") if body.get("input_kind") in ("story", "hint") else "story"
    is_series = body.get("kind") == "series"
    render = config.default_render() | s["render"] | (body.get("render") or {})
    if is_series and "pace" not in (body.get("render") or {}):
        render["pace"] = "slow"                       # a series has many episodes: unhurried by default
    models = copy.deepcopy(s["models"])
    for k, v in (body.get("models") or {}).items():
        if k in models and isinstance(v, dict):
            models[k] = v
    p = new_project(title=body.get("title", ""), input_kind="premise" if is_series else kind, text=text,
                    notes=body.get("notes", ""), run_mode=body.get("run_mode", ""), render=render, models=models,
                    llm=body.get("llm") or {}, settings=s, kind="series" if is_series else "movie")
    if body.get("must_include"):
        req = clean_required(body["must_include"])
        p.update(lambda d: d.update(must_include=req))
    if body.get("agent"):
        p.update(lambda d: d["agent"].update({k: v for k, v in body["agent"].items() if k in d["agent"]}))
    if body.get("guides"):
        p.update(lambda d: d.update(guides=_clean_guides(body["guides"])))
    if body.get("sound"):
        p.update(lambda d: d["sound"].update(body["sound"]))
    if body.get("previews"):
        p.update(lambda d: d["previews"].update(body["previews"]))
    if body.get("start", True):
        _submit(p)
    return {"id": p.id}


_SERIES_LOCKED_RENDER = SR.LOCKED_RENDER


def _series(pid: str) -> Project:
    p = _project(pid)
    if p.load().get("kind") != "series":
        raise HTTPException(400, "this project is not a series")
    return p


@app.post("/api/projects/{pid}/episodes")
def create_episode(pid: str, body: dict = Body(...)):
    """A new episode of a series. body: {text, input_kind: hint|story, title, notes, run_mode,
    render: {target_length_s, shot_length_s, ...}, start}. The series' settings are copied; the orientation is
    the series'."""
    sp = _series(pid)
    sd = sp.load()
    if sd.get("refused"):
        raise HTTPException(403, sd["refused"])
    if sp.bible() is None:
        raise HTTPException(400, "the series has no bible yet: start the series first")
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "write a story or a hint for the episode")
    p = SR.new_episode(sp, text=text, input_kind=body.get("input_kind") or "hint", title=body.get("title", ""),
                       notes=body.get("notes") or "", run_mode=body.get("run_mode", ""), render=body.get("render"))
    n = p.load()["series"]["number"]
    bus.emit(sp.id, "project", {})
    if body.get("start", True):
        _submit(p)
    return {"id": p.id, "number": n}


@app.put("/api/projects/{pid}/bible")
def put_bible(pid: str, body: dict = Body(...)):
    """Edit a series' bible (style, cast, places). Pictures whose description changed are made again on the next
    run; episodes already past their keyframes keep the pictures they were made with."""
    p = _series(pid)
    try:
        b = SeriesBible.model_validate(body.get("bible"))
    except ValidationError as e:
        raise HTTPException(400, str(e)[:1500])
    probs = bible_problems(b)
    if probs:
        raise HTTPException(400, "; ".join(probs[:8]))
    d = p.load()
    reason = SR.refusal(d, b)
    if reason:
        p.update(lambda x: x.update(refused=reason))
        p.update(lambda x: x["state"].update(status="refused", message=reason))
        _emit_state(p)
        raise HTTPException(403, reason)
    old = p.bible()
    if old:
        gone = [f"character:{c.id}" for c in old.characters if c.id not in {x.id for x in b.characters}] + \
               [f"location:{l.id}" for l in old.locations if l.id not in {x.id for x in b.locations}]
        for key in gone:
            used = SR.used_by_episodes(p.id, key)
            if used:
                raise HTTPException(400, f"{key} is used by {', '.join(used)}: it can't be removed from the series")
    p.write_bible(b)
    value, reasons = rating.rate(b.as_plan(), d["input"]["text"], d.get("notes", ""))
    p.update(lambda x: x.update(rating=value, rating_reasons=reasons))
    p.log("series bible edited")
    _emit_state(p)
    return _view(p)


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return _view(_project(pid))


@app.get("/api/projects/{pid}/events")
def project_events(pid: str, limit: int = 300):
    return _project(pid).events(limit)


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, body: dict = Body(...)):
    p = _project(pid)
    old = p.load()

    def fn(d):
        if "guides" in body:
            d["guides"] = _clean_guides(body["guides"])
        if "sound" in body and isinstance(body["sound"], dict):
            plan_ = p.plan()
            ids = {s.id for _, s in plan_.shots()} if plan_ else set()
            d["sound"] = sound.clean(sound.effective(d) | body["sound"], p.dir, ids)
            if body["sound"].get("music") is not None:      # the music layers replace the old music option
                d["render"]["audio"] = "keep"
        if SR.series_id(d) and isinstance(body.get("render"), dict):     # an episode keeps its series' frame
            body["render"] = {k: v for k, v in body["render"].items() if k not in _SERIES_LOCKED_RENDER}
        for k in ("notes", "run_mode", "render", "models", "previews", "agent", "llm"):
            if k in body:
                if isinstance(d.get(k), dict) and isinstance(body[k], dict):
                    d[k] = d[k] | body[k]
                else:
                    d[k] = body[k]
        if "must_include" in body:
            d["must_include"] = clean_required(body["must_include"])
        if "title" in body:
            d["title"] = body["title"].strip()
    d = p.update(fn)
    if "title" in body and old.get("film_file") and body["title"].strip() != old.get("title"):
        _rename_film(p)
    _emit_state(p)
    return _view(p)


def _busy(pid: str) -> bool:
    cur = worker.current
    return bool((cur and cur.p.id == pid) or pid in worker.queue_list())


@app.post("/api/projects/{pid}/delete")
def delete_project(pid: str, body: dict = Body(default={})):
    """Permanently remove a project's folder: its story, plan, pictures, clips and films. Nothing can be recovered.
    Needs {"confirm": "<the project id>"}. A running or queued project must be cancelled first. A series with
    episodes is deleted only with {"with_episodes": true}, which removes the episodes too."""
    import shutil
    p = _project(pid)
    if body.get("confirm") != pid:
        raise HTTPException(400, f"to delete, send confirm = the project id ({pid!r})")
    d = p.load()
    ids = [pid]
    if d.get("kind") == "series":
        eps = [e["id"] for e in SR.episodes(pid)]
        if eps and not body.get("with_episodes"):
            raise HTTPException(409, f"this series has {len(eps)} episodes ({', '.join(eps[:5])}"
                                     f"{'…' if len(eps) > 5 else ''}); delete them too with with_episodes, or delete them first")
        ids = eps + [pid]
    busy = [i for i in ids if _busy(i)]
    if busy:
        raise HTTPException(409, f"{', '.join(busy)} is running or queued: cancel it first")
    root = config.PROJECTS.resolve()
    freed, gone = 0, []
    for i in ids:
        q = Project(i)
        target = q.dir
        if target.is_symlink() or target.resolve().parent != root or not q.exists():
            raise HTTPException(400, f"{i}: not a project folder under {root}")
        title = (q.load().get("title") or i)
        freed += sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
        shutil.rmtree(target)
        gone.append(i)
        bus.latest_job.pop(i, None)
        config.DATA.mkdir(parents=True, exist_ok=True)
        with open(config.DATA / "deleted_projects.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "id": i, "title": title}, ensure_ascii=False) + "\n")
    return {"ok": True, "deleted": gone, "freed_mb": round(freed / 1e6, 1)}


def _rename_film(p: Project) -> None:
    d = p.load()
    film = d.get("film") or {}
    src = p.dir / film.get("file", "")
    if not film.get("file") or not src.is_file():
        return
    plan = p.plan()
    dst = unique_path(p.dir, film_filename(SR.film_title(d, plan) if plan else d["title"]), ".mp4", keep=src)
    src.rename(dst)
    jpg_src = p.dir / film.get("poster", "") if film.get("poster") else None
    jpg_dst = None
    if jpg_src and jpg_src.is_file():
        jpg_dst = unique_path(p.dir, dst.stem, ".jpg", keep=jpg_src)
        jpg_src.rename(jpg_dst)

    def fn(x):
        x["film"]["file"] = p.rel(dst)
        x["film_file"] = p.rel(dst)
        if jpg_dst:
            x["film"]["poster"] = p.rel(jpg_dst)
        if not x["render"].get("title_card"):
            plan = p.plan()
            if plan:       # the title shows nowhere in the picture: the renamed film stays current
                x["film"]["sig"] = agent.specs(x, plan, config.load(), p.dir)["film"]["sig"]
    p.update(fn)
    p.log(f"film renamed to {dst.name}")


@app.post("/api/projects/{pid}/impact")
def project_impact(pid: str, body: dict = Body(default={})):
    """What a run would redo if these changes were applied (render/models/plan/title)."""
    p = _project(pid)
    d = p.load()
    for k in ("render", "models"):
        if k in body:
            d[k] = d[k] | body[k]
    if "title" in body:
        d["title"] = body["title"]
    plan = p.plan()
    if "plan" in body:
        plan = Plan.model_validate(body["plan"])
    return agent.impact(d, plan, config.load(), p.dir)


def _plan_hash(plan: Plan) -> str:
    return hashlib.sha1(json.dumps(plan.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:12]


@app.get("/api/projects/{pid}/chat")
def chat_history(pid: str):
    return {"items": _project(pid).chat_load()}


@app.post("/api/projects/{pid}/{action}")
def control(pid: str, action: str, body: dict = Body(default={})):
    p = _project(pid)
    if p.load().get("kind") == "series":
        if action == "replan":
            return _restart(p, {"from": "plan"})
        if action in ("approve", "unapprove", "chat", "chat_apply", "chat_discard", "chat_clear"):
            raise HTTPException(400, f"a series has no {action}: edit its bible, or open an episode")
    if action in ("start", "resume"):
        return _submit(p, until=body.get("until"))
    if action in ("pause", "cancel"):
        ok = worker.stop(pid, action)
        if not ok:
            p.update(lambda d: d["state"].update(status="paused" if action == "pause" else "cancelled"))
            _emit_state(p)
        return {"ok": True}
    if action == "approve":
        what = body.get("what")
        if what not in ("plan", "keyframes"):
            raise HTTPException(400, "what: plan | keyframes")
        p.update(lambda d: d["approvals"].update({what: True}))
        p.log(f"{what} approved")
        return _submit(p)
    if action == "unapprove":
        what = body.get("what")
        p.update(lambda d: d["approvals"].update({what: False}))
        return {"ok": True}
    if action == "replan":
        old = p.dir / "plan.json"
        if old.is_file():
            old.rename(p.dir / f"plan.{int(time.time())}.json.old")
        p.update(lambda d: d["approvals"].update(plan=False, keyframes=False))
        p.log("re-planning from the story (the old plan is kept as plan.<time>.json.old)")
        return _submit(p, until="plan" if p.load()["run_mode"] != "autonomous" else None)
    if action == "restart":
        return _restart(p, body)
    if action == "chat":
        msg = (body.get("message") or "").strip()
        if not msg:
            raise HTTPException(400, "empty message")
        try:
            prop = agent.propose(p, msg, config.load(), lambda m: p.log(m))
        except LLMError as e:
            raise HTTPException(502, str(e))
        plan = p.plan()
        new = agent.apply_ops(plan, [Op.model_validate(o) for o in prop["ops"]])
        prop["impact"] = agent.impact(p.load(), new, config.load(), p.dir)
        p.log(f"director chat: {msg} → {prop['summary']}")
        item = {"id": uuid.uuid4().hex[:8], "t": time.time(), "text": msg, "summary": prop["summary"],
                "ops": prop["ops"], "impact": prop["impact"], "plan_hash": _plan_hash(plan), "status": "pending"}
        p.chat_save(p.chat_load() + [item])
        bus.emit(p.id, "chat", {})
        return {**prop, **item}
    if action == "chat_apply":
        if body.get("restart"):
            _stop_and_wait(p)
        plan = p.plan()
        items = p.chat_load()
        item = next((i for i in items if i["id"] == body.get("id")), None) if body.get("id") else None
        if item:
            if item["plan_hash"] != _plan_hash(plan):
                item["status"] = "outdated"
                p.chat_save(items)
                raise HTTPException(409, "the plan changed since this proposal; ask again")
            ops = [Op.model_validate(o) for o in item["ops"]]
        else:
            ops = [Op.model_validate(o) for o in body.get("ops", [])]
        new = agent.apply_ops(plan, ops)
        out = _save_plan(p, new, f"director chat applied {len(ops)} change(s)")
        if item:
            item["status"] = "applied"
            p.chat_save(items)
            bus.emit(p.id, "chat", {})
        if body.get("restart"):
            p.log("director chat: restarting the work with the change")
            _submit(p)
        return out
    if action == "chat_discard":
        items = p.chat_load()
        for i in items:
            if i["id"] == body.get("id") and i["status"] == "pending":
                i["status"] = "discarded"
        p.chat_save(items)
        return {"ok": True}
    if action == "chat_clear":
        f = p.dir / "chat.json"
        if f.is_file():
            f.rename(p.dir / f"chat.{int(time.time())}.json.old")
        return {"ok": True}
    raise HTTPException(404, f"unknown action {action}")


def _restart(p: Project, body: dict) -> dict:
    """Stop the project (interrupting the current job), then make it again from the chosen stage.
    body: {"from": story|plan|refs|keyframes|clips, "new_seeds": true, "keep_uploads": true, "start": true,
           "preview": false}. With preview, only says what would be made again."""
    stage = body.get("from")
    d = p.load()
    stages = ("plan", "refs") if d.get("kind") == "series" else agent.RESTART_STAGES
    if stage not in stages:
        raise HTTPException(400, f"from: {' | '.join(stages)}")
    keep = bool(body.get("keep_uploads", True))
    if d.get("refused"):
        raise HTTPException(403, d["refused"])
    has_plan = (p.bible() if d.get("kind") == "series" else p.plan()) is not None
    if stage != "story" and stage != "plan" and not has_plan:
        raise HTTPException(400, "there is no plan yet: restart from the story or the plan")
    if body.get("preview"):
        return agent.restart_scope(d, stage, keep)
    worker.stop(p.id, "cancel")
    deadline = time.time() + 90
    while worker.current is not None and worker.current.p.id == p.id:
        if time.time() > deadline:
            raise HTTPException(409, "the current job is still stopping; try again in a moment")
        time.sleep(0.5)
    out = agent.restart_from(p, stage, new_seeds=bool(body.get("new_seeds", True)), keep_uploads=keep)
    _emit_state(p)
    if body.get("start", True):
        _submit(p)
    return out | {"project": _view(p)}


# ------------------------------------------------------------------------------------------- story, plan
@app.put("/api/projects/{pid}/story")
def put_story(pid: str, body: dict = Body(...)):
    p = _project(pid)
    p.write_story(body.get("story", ""))
    p.log("story edited")
    _emit_state(p)
    return {"ok": True}


def _save_plan(p: Project, plan: Plan, note: str) -> dict:
    d = p.load()
    sp = SR.series_of(d)
    b = sp.bible() if sp else None
    if b is not None:              # series characters and places are edited in the series bible only
        changed = SR.lock(plan, b)
        if changed:
            p.log("kept the series version of: " + ", ".join(changed) + " (edit them on the series page)")
    probs = plan_problems(plan, d["render"])
    if probs:
        raise HTTPException(400, "; ".join(probs[:8]))
    reason = rating.refusal(plan, p.story(), agent.Runner._notes(d))
    if reason:
        p.update(lambda x: x.update(refused=reason))
        p.update(lambda x: x["state"].update(status="refused", message=reason))
        _emit_state(p)
        raise HTTPException(403, reason)
    if rating.rate(plan, p.story(), agent.Runner._notes(d))[0] != "adult" and G.any_adult(d, plan):
        raise HTTPException(400, "an adult guide is attached, but not every character is an adult with a stated "
                                 "age; take the guide off or fix the cast")
    old = p.plan()
    p.write_plan(plan)
    if old is not None:
        olds = {sh.id: sh for _, sh in old.shots()}

        def unpin(x):
            for _, sh in plan.shots():
                o = olds.get(sh.id)
                st = x["shots"].get(sh.id, {})
                if o is None:
                    continue
                kf_keys = ("keyframe_prompt", "characters", "location_id")
                if any(getattr(o, k) != getattr(sh, k) for k in kf_keys) and st.get("keyframe"):
                    st["keyframe"]["pinned"] = False
                if o.model_dump() != sh.model_dump() and st.get("clip"):
                    st["clip"]["pinned"] = False
        p.update(unpin)
    value, reasons = rating.rate(plan, p.story(), agent.Runner._notes(d))
    p.update(lambda x: x.update(rating=value, rating_reasons=reasons))
    p.log(note)
    _emit_state(p)
    return _view(p)


@app.put("/api/projects/{pid}/plan")
def put_plan(pid: str, body: dict = Body(...)):
    p = _project(pid)
    try:
        plan = Plan.model_validate(body.get("plan"))
    except ValidationError as e:
        raise HTTPException(400, str(e)[:1500])
    return _save_plan(p, plan, "plan edited")


# ----------------------------------------------------------------------------------------- per-asset actions
def _bump(d: dict, target: str) -> None:
    d.setdefault("seed_offsets", {})[target] = d.get("seed_offsets", {}).get(target, 0) + 1


def _once(target: str, stage: str, models: dict | None) -> tuple[dict, list]:
    if not models:
        return {}, []
    return {target: {"models": {stage: models}}}, [target]


def _series_ref_guard(p: Project, key: str) -> None:
    e = (p.load().get("refs") or {}).get(key) or {}
    if e.get("series"):
        raise HTTPException(400, "this picture belongs to the series: change it on the series page")


def _ref_hard(p: Project, key: str) -> str:
    d = p.load()
    plan = p.bible().as_plan() if d.get("kind") == "series" and p.bible() else p.plan()
    if plan is None:
        raise HTTPException(400, "there is no plan yet")
    specs = agent.ref_specs(d, plan, config.load(), p.dir)
    if key not in specs:
        raise HTTPException(404, f"no reference {key}")
    return specs[key]["hard"]


@app.post("/api/projects/{pid}/refs/{key}/regenerate")
def ref_regen(pid: str, key: str, body: dict = Body(default={})):
    p = _project(pid)
    _series_ref_guard(p, key)
    kind = key.split(":", 1)[0]

    def fn(d):
        _bump(d, key)
        if key in d["refs"]:
            d["refs"][key].update(pinned=False, user=False)
            d["refs"][key].pop("from", None)
    p.update(fn)
    once, pin = _once(key, kind, body.get("models"))
    return _submit(p, until="keyframes", once=once, pin=pin)


@app.post("/api/projects/{pid}/shots/{sid}/keyframe/regenerate")
def kf_regen(pid: str, sid: str, body: dict = Body(default={})):
    p = _project(pid)
    if body.get("prompt"):
        plan = p.plan()
        _, sh = plan.shot(sid)
        sh.keyframe_prompt = body["prompt"]
        _save_plan(p, plan, f"keyframe prompt of {sid} edited")
    target = f"keyframe:{sid}"

    def fn(d):
        if body.get("new_seed", True):
            _bump(d, target)
        kf = d["shots"].get(sid, {}).get("keyframe")
        if kf:
            kf.update(pinned=False, user=False)
    p.update(fn)
    once, pin = _once(target, "keyframe", body.get("models"))
    return _submit(p, until="keyframes", once=once, pin=pin)


@app.post("/api/projects/{pid}/shots/{sid}/keyframe/pick")
def kf_pick(pid: str, sid: str, body: dict = Body(...)):
    p = _project(pid)

    def fn(d):
        kf = d["shots"][sid]["keyframe"]
        cands = kf.get("candidates") or [kf["file"]]
        kf["file"] = cands[int(body.get("index", 0))]
        kf["pinned"] = True
    p.update(fn)
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/shots/{sid}/keyframe/approve")
def kf_approve(pid: str, sid: str, body: dict = Body(default={})):
    p = _project(pid)
    p.update(lambda d: d["shots"][sid]["keyframe"].update(pinned=bool(body.get("pinned", True))))
    _emit_state(p)
    return {"ok": True}


async def _save_upload(p: Project, file: UploadFile, folder: str, stem: str) -> Path:
    suffix = Path(file.filename or "x.png").suffix.lower()
    if folder in ("keyframes", "refs") and suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "upload a PNG, JPEG or WebP image")
    data = await file.read()
    out = unique_path(p.dir / folder, f"{stem}-upload", suffix)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    if folder in ("keyframes", "refs") and suffix != ".png":
        from PIL import Image as PILImage
        png = out.with_suffix(".png")
        with PILImage.open(out) as im:
            im.convert("RGB").save(png)
        out = png
    return out


@app.post("/api/projects/{pid}/shots/{sid}/keyframe/upload")
async def kf_upload(pid: str, sid: str, file: UploadFile = File(...)):
    p = _project(pid)
    out = await _save_upload(p, file, "keyframes", sid)
    plan = p.plan()
    hard = agent.specs(p.load(), plan, config.load(), p.dir)["keyframes"][sid]["hard"]
    p.update(lambda d: d["shots"].setdefault(sid, {}).update(keyframe={
        "file": p.rel(out), "candidates": [p.rel(out)], "sig": "user:" + out.name, "hard": hard, "pinned": True,
        "user": True, "review": None, "t": time.time()}))
    p.log(f"keyframe {sid} replaced with an uploaded image")
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/images/edit")
async def image_edit(pid: str, target: str = Form(...), kind: str = Form("inpaint"), prompt: str = Form(""),
                     strength: float = Form(0.85), grow: int = Form(16), feather: int = Form(12),
                     zoom: float = Form(1.3), view: str = Form(""), elevation: str = Form(""),
                     distance: str = Form(""), whole: bool = Form(False), character: str = Form(""),
                     erase: bool = Form(False),
                     mask: UploadFile | None = File(None)):
    """Change part of a keyframe or reference picture: paint an area + say what it becomes (inpaint), make it
    wider or closer (zoom_out / zoom_in), or look at it from another camera angle (camera). The result is a new
    candidate of the same picture; the old one stays and can be picked again."""
    p = _project(pid)
    kind_key, _, ident = target.partition(":")
    d = p.load()
    if kind_key == "keyframe":
        entry = d["shots"].get(ident, {}).get("keyframe")
    elif kind_key in ("character", "location"):
        _series_ref_guard(p, target)
        entry = d["refs"].get(target)
    else:
        raise HTTPException(400, "target is keyframe:<shot>, character:<id> or location:<id>")
    if not entry or not (p.dir / entry["file"]).is_file():
        raise HTTPException(404, f"{target} has no picture yet")
    if kind not in ("inpaint", "zoom_out", "zoom_in", "camera"):
        raise HTTPException(400, "kind is inpaint, zoom_out, zoom_in or camera")
    if len(prompt) > 1000:
        raise HTTPException(400, "the instruction is too long (1000 characters at most)")
    if not 0.2 <= strength <= 1.0 or not 1.1 <= zoom <= 2.0 or not 0 <= grow <= 128 or not 0 <= feather <= 128:
        raise HTTPException(400, "strength must be 0.2-1.0, zoom 1.1-2.0, grow and feather 0-128")
    if kind == "inpaint" and not prompt.strip():
        raise HTTPException(400, "say what the painted area should become")
    if kind == "camera":
        if kind_key != "keyframe":
            raise HTTPException(400, "camera changes are for keyframes")
        if view not in QMA_VIEWS or elevation not in QMA_ELEVATIONS or distance not in QMA_DISTANCES:
            raise HTTPException(400, "pick a view, an elevation and a distance from the lists")
    who = ""
    if character:
        plan = p.plan()
        if kind_key != "keyframe" or plan is None or character not in plan.shot(ident)[1].characters:
            raise HTTPException(400, "that character is not in this shot")
        who = character
    eid = uuid.uuid4().hex[:8]
    mask_rel = ""
    if kind == "inpaint":
        from PIL import Image as PILImage
        out = p.dir / "edits" / f"{eid}-mask.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        if mask is not None and not whole:
            out.write_bytes(await mask.read())
            try:
                with PILImage.open(out) as im:
                    im.verify()
            except Exception:      # noqa: BLE001
                out.unlink(missing_ok=True)
                raise HTTPException(400, "the mask is not a valid image")
        elif whole:
            with PILImage.open(p.dir / entry["file"]) as im:
                PILImage.new("L", im.size, 255).save(out)
        else:
            raise HTTPException(400, "paint the area to change, or choose the whole picture")
        mask_rel = p.rel(out)
    item = {"id": eid, "target": target, "kind": kind, "source": entry["file"], "mask": mask_rel,
            "prompt": prompt.strip(), "strength": strength, "grow": grow, "feather": feather, "zoom": zoom,
            "camera": {"view": view, "elevation": elevation, "distance": distance} if kind == "camera" else None,
            "character": who, "erase": bool(erase and kind == "inpaint" and not whole), "whole": bool(whole),
            "t": time.time()}
    p.update(lambda x: x.setdefault("edits_pending", []).append(item))
    p.log(f"image edit queued for {target}: {kind}")
    _emit_state(p)
    out = _submit(p, until="keyframes")
    return {**out, "edit": eid}


@app.post("/api/projects/{pid}/refs/{key}/pick")
def ref_pick(pid: str, key: str, body: dict = Body(...)):
    """Go back to (or choose) another candidate of a character sheet or location plate, e.g. before an edit."""
    p = _project(pid)
    _series_ref_guard(p, key)

    def fn(d):
        e = d["refs"][key]
        cands = e.get("candidates") or [e["file"]]
        e["file"] = cands[int(body.get("index", 0))]
        e["pinned"] = True
    p.update(fn)
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/shots/{sid}/pose/upload")
async def pose_upload(pid: str, sid: str, file: UploadFile = File(...)):
    """A pose picture for one shot (a photo or mannequin render): Qwen arranges the people as posed in it."""
    p = _project(pid)
    p.plan().shot(sid)
    out = await _save_upload(p, file, "keyframes", f"{sid}-pose")
    p.update(lambda d: d["shots"].setdefault(sid, {}).update(pose={"file": p.rel(out), "t": time.time()}))
    p.log(f"pose reference for {sid} uploaded")
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/shots/{sid}/pose/remove")
def pose_remove(pid: str, sid: str):
    """Stops using the pose picture (the file stays in the project)."""
    p = _project(pid)
    p.update(lambda d: d["shots"].setdefault(sid, {}).pop("pose", None))
    p.log(f"pose reference for {sid} removed")
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/refs/{key}/upload")
async def ref_upload(pid: str, key: str, file: UploadFile = File(...)):
    p = _project(pid)
    _series_ref_guard(p, key)
    hard = _ref_hard(p, key)
    out = await _save_upload(p, file, "refs", key.replace(":", "_"))
    p.update(lambda d: d["refs"].update({key: {"file": p.rel(out), "sig": "user:" + out.name, "hard": hard,
                                              "pinned": True, "user": True, "t": time.time()}}))
    p.log(f"reference {key} replaced with an uploaded image")
    _emit_state(p)
    return _view(p)


@app.post("/api/projects/{pid}/shots/{sid}/clip/rerender")
def clip_rerender(pid: str, sid: str, body: dict = Body(default={})):
    p = _project(pid)
    target = f"clip:{sid}"

    def fn(d):
        if body.get("new_seed", True):
            _bump(d, target)
            _bump(d, target + ":p2")
        c = d["shots"].get(sid, {}).get("clip")
        if c:
            c.update(pinned=False)
    p.update(fn)
    once, pin = _once(target, "video_pass1", (body.get("models") or {}).get("video_pass1"))
    if (body.get("models") or {}).get("video_pass2"):
        once.setdefault(target, {"models": {}})["models"]["video_pass2"] = body["models"]["video_pass2"]
        pin = [target]
    return _submit(p, once=once, pin=pin)


@app.post("/api/projects/{pid}/uploads/music")
async def music_upload(pid: str, file: UploadFile = File(...)):
    p = _project(pid)
    if Path(file.filename or "").suffix.lower() not in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"):
        raise HTTPException(400, "upload an audio file (mp3, wav, m4a, aac, flac, ogg)")
    out = await _save_upload(p, file, "uploads", "music")
    p.update(lambda d: d["render"].update(music_file=p.rel(out)))
    return _view(p)


# ============================================================================================ sound
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus")


@app.get("/api/projects/{pid}/sound")
def sound_state(pid: str):
    p = _project(pid)
    d = p.load()
    plan = p.plan()
    s = config.load()
    assets = d.get("sound_assets") or {}
    info = {}
    for k, a in assets.items():
        f = a.get("file")
        info[k] = dict(a, duration=round(sound.duration(p.dir / f), 2) if f and (p.dir / f).is_file() else None)
    todo = sound.asset_specs(d, plan, s, p.dir) if plan else {}
    try:
        voices = sound.library_voices(_object_info(False))
    except Exception:  # noqa: BLE001 - ComfyUI may be stopped; the list is optional
        voices = []
    return {"spec": sound.effective(d), "assets": info, "todo": [k for k, v in todo.items() if not v["current"]],
            "engines": sound.engines(s), "voices": voices, "rating": d.get("rating") or "all_ages",
            "timeline": (d.get("film") or {}).get("timeline") or [],
            "shots": [{"id": sh.id, "scene": sc.id} for sc, sh in plan.shots()] if plan else []}


@app.post("/api/projects/{pid}/uploads/audio")
async def audio_upload(pid: str, kind: str = "music", file: UploadFile = File(...)):
    p = _project(pid)
    if kind not in ("music", "narration", "sfx", "voice"):
        raise HTTPException(400, "kind is music, narration, sfx or voice")
    if Path(file.filename or "").suffix.lower() not in AUDIO_EXT:
        raise HTTPException(400, "upload an audio file (mp3, wav, m4a, aac, flac, ogg, opus)")
    stem = sound_stem(file.filename)
    out = await _save_upload(p, file, f"sound/{kind}", stem)
    return {"file": p.rel(out), "duration": round(sound.duration(out), 2), "name": file.filename}


def sound_stem(name: str | None) -> str:
    from moviemaker.project import slugify
    return slugify(Path(name or "audio").stem)[:40] or "audio"


@app.post("/api/projects/{pid}/sound/voice_from_clip")
def voice_from_clip(pid: str, body: dict = Body(...)):
    """A voice reference cut from a clip: its separated voices when they exist, else its whole sound."""
    p = _project(pid)
    d = p.load()
    shot = body.get("shot")
    c = ((d.get("shots") or {}).get(shot) or {}).get("clip") or {}
    if not c.get("file") or not (p.dir / c["file"]).is_file():
        raise HTTPException(404, "that shot has no clip")
    stem = (d.get("sound_assets") or {}).get(f"stem:{shot}") or {}
    src = p.dir / stem["file"] if stem.get("file") and (p.dir / stem["file"]).is_file() else p.dir / c["file"]
    start = max(0.0, float(body.get("start") or 0))
    end = float(body.get("end") or 0) or sound.duration(src)
    if end - start < 1.0:
        raise HTTPException(400, "pick at least one second of speech")
    out = unique_path(p.dir / "sound" / "voice", f"{shot}-{start:.1f}-{end:.1f}", ".wav")
    sound.extract_audio(src, out, start, end - start)
    return {"file": p.rel(out), "duration": round(end - start, 2), "from_voices_stem": src != p.dir / c["file"]}


@app.post("/api/projects/{pid}/review/separate")
def review_separate(pid: str):
    """Separate every clip's voices from its other sounds, to show them apart in the review (the film is kept)."""
    p = _project(pid)
    eng = sound.engines(config.load())["separator"]
    if not eng["ok"]:
        raise HTTPException(400, eng["why"])

    def fn(d):
        d["sound"] = dict(sound.effective(d), review_stems=True)
    p.update(fn)
    return _submit(p)


def _voice_reference(p: Project, d: dict, shot: str | None) -> str:
    """The voice heard in a shot, as a file to copy: its separated voices when they exist, else its whole sound."""
    c = ((d.get("shots") or {}).get(shot or "") or {}).get("clip") or {}
    if not c.get("file") or not (p.dir / c["file"]).is_file():
        raise HTTPException(400, f"shot {shot} has no clip to take the voice from")
    stem = (d.get("sound_assets") or {}).get(f"stem:{shot}") or {}
    src = p.dir / stem["file"] if stem.get("file") and (p.dir / stem["file"]).is_file() else p.dir / c["file"]
    out = unique_path(p.dir / "sound" / "voice", f"{shot}-voice", ".wav")
    sound.extract_audio(src, out)
    return p.rel(out)


@app.post("/api/projects/{pid}/sound/transcribe")
def sound_transcribe(pid: str, body: dict = Body(...)):
    p = _project(pid)
    try:
        f = p.path(body.get("file", ""))
    except ValueError:
        raise HTTPException(403, "outside the project")
    if not f.is_file():
        raise HTTPException(404, "no such file")
    try:
        return {"text": sound.transcribe(config.load(), f)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"transcription failed: {e}")


@app.get("/api/projects/{pid}/file")
def project_file(pid: str, path: str):
    p = _project(pid)
    try:
        f = p.path(path)
    except ValueError:
        raise HTTPException(403, "outside the project")
    if not f.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(f)



# ============================================================================================ review
def _film_entry(p: Project) -> dict:
    d = p.load()
    film = d.get("film") or {}
    if not film.get("file") or not (p.dir / film["file"]).is_file():
        raise HTTPException(409, "the film has not been assembled yet")
    return film


def _map_range(timeline: list[dict], start: float, end: float) -> list[dict]:
    import math
    out = []
    for seg in timeline:
        s, e = max(start, seg["start"]), min(end, seg["end"])
        if e > s or (start == end and seg["start"] <= start < seg["end"]):
            a = int(math.floor((s - seg["start"]) * 24 + 0.01))
            b = max(a, min(seg["frames"] - 1, int(math.ceil((max(e, s + 1 / 24) - seg["start"]) * 24 - 0.01)) - 1))
            tf = int(seg.get("trimmed_first", 0))           # frames cut from the start of the clip at the join
            a, b = a + tf, min(seg["clip_frames"] - 1, b + tf)
            out.append({"shot": seg["shot"], "scene": seg["scene"], "start_frame": a, "end_frame": b,
                        "clip_frames": seg["clip_frames"]})
    return out


@app.get("/api/projects/{pid}/review")
def review(pid: str):
    from moviemaker import assemble as asm
    p = _project(pid)
    film = _film_entry(p)
    d = p.load()
    video = p.dir / film["file"]
    cache = p.dir / "work" / "review" / (film.get("sig", "x")[:12] + "-" + _safe(film["file"]))
    cache.mkdir(parents=True, exist_ok=True)
    peaks_file = cache / "peaks-v2.json"
    if not peaks_file.is_file():
        peaks_file.write_text(json.dumps(asm.peaks(video, 50)))
    thumbs_dir = cache / "thumbs"
    thumbs = sorted(x.name for x in thumbs_dir.glob("t*.jpg")) if thumbs_dir.is_dir() else []
    if not thumbs:
        thumbs = asm.thumbnails(video, thumbs_dir, 1.0, 72)
    plan = p.plan()
    timeline = []
    for seg in film.get("timeline", []):
        info = dict(seg)
        try:
            sc, sh = plan.shot(seg["shot"])
            st = d["shots"].get(sh.id, {})
            info.update(video_prompt=sh.video_prompt, keyframe_prompt=sh.keyframe_prompt, scene_title=sc.title,
                        characters=[plan.character(c).name for c in sh.characters if plan.character(c)],
                        poster=(st.get("clip") or {}).get("poster"), keyframe=(st.get("keyframe") or {}).get("file"),
                        mode=(st.get("clip") or {}).get("mode"), fixes=(st.get("clip") or {}).get("fixes", []))
        except KeyError:
            pass
        timeline.append(info)
    info = asm.probe(video)
    rv = d.get("review", {})
    if _reopen_stale(p, d):
        d = p.load()
        rv = d.get("review", {})
    try:
        audio_tracks = sound.review_tracks(d, p.dir, film.get("timeline", []), info["duration"],
                                           p.dir / "work" / "review" / "peaks")
    except Exception as e:  # noqa: BLE001 - the editor still works with the mixed waveform
        p.log(f"review: could not split the sound tracks: {e}", "warn")
        audio_tracks = []
    return {"film": film["file"], "poster": film.get("poster"), "duration": info["duration"], "fps": 24,
            "width": info["width"], "height": info["height"], "timeline": timeline,
            "peaks": json.loads(peaks_file.read_text()), "peaks_per_second": 50, "audio_tracks": audio_tracks,
            "thumbs": [p.rel(thumbs_dir / t) for t in thumbs], "thumb_every": 1.0,
            "comments": rv.get("comments", []), "fix_plan": rv.get("fix_plan"),
            "fixes_pending": d.get("fixes_pending", []), "fixes_done": d.get("fixes_done", [])[-50:],
            "status": d["state"]}


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:40]


def _reopen_stale(p: Project, d: dict) -> bool:
    """A comment left 'fixing' with no fix queued and nothing running (its fix failed, or was lost) is open again."""
    if d["state"].get("status") in ("running", "queued"):
        return False
    busy = {f.get("comment_id") for f in d.get("fixes_pending", []) + d.get("fixes_sound", [])}
    stale = [c["id"] for c in d.get("review", {}).get("comments", []) if c["status"] == "fixing" and c["id"] not in busy]
    if not stale:
        return False

    def fn(x):
        for c in x.get("review", {}).get("comments", []):
            if c["id"] in stale:
                c["status"] = "open"
    p.update(fn)
    return True


@app.post("/api/projects/{pid}/review/comments")
def add_comment(pid: str, body: dict = Body(...)):
    p = _project(pid)
    film = _film_entry(p)
    start, end = float(body.get("start", 0)), float(body.get("end", body.get("start", 0)))
    if end < start:
        start, end = end, start
    if not (body.get("text") or "").strip():
        raise HTTPException(400, "write what is wrong")
    c = {"id": f"c{int(time.time() * 1000) % 10 ** 10}", "start": round(start, 3), "end": round(end, 3),
         "text": body["text"].strip(), "track": body.get("track", "both"), "category": body.get("category", "other"),
         "layer": str(body.get("layer") or "")[:80],
         "status": "open", "film": film["file"], "shots": _map_range(film.get("timeline", []), start, end),
         "t": time.time()}
    p.update(lambda d: d.setdefault("review", {}).setdefault("comments", []).append(c))
    bus.emit(p.id, "review", {})
    return c


@app.put("/api/projects/{pid}/review/comments/{cid}")
def edit_comment(pid: str, cid: str, body: dict = Body(...)):
    p = _project(pid)
    film = _film_entry(p)

    def fn(d):
        for c in d.get("review", {}).get("comments", []):
            if c["id"] == cid:
                for k in ("text", "track", "category", "status", "layer"):
                    if k in body:
                        c[k] = body[k]
                if "start" in body or "end" in body:
                    c["start"], c["end"] = sorted((float(body.get("start", c["start"])),
                                                   float(body.get("end", c["end"]))))
                    c["shots"] = _map_range(film.get("timeline", []), c["start"], c["end"])
    p.update(fn)
    bus.emit(p.id, "review", {})
    return {"ok": True}


@app.delete("/api/projects/{pid}/review/comments/{cid}")
def delete_comment(pid: str, cid: str):
    p = _project(pid)
    p.update(lambda d: d.setdefault("review", {}).update(
        comments=[c for c in d.get("review", {}).get("comments", []) if c["id"] != cid]))
    bus.emit(p.id, "review", {})
    return {"ok": True}


@app.post("/api/projects/{pid}/review/plan")
def plan_review_fixes(pid: str, body: dict = Body(default={})):
    """The LLM turns the open comments into fixes (not applied yet)."""
    from moviemaker import assemble as asm
    from moviemaker.llm import Image
    from moviemaker.reviewer import plan_fixes
    p = _project(pid)
    film = _film_entry(p)
    d = p.load()
    plan = p.plan()
    ids = body.get("comment_ids")
    comments = [c for c in d.get("review", {}).get("comments", [])
                if c["status"] in ("open", "planned") and (not ids or c["id"] in ids)]
    if not comments:
        raise HTTPException(400, "no open comments")
    s = config.load()
    llm = client(s, d["llm"].get("planner") or s["llm"]["planner"])
    context, images = [], []
    shots_info = {}
    sound_spec = sound.effective(d)
    layer_ids = {f"{k}:{it['id']}" for k in ("narration", "sfx", "music") for it in sound_spec[k]}
    for c in comments:
        shots = _map_range(film.get("timeline", []), c["start"], c["end"])
        for m in shots:
            _, sh = plan.shot(m["shot"])
            shots_info[sh.id] = m["clip_frames"]
            m.update(video_prompt=sh.video_prompt, keyframe_prompt=sh.keyframe_prompt,
                     duration_s=sh.duration_s, mode=(d["shots"].get(sh.id, {}).get("clip") or {}).get("mode"))
        layers = [{"layer": f"{k}:{it['id']}", "starts_in_film": round(sound.start_of(it, film.get("timeline", [])) or 0, 2),
                   "shot": it.get("shot"), "offset": it.get("offset"), "volume": it.get("volume"),
                   "text": it.get("text") or it.get("prompt") or it.get("label") or "", "muted": it.get("muted")}
                  for k in ("narration", "sfx", "music") for it in sound_spec[k]]
        context.append({"comment_id": c["id"], "film_seconds": [c["start"], c["end"]], "track": c["track"],
                        "layer": c.get("layer") or None, "category": c["category"], "comment": c["text"],
                        "shots": shots, "sound_layers": layers,
                        "clip_sound": sound_spec["video"]["mode"]})
    if llm.vision and len(comments) <= 6:
        work = p.dir / "work" / "review" / "frames"
        work.mkdir(parents=True, exist_ok=True)
        for c in comments:
            for k, t in enumerate((c["start"], (c["start"] + c["end"]) / 2, c["end"])):
                f = asm.frame_at(p.dir / film["file"], t, work / f"{c['id']}-{k}.jpg", 512)
                images.append(Image.from_file(f, 512))
    cids = {c["id"] for c in comments}

    def check(fp) -> list[str]:
        probs = []
        for f in fp.fixes:
            if f.comment_id not in cids:
                probs.append(f"unknown comment_id {f.comment_id}")
            if f.action in ("patch", "trim", "reshoot", "rekeyframe"):
                if f.shot_id not in shots_info:
                    probs.append(f"{f.comment_id}: shot_id {f.shot_id!r} is not one of the comment's shots")
                    continue
                n = shots_info[f.shot_id]
                if f.action in ("patch", "trim") and not (0 <= f.start_frame <= f.end_frame < n):
                    probs.append(f"{f.comment_id}: frames must be within 0..{n - 1} of shot {f.shot_id}")
            if f.action in ("patch", "reshoot", "rekeyframe") and not f.prompt.strip():
                probs.append(f"{f.comment_id}: {f.action} needs a prompt")
            if f.action == "sound" and f.layer not in layer_ids:
                probs.append(f"{f.comment_id}: layer {f.layer!r} is not one of {sorted(layer_ids)}")
            if f.action == "revoice":
                if f.shot_id not in shots_info:
                    probs.append(f"{f.comment_id}: shot_id {f.shot_id!r} is not one of the comment's shots")
                if not f.ref_shot or f.ref_shot == f.shot_id or not any(sh.id == f.ref_shot for _, sh in plan.shots()):
                    probs.append(f"{f.comment_id}: ref_shot must be another shot of the film")
        return probs

    try:
        adult = rating.rate(plan, p.story(), agent.Runner._notes(d))[0] == "adult"
        touched = {plan.shot(sid)[0].id for sid in shots_info}
        ids = G.project_conf(d)["film"] + [g for sc in plan.scenes if sc.id in touched for g in sc.guides]
        fp = plan_fixes(llm, context, plan.style, images, lambda m: p.log(m), check,
                        extra=G.block(list(dict.fromkeys(ids)), "fixes", adult))
    except LLMError as e:
        raise HTTPException(502, str(e))
    result = fp.model_dump()
    for f in result["fixes"]:
        f["id"] = f"f{abs(hash((f['comment_id'], f['shot_id'], f['start_frame'], time.time()))) % 10 ** 9}"
        f["enabled"] = f["action"] != "none"
        f["clip_frames"] = shots_info.get(f["shot_id"]) if f["action"] in ("patch", "trim") else None

    def fn(x):
        x.setdefault("review", {})["fix_plan"] = result
        for c in x["review"].get("comments", []):
            if c["id"] in cids:
                c["status"] = "planned"
    p.update(fn)
    p.log(f"fix plan: {fp.summary}")
    bus.emit(p.id, "review", {})
    return result


@app.post("/api/projects/{pid}/review/apply")
def apply_review_fixes(pid: str, body: dict = Body(...)):
    """Run the chosen fixes: plan edits for reshoot/rekeyframe, queued patches/trims, then the film again."""
    from moviemaker.reviewer import Fix
    p = _project(pid)
    _film_entry(p)
    fixes = [f for f in body.get("fixes", []) if f.get("enabled", True) and f.get("action") != "none"]
    if not fixes:
        raise HTTPException(400, "no fixes chosen")
    plan = p.plan()
    changed = False
    pending = []
    d0 = p.load()
    spec = sound.effective(d0)
    sound_changed = False
    shot_ids = {sh.id for _, sh in plan.shots()}
    for raw in fixes:
        f = Fix.model_validate({k: v for k, v in raw.items() if k in Fix.model_fields})
        if f.action == "sound":
            kind, _, iid = (f.layer or "").partition(":")
            for it in spec.get(kind, []) if kind in ("narration", "sfx", "music") else []:
                if it["id"] == iid:
                    it.update({k: v for k, v in f.changes.items()
                               if k in ("volume", "offset", "text", "prompt", "duration", "muted")})
                    sound_changed = True
            continue
        if f.action == "revoice":
            ref = _voice_reference(p, d0, f.ref_shot)
            spec["revoice"] = [r for r in spec.get("revoice", []) if r["shot"] != f.shot_id] + [
                {"shot": f.shot_id, "ref": ref, "ref_text": "", "text": "", "lang": "Auto", "seed": 1}]
            sound_changed = True
            continue
        if f.action == "reshoot":
            _, sh = plan.shot(f.shot_id)
            sh.video_prompt = f.prompt
            changed = True
        elif f.action == "rekeyframe":
            _, sh = plan.shot(f.shot_id)
            sh.keyframe_prompt = f.prompt
            if p.load()["render"].get("keyframe_mode", "shot") == "scene":
                sh.start = "keyframe"            # it gets a painted keyframe of its own now
            changed = True
        else:
            pending.append(dict(f.model_dump(), id=raw.get("id") or f"f{int(time.time() * 1000) % 10 ** 9}"))
    reshot = {f["shot_id"] for f in fixes if f["action"] in ("reshoot", "rekeyframe")}
    pending = [f for f in pending if f["shot_id"] not in reshot]   # a reshot clip replaces its patches
    if changed:
        _save_plan(p, plan, f"review: {len(reshot)} shot(s) to shoot again")

    applied = {f.get("id") for f in fixes}
    new_sound = sound.clean(spec, p.dir, shot_ids) if sound_changed else None
    sound_fixes = [dict(raw, id=raw.get("id") or f"s{int(time.time() * 1000) % 10 ** 9}") for raw in fixes
                   if raw.get("action") in ("sound", "revoice")]

    def fn(d):
        if new_sound is not None:
            d["sound"] = new_sound
        d.setdefault("fixes_sound", []).extend(sound_fixes)   # marked done when the new film is written
        d.setdefault("fixes_pending", []).extend(pending)
        fp = d.setdefault("review", {}).get("fix_plan")
        if fp:                                   # what was run leaves the plan; the rest stays to decide on
            fp["fixes"] = [f for f in fp.get("fixes", []) if f.get("id") not in applied]
            if not any(f.get("action") != "none" for f in fp["fixes"]):
                d["review"]["fix_plan"] = None
        done_comments = {f["comment_id"] for f in fixes}
        for c in d.get("review", {}).get("comments", []):
            if c["id"] in done_comments:
                c["status"] = "fixing"
    p.update(fn)
    p.log(f"review fixes queued: {len(pending)} patch/trim, {len(reshot)} reshoot")
    return _submit(p)


# ============================================================================================ guides
def _clean_guides(g: dict) -> dict:
    known = {x["id"] for x in G.list_all()}
    return {"film": [i for i in (g.get("film") or []) if i in known],
            "pool": [i for i in (g.get("pool") or []) if i in known], "pool_all": bool(g.get("pool_all"))}


# ----------------------------------------------------------------------------------------- pose library
@app.get("/api/poses")
def poses_list():
    return {"poses": poses.list_all(), "views": QMA_VIEWS, "elevations": QMA_ELEVATIONS, "distances": QMA_DISTANCES}


@app.post("/api/poses")
@app.put("/api/poses/{pid}")
def poses_save(body: dict = Body(...), pid: str | None = None):
    if pid:
        body = dict(body, id=pid)
    try:
        return poses.save(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/poses/make")
def poses_make(body: dict = Body(...)):
    """Draw the pose pictures that are not made yet. They need image models and the GPU, so they run inside a
    project (its models are used; its film is not touched). Adult poses only from an adult project."""
    p = _project(body.get("project", ""))
    redo = bool(body.get("redo"))
    ids = body.get("ids") or [e["id"] for e in poses.list_all() if redo or not e["has_image"]]
    if not ids:
        return {"ok": True, "queued": worker.queue_list(), "ids": []}
    if _busy(p.id):
        raise HTTPException(409, f"{p.id} is running or queued: pick another project, or wait")
    out = _submit(p, once={"poses": ids, "redo": redo, "state": p.load()["state"]})
    return {**out, "ids": ids}


@app.get("/api/poses/{pid}/image")
def poses_image(pid: str):
    img = poses.image(pid)
    if not img:
        raise HTTPException(404, "this pose picture is not made yet (it is made the first time a shot uses it)")
    return FileResponse(img, headers={"Cache-Control": "no-cache"})


@app.post("/api/poses/{pid}/upload")
async def poses_upload(pid: str, file: UploadFile = File(...)):
    """Use your own picture (a photo, a mannequin render) for a pose; the old picture is kept as .old."""
    if not poses.get(pid):
        raise HTTPException(404, f"no pose {pid}")
    suffix = Path(file.filename or "x.png").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "upload a PNG, JPEG or WebP image")
    import tempfile
    from PIL import Image as PILImage
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / f"up{suffix}"
        tmp.write_bytes(await file.read())
        png = Path(td) / "up.png"
        with PILImage.open(tmp) as im:
            im.convert("RGB").save(png)
        poses.save_image(pid, png)
    return poses.get(pid)


@app.get("/api/guides")
def guides_list():
    return G.list_all()


@app.post("/api/guides")
def guide_create(body: dict = Body(...)):
    return G.save(None, body, body.get("body", ""))


@app.post("/api/guides/import")
async def guide_import(files: list[UploadFile] = File(...)):
    out = []
    for f in files:
        name = f.filename or "guide.md"
        if Path(name).suffix.lower() not in (".md", ".markdown", ".txt"):
            raise HTTPException(400, f"{name}: import .md or .txt files")
        out.append(G.import_text(name, (await f.read()).decode("utf-8", errors="replace")))
    return out


@app.get("/api/guides/{gid}")
def guide_get(gid: str):
    g = G.get(gid)
    if not g:
        raise HTTPException(404, "no such guide")
    return g


@app.put("/api/guides/{gid}")
def guide_update(gid: str, body: dict = Body(...)):
    if not G.get(gid):
        raise HTTPException(404, "no such guide")
    return G.save(gid, body, body.get("body", ""))


@app.post("/api/guides/{gid}/duplicate")
def guide_duplicate(gid: str):
    g = G.get(gid)
    if not g:
        raise HTTPException(404, "no such guide")
    return G.save(None, dict(g, title=g["title"] + " (copy)"), g["body"])


@app.post("/api/guides/{gid}/archive")
def guide_archive(gid: str):
    if not G.archive(gid):
        raise HTTPException(404, "no such guide")
    return {"ok": True}

# ============================================================================================ settings
@app.get("/api/settings")
def get_settings():
    s = config.load()
    out = config.public(s)
    out["lora_library"] = rating.seed_library(out.get("lora_library", {}))
    out["prompt_names"] = config.PROMPT_NAMES
    return out


@app.put("/api/settings")
def put_settings(body: dict = Body(...)):
    s = config.load()
    new = config.apply_update(s, body)
    d = new["dashboard"]
    if d.get("host") not in ("127.0.0.1", "localhost", "::1") and not d.get("token"):
        raise HTTPException(400, "set an access token before opening the dashboard beyond this machine")
    # LoRAs whose name marks them as mature can't be marked all-ages
    for name, entry in new.get("lora_library", {}).items():
        if rating.lora_rating(name, {})[1]:
            entry["rating"] = "mature"
    config.save(new)
    return get_settings()


@app.post("/api/settings/test/llm")
def test_llm(body: dict = Body(...)):
    """Test a profile as edited in the browser (its key, unless re-typed, comes from the saved profile)."""
    s = config.load()
    name = body.get("name", "")
    prof = dict(s["llm"]["profiles"].get(body.get("_old_name") or name, {}))
    prof.update({k: v for k, v in (body.get("profile") or {}).items()
                 if k not in ("api_key_masked", "has_key", "api_key") or (k == "api_key" and v)})
    t = time.time()
    try:
        c = client({"llm": {"profiles": {name: prof}}}, name)
        reply = c.text("You are a test. Reply with the single word: ready", "Say it.", max_tokens=2000,
                       wait_s=60).strip()
        out = {"ok": True, "reply": reply[:200], "seconds": round(time.time() - t, 1)}
        if prof.get("vision"):
            from moviemaker.llm import Image
            from PIL import Image as PILImage
            import io
            buf = io.BytesIO()
            PILImage.new("RGB", (64, 64), (220, 30, 30)).save(buf, "JPEG")
            v = c.text("Answer with one word.", "What colour fills this image?", images=[Image(buf.getvalue())],
                       max_tokens=2000, wait_s=60)
            out["vision_reply"] = v.strip()[:100]
        return out
    except Exception as e:  # noqa: BLE001 - report any provider error to the page
        return {"ok": False, "error": str(e)[:600]}


@app.post("/api/options/llm")
def llm_models(body: dict = Body(...)):
    s = config.load()
    name = body.get("name", "")
    prof = dict(s["llm"]["profiles"].get(body.get("_old_name") or name, {}))
    prof.update({k: v for k, v in (body.get("profile") or {}).items()
                 if k not in ("api_key_masked", "has_key", "api_key") or (k == "api_key" and v)})
    try:
        return {"ok": True, "models": client({"llm": {"profiles": {name: prof}}}, name).list_models()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:400], "models": []}


@app.get("/api/options/comfy")
def comfy_options(refresh: bool = False):
    info = _object_info(refresh)
    s = config.load()
    lib = rating.seed_library(copy.deepcopy(s.get("lora_library", {})))
    if info:
        unets = _opts(info, "UNETLoader", "unet_name")
        out = {"source": "comfyui", "unets": unets, "clips": _opts(info, "CLIPLoader", "clip_name"),
               "clip_types": _opts(info, "CLIPLoader", "type"), "vaes": _opts(info, "VAELoader", "vae_name"),
               "loras": _opts(info, "LoraLoaderModelOnly", "lora_name"),
               "upscalers": _opts(info, "LatentUpscaleModelLoader", "model_name"),
               "samplers": _opts(info, "KSampler", "sampler_name"),
               "schedulers": _opts(info, "KSampler", "scheduler"),
               "tiny_vaes": _opts(info, "ModelPreviewOverrideKJ", "tiny_vae")}
    else:
        out = {"source": "files", "unets": _scan("diffusion_models"), "clips": _scan("text_encoders"),
               "clip_types": ["qwen_image", "minimax"], "vaes": _scan("vae"), "loras": _scan("loras"),
               "upscalers": _scan("latent_upscale_models"), "samplers": ["euler", "res_multistep"],
               "schedulers": ["simple"], "tiny_vaes": ["none", "taeh3.safetensors"]}
    out["lora_ratings"] = {n: dict(zip(("rating", "locked"), rating.lora_rating(n, lib))) for n in out["loras"]}
    out["cached_at"] = OBJECT_INFO_CACHE.stat().st_mtime if OBJECT_INFO_CACHE.is_file() else None
    return out


@app.post("/api/settings/test/comfy")
def test_comfy(body: dict = Body(default={})):
    url = body.get("url") or config.load()["connections"]["comfy_url"]
    c = Comfy(url)
    return {"ok": c.alive(), "url": url}


@app.post("/api/settings/test/manager")
def test_manager(body: dict = Body(default={})):
    url = body.get("url") or config.load()["connections"]["llm_manager_url"]
    return Manager(url).status()


@app.get("/api/prompts")
def prompts():
    return {n: {"text": config.prompt_text(n), "custom": config.prompt_is_custom(n)} for n in config.PROMPT_NAMES}


@app.put("/api/prompts/{name}")
def put_prompt(name: str, body: dict = Body(...)):
    try:
        config.save_prompt(name, body.get("text", ""))
    except KeyError:
        raise HTTPException(404, "no such prompt")
    return {"ok": True}


@app.post("/api/prompts/{name}/reset")
def reset_prompt(name: str):
    try:
        config.reset_prompt(name)
    except KeyError:
        raise HTTPException(404, "no such prompt")
    return {"text": config.prompt_text(name), "custom": False}


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """The dashboard's own files are checked on every load, so an update shows at once (no stale cached JS)."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


def main() -> None:
    import uvicorn
    s = config.load()
    d = s["dashboard"]
    host, port = d.get("host") or "127.0.0.1", int(d.get("port") or 8620)
    if host not in ("127.0.0.1", "localhost", "::1") and not d.get("token"):
        raise SystemExit("Settings → Dashboard: set an access token before listening beyond this machine.")
    print(f"Movie Maker dashboard: http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
