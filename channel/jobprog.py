"""Progress of a background job (Sync numbers, account check, browser test ...). The dashboard starts such jobs in a thread (`server/channel_api._bg`) and
binds the job dict here, so the code that does the work can say what step it is on without knowing about the server: `jobprog.step("parse", "Reading the report")`.
Outside a job every call does nothing."""
from __future__ import annotations

import contextvars
import time

_cur: contextvars.ContextVar = contextvars.ContextVar("channel_job", default=None)


def bind(job: dict | None):
    return _cur.set(job)


def step(key: str, label: str, state: str = "running", note: str = "") -> None:
    """Add or update a step. A new running step closes the previous running one as done."""
    job = _cur.get()
    if job is None:
        return
    steps = job.setdefault("steps", [])
    if state == "running":
        for s in steps:
            if s["state"] == "running" and s["key"] != key:
                s["state"] = "done"
    for s in steps:
        if s["key"] == key:
            s.update(label=label or s["label"], state=state, note=note, at=time.strftime("%H:%M:%S"))
            return
    steps.append({"key": key, "label": label, "state": state, "note": note, "at": time.strftime("%H:%M:%S")})


def task(name: str, mode: str = "") -> None:
    """The browser task this job waits for (workspace/<name>.md): the dashboard shows whether it is queued, running or finished."""
    job = _cur.get()
    if job is not None:
        job["task"], job["mode"] = name, mode


def info(**kw) -> None:
    job = _cur.get()
    if job is not None:
        job.setdefault("info", {}).update(kw)
