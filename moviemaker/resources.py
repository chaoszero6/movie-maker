"""Keeps the machine usable: no ComfyUI job starts when the disk or RAM is low, and a running job is stopped
before it can freeze the computer.

Free disk is what an ordinary user can still write (statvfs f_bavail): the filesystem's root reserve is left for
the system. RAM is MemAvailable from /proc/meminfo. The limits live in Settings → Agent:
    min_free_disk_gb  a job is not started below this (the project pauses with a message)
    min_free_ram_gb   the same for RAM
While a job runs, the limits are halved: below that the job is interrupted and the project pauses.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from . import config


class ResourceLow(RuntimeError):
    """The project pauses with this message; nothing is lost, Resume carries on."""


def _gb(n: float) -> float:
    return round(n / 1024 ** 3, 1)


def disk_free(path: str | Path) -> float:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    st = os.statvfs(p)
    return _gb(st.f_bavail * st.f_frsize)


def ram() -> dict:
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        return {"available": None, "total": None, "swap_used": None}
    return {"available": _gb(info.get("MemAvailable", 0)), "total": _gb(info.get("MemTotal", 0)),
            "swap_used": _gb(info.get("SwapTotal", 0) - info.get("SwapFree", 0))}


def _paths(settings: dict) -> dict[str, str]:
    """The folders that grow while a film is made, one per filesystem."""
    out: dict[str, str] = {}
    seen = set()
    for label, p in (("projects", config.PROJECTS), ("data", config.DATA),
                     ("ComfyUI", settings.get("connections", {}).get("comfy_dir") or "")):
        if not p:
            continue
        p = Path(p)
        q = p
        while not q.exists() and q != q.parent:
            q = q.parent
        if not q.exists():
            continue
        dev = os.stat(q).st_dev
        if dev in seen:
            continue
        seen.add(dev)
        out[label] = str(p)
    return out


def limits(settings: dict) -> tuple[float, float]:
    a = settings.get("agent", {})
    return float(a.get("min_free_disk_gb", 30)), float(a.get("min_free_ram_gb", 8))


def snapshot(settings: dict) -> dict:
    """For the dashboard's status box."""
    disk_min, ram_min = limits(settings)
    disks = [{"label": k, "path": p, "free_gb": disk_free(p)} for k, p in _paths(settings).items()]
    r = ram()
    low = [f"{d['label']} disk {d['free_gb']} GB free" for d in disks if d["free_gb"] < disk_min]
    if r["available"] is not None and r["available"] < ram_min:
        low.append(f"RAM {r['available']} GB available")
    return {"disks": disks, "ram": r, "min_free_disk_gb": disk_min, "min_free_ram_gb": ram_min, "low": low}


def problems(settings: dict, running: bool = False) -> list[str]:
    """Empty when there is room. `running`: use the halved limits that apply while a job runs."""
    disk_min, ram_min = limits(settings)
    if running:
        disk_min, ram_min = disk_min / 2, ram_min / 2
    out = []
    for label, p in _paths(settings).items():
        free = disk_free(p)
        if free < disk_min:
            out.append(f"only {free} GB free on the disk with {label} ({p}); at least {disk_min:g} GB is needed")
    r = ram()
    if r["available"] is not None and r["available"] < ram_min:
        out.append(f"only {r['available']} GB of RAM available; at least {ram_min:g} GB is needed")
    return out


def require(settings: dict, running: bool = False) -> None:
    p = problems(settings, running)
    if p:
        what = "stopped the running job" if running else "paused before the next job"
        raise ResourceLow(f"{what}: {'; '.join(p)}. Free some space or memory, then press Resume "
                          f"(the limits are in Settings → Agent).")


class Guard:
    """Called often from the ComfyUI wait loop; checks at most every `every` seconds."""

    def __init__(self, settings: dict, every: float = 5.0):
        self.settings, self.every, self.last = settings, every, 0.0

    def __call__(self) -> str | None:
        now = time.monotonic()
        if now - self.last < self.every:
            return None
        self.last = now
        p = problems(self.settings, running=True)
        return "; ".join(p) if p else None
