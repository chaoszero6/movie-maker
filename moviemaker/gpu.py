"""GPU handover through llm-manager (/opt/llm-manager/AGENTS.md).

A GPU session holds an flock on our lock file for its whole run, then asks the manager for ComfyUI
(POST /api/comfyui/start?force=true&wait=true). We never call systemctl and never kill an engine. LLM
steps run between sessions, so a local LLM never waits on our own lock.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import time
from pathlib import Path
from typing import Callable

import httpx


class GPUBusy(RuntimeError):
    pass


class Manager:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def status(self) -> dict:
        try:
            r = httpx.get(f"{self.url}/api/status", timeout=5)
            r.raise_for_status()
            d = r.json()
        except (httpx.HTTPError, ValueError) as e:
            return {"ok": False, "error": str(e)}
        comfy = d.get("comfyui_status") or {}
        return {"ok": True, "render": d.get("render"),
                "comfyui": (comfy.get("comfyui.service") or {}).get("status", "unknown"),
                "comfyui_vram": d.get("comfyui_vram"),
                "running": [{"model": m.get("slug") or m.get("id"), "active": m.get("active_requests")}
                            for m in d.get("running", [])],
                "events": [e.get("msg") for e in (d.get("events") or [])[-5:]]}

    def start_comfy(self, log: Callable[[str], None], wait_s: float = 3600) -> None:
        """Start ComfyUI through the manager (stops an idle GPU LLM). Waits while another render holds the GPU."""
        deadline = time.time() + wait_s
        while True:
            try:
                r = httpx.post(f"{self.url}/api/comfyui/start", params={"force": "true", "wait": "true"},
                               timeout=900)
            except httpx.HTTPError as e:
                raise GPUBusy(f"llm-manager did not answer: {e}") from e
            if r.status_code == 200:
                return
            if r.status_code == 409 and time.time() < deadline:
                log("another render holds the GPU; waiting")
                time.sleep(30)
                continue
            raise GPUBusy(f"llm-manager refused to start ComfyUI: HTTP {r.status_code} {r.text[:300]}")


@contextlib.contextmanager
def session(lock_file: str, manager: Manager, log: Callable[[str], None]):
    """Hold the GPU for several ComfyUI jobs in a row."""
    path = Path(lock_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("waiting for the GPU lock")
            fcntl.flock(fd, fcntl.LOCK_EX)
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        manager.start_comfy(log)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
