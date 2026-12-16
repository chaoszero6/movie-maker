"""A view-only picture of the browser container's screen (no VNC, no input) and what its task is doing."""
from __future__ import annotations

import subprocess
import threading
import time

from . import paths

_last = {"t": 0.0, "jpg": b""}
_lock = threading.Lock()


def shot(max_age: float = 1.5) -> bytes:
    """One screenshot at a time: callers that arrive while one is being taken wait for it and share the result (no pile of docker execs).
    If taking a new one fails, a picture younger than 60 s is returned instead of an error."""
    if time.time() - _last["t"] < max_age and _last["jpg"]:
        return _last["jpg"]
    with _lock:
        if time.time() - _last["t"] < max_age and _last["jpg"]:           # another caller just took it
            return _last["jpg"]
        r = subprocess.run(["docker", "exec", "-u", "agent", "claude-desktop", "sh", "-c",
                            "DISPLAY=:1 import -window root -resize 960x -quality 70 jpg:-"], capture_output=True, timeout=20)
        if r.returncode != 0 or not r.stdout:
            if _last["jpg"] and time.time() - _last["t"] < 60:
                return _last["jpg"]
            raise RuntimeError("cannot take a screenshot of the container: " + r.stderr.decode("utf-8", "replace")[:200])
        _last.update(t=time.time(), jpg=r.stdout)
        return r.stdout


def age() -> float:
    return time.time() - _last["t"] if _last["t"] else -1.0


def info() -> dict:
    try:
        ps = subprocess.run(["docker", "exec", "claude-desktop", "pgrep", "-fa", r"claude --chrome( |$)|xcontrol_run"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        ps = ""
    tasks = [ln.split("workspace/")[-1][:60] for ln in ps.splitlines() if "pgrep" not in ln]
    try:                                                     # a dsh (local model) browser task runs on the host, not in the container
        hp = subprocess.run(["pgrep", "-fa", r"dsh --profile \S+ --patch .*browser-attach"], capture_output=True, text=True, timeout=5).stdout
        tasks += ["dsh (local model) browser task" for ln in hp.splitlines() if "pgrep" not in ln][:1]
    except (OSError, subprocess.SubprocessError):
        pass
    newest = None
    ws = paths.WORKSPACE
    if ws.is_dir():
        outs = sorted(ws.glob("*.out"), key=lambda p: p.stat().st_mtime, reverse=True)[:1]
        if outs:
            newest = {"name": outs[0].name, "age_s": int(time.time() - outs[0].stat().st_mtime),
                      "tail": outs[0].read_text(encoding="utf-8", errors="replace")[-1200:]}
    return {"busy": bool(tasks), "processes": tasks[:3], "newest_report": newest}


_ps = {"t": 0.0, "txt": ""}


def _container_ps() -> str:
    if time.time() - _ps["t"] < 2 and _ps["txt"]:
        return _ps["txt"]
    try:
        out = subprocess.run(["docker", "exec", "claude-desktop", "pgrep", "-fa", r"claude --chrome|xcontrol_run"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    _ps.update(t=time.time(), txt=out)
    return out


def task_phase(name: str, mode: str = "") -> dict:
    """Where a browser task (workspace/<name>.md) is: finished (report exists), running (a Claude/xcontrol/dsh process has it),
    or queued (waiting for the browser, with what is holding it)."""
    ws = paths.WORKSPACE
    out = ws / f"{name}.out"
    md = ws / f"{name}.md"
    started = md.stat().st_mtime if md.is_file() else time.time()
    if out.is_file() and out.stat().st_size > 0 and out.stat().st_mtime >= started:
        busy = any(name in ln for ln in _container_ps().splitlines() if "pgrep" not in ln)
        if not busy:
            return {"phase": "finished", "detail": "the browser task finished; reading its report"}
    lines = [ln for ln in _container_ps().splitlines() if "pgrep" not in ln]
    mine = [ln for ln in lines if name in ln]
    if mine or (mode == "dsh" and _dsh_running()):
        return {"phase": "running", "detail": "the browser is working on it now", "since_s": int(time.time() - started)}
    other = [ln.split("workspace/")[-1][:50] for ln in lines] or (["a dsh task"] if _dsh_running() else [])
    if other:
        return {"phase": "queued", "detail": f"waiting: the browser is busy with another task ({other[0]})", "since_s": int(time.time() - started)}
    return {"phase": "starting", "detail": "starting the browser task", "since_s": int(time.time() - started)}


def _dsh_running() -> bool:
    try:
        return subprocess.run(["pgrep", "-f", r"dsh --profile \S+ --patch"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
