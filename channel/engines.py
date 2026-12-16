"""The moviemaker engine: render a queue entry (queue/NN-slug/mm.json) as an ordinary movie-maker project through the dashboard API,
then put the finished film where the posting scripts look for it (stories/<slug>/clips/film.mp4 and youtube.md).

    python -m channel engine-run <entry>      prints progress lines; exit 0 = film is in place
"""
from __future__ import annotations

import json
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import paths, settings

TERMINAL_BAD = {"error", "refused", "cancelled"}
QUEUED_MAX_H = 12


class EngineError(RuntimeError):
    pass


def _dashboard() -> dict:
    """The dashboard's own settings (host, port, token) from data/settings.json; never printed."""
    try:
        d = json.loads((paths.REPO / "data" / "settings.json").read_text(encoding="utf-8")).get("dashboard") or {}
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def target() -> tuple[str, str]:
    """(base URL, token) of the dashboard API. The default loopback URL follows the host the dashboard really listens on, and with no
    token secret of its own the dashboard's token is used (same machine)."""
    url, tok, d = str(settings.get("moviemaker.url") or "http://127.0.0.1:8620"), settings.secret("moviemaker_token"), _dashboard()
    host = str(d.get("host") or "")
    if host and host not in ("0.0.0.0", "::", "127.0.0.1", "localhost") and re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?/?$", url):
        url = f"http://{host}:{int(d.get('port') or 8620)}"
    return url.rstrip("/"), tok or str(d.get("token") or "")


def _api(method: str, path: str, body: dict | None = None, timeout: int = 60):
    base, tok = target()
    cfg = {"url": base}
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"X-Token": tok} if tok else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raise EngineError(f"the dashboard answered HTTP {e.code} for {path}: {e.read().decode('utf-8', 'replace')[:300]}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise EngineError(f"cannot reach the movie-maker dashboard at {cfg['url']}: {e}") from e


def say(msg: str) -> None:
    print(f"{time.strftime('%F %T')} {msg}", flush=True)


def build_payload(entry: Path) -> dict:
    mm = json.loads((entry / "mm.json").read_text(encoding="utf-8"))
    cfg = settings.get("moviemaker")
    render = dict(cfg["render"])
    quality = render.get("quality", "final")
    try:
        preset = _api("GET", "/api/defaults")["quality_presets"][quality]
    except (KeyError, TypeError):
        preset = {}
    render = {**preset, **render, **mm.get("render", {})}
    notes = "\n".join(x for x in (cfg.get("notes", ""), mm.get("notes", "")) if x)
    return {"text": mm["text"], "input_kind": mm.get("input_kind", "story"), "title": mm.get("title", ""), "notes": notes,
            "run_mode": cfg.get("run_mode", "autonomous"), "render": render, "start": True}


def wait_done(pid: str, log=say) -> dict:
    """Follow a movie-maker project until it is done; EngineError when it fails or shows no progress for `moviemaker.stall_min` minutes.
    Waiting in the worker's queue (another project is rendering) is not a stall, for up to QUEUED_MAX_H hours."""
    stall = int(settings.get("moviemaker.stall_min", 45)) * 60
    seen, last_change, queued_since = None, time.time(), None
    while True:
        p = _api("GET", f"/api/projects/{pid}")
        st = p.get("state", {})
        status_name = st.get("status", "")
        key = (status_name, st.get("stage"), json.dumps(st.get("progress"), sort_keys=True), st.get("message"))
        if key != seen:
            seen, last_change = key, time.time()
            log(f"{st.get('stage', '?')}: {status_name} {st.get('message', '')} {st.get('progress') or ''}".strip())
        if status_name == "done":
            return p
        if status_name in TERMINAL_BAD:
            raise EngineError(f"the project ended as {status_name}: {st.get('error') or st.get('message') or ''}")
        if status_name == "queued":
            queued_since = queued_since or time.time()
            last_change = time.time()
            if time.time() - queued_since > QUEUED_MAX_H * 3600:
                raise EngineError(f"the project waited in the worker's queue for {QUEUED_MAX_H} hours")
        else:
            queued_since = None
        if time.time() - last_change > stall:
            raise EngineError(f"no progress for {stall // 60} minutes (status {status_name})")
        time.sleep(float(settings.get("moviemaker.poll_s", 60)))


def run(entry_name: str) -> int:
    entry = paths.QUEUE / entry_name
    slug = entry_name.split("-", 1)[1]
    if not (entry / "mm.json").is_file():
        raise EngineError(f"{entry_name} has no mm.json")
    status = _api("GET", "/api/status")
    if status.get("current"):
        say(f"the movie-maker worker is busy with {status['current']}; the new project waits in its queue")
    pid = _api("POST", "/api/projects", build_payload(entry))["id"]
    (entry / "project_id").write_text(pid + "\n")
    say(f"movie-maker project {pid} started")
    p = wait_done(pid, say)
    film = p.get("film", {}).get("file")
    src = paths.REPO / "projects" / pid / film if film else None
    if not src or not src.is_file():
        raise EngineError(f"the project is done but its film file is missing ({film})")
    dest = paths.STORIES / slug / "clips" / "film.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    mm = json.loads((entry / "mm.json").read_text(encoding="utf-8"))
    (paths.STORIES / slug / "story.txt").write_text(mm["text"] + "\n", encoding="utf-8")
    if (entry / "youtube.md").is_file():
        shutil.copy2(entry / "youtube.md", paths.STORIES / slug / "youtube.md")
    (paths.STORIES / slug / "engine.json").write_text(json.dumps({"engine": "moviemaker", "project": pid, "film": str(src)}), encoding="utf-8")
    say(f"film copied to stories/{slug}/clips/film.mp4 ({dest.stat().st_size / 1e6:.1f} MB)")
    return 0
