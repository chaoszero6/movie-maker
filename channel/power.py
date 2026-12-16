"""Switching the PC off after a job Home Assistant woke it for, without cutting another job off.

The job scripts call `python -m channel power-wait` first. It waits while another channel job is running or a job timer is due within
SOON_S. A job that is itself waiting here leaves a marker, so two finished jobs never wait for each other.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

from . import paths

SOON_S = 30 * 60
CAP_S = 12 * 3600
JOB_UNITS = ("hahakids-*", "mmchan-*")


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def own_unit() -> str:
    try:
        m = re.search(r"/([^/\n]+)\.service\s*$", Path("/proc/self/cgroup").read_text())
    except OSError:
        return ""
    return m.group(1) if m else ""


def _boot() -> float:
    return time.time() - float(Path("/proc/uptime").read_text().split()[0])


def _marker(unit: str) -> Path:
    return paths.CHANNELS / "powering-off" / (unit or "manual")


def busy(own: str) -> list[str]:
    """What has to finish before the power goes: other running jobs, and jobs about to start."""
    out = []
    for ln in _run("systemctl", "list-units", "--type=service", "--state=active,activating", "--plain", "--no-legend", *JOB_UNITS).splitlines():
        unit = ln.split()[0].removesuffix(".service")
        m = _marker(unit)
        if unit != own and not (m.is_file() and m.stat().st_mtime >= _boot()):
            out.append(unit)
    try:
        rows = json.loads(_run("systemctl", "list-timers", *JOB_UNITS, "--all", "--output=json", "--no-pager") or "[]")
    except ValueError:
        rows = []
    for r in rows:
        unit, nxt = str(r.get("unit", "")).removesuffix(".timer"), (r.get("next") or 0) / 1e6
        if unit != own and nxt and 0 < nxt - time.time() <= SOON_S:
            out.append(unit + " (due soon)")
    return out


def wait(say=print, poll_s: float = 30) -> None:
    own = own_unit()
    m = _marker(own)
    m.parent.mkdir(parents=True, exist_ok=True)
    m.touch()
    end, told = time.time() + CAP_S, None
    while (b := busy(own)) and time.time() < end:
        if b != told:
            say("waiting before the power-off for: " + ", ".join(b))
            told = b
        time.sleep(poll_s)


def off_if_woken(at: str, url: str, ok: bool, say=print) -> bool:
    """For a job written in Python: if the PC booted for the job time `at` (HH:MM, today), tell Home Assistant and switch off."""
    due = time.mktime(time.strptime(time.strftime("%F ") + at, "%Y-%m-%d %H:%M"))
    if not url or not due - 15 * 60 <= _boot() <= due + 5 * 60:
        return False
    wait(say)
    _run("/usr/local/sbin/claude-desktop-clean-stop.sh")
    body = json.dumps({"status": "success" if ok else "failed"}).encode()
    for _ in range(10):
        try:
            urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"}), timeout=10)
            say("Home Assistant notified; powering off")
            break
        except OSError:
            time.sleep(30)
    else:
        say("Home Assistant notify failed; powering off anyway (the plug stays on)")
    _run("bash", "/root/desktop/switch-off.sh")
    return True
