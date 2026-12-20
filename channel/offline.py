"""Offline operation for the channels: the film jobs run with no internet, on the local models only.

Settings (`offline` in data/channel/settings.json, editable in the Channel tab → Settings → Offline):
  mode          auto  (default) internet is checked when a job starts; no internet = offline for that run
                on    always offline: the local llm-manager does every AI step, the internet is never used
                off   today's behaviour: the 04:00 job waits for the internet and the Claude steps need it
  model         llm-manager model id for text (writing, titles, the analyst, healer and checks)
  vision_model  llm-manager model id for requests with pictures (frame review)

While offline, every LLM role (llm.role_cfg) is answered by the local llm-manager (`llm.cfg_for`), the 04:00 job skips its
Claude-only steps and runs the Tamil check and the frame review with the local model (dsh), and the LAN (192.168.0.245, the
server that keeps the films) is still required. Posting needs the internet and is not changed by this module.

The shell jobs call `python -m channel network-gate` once at the start; it prints `online` or `offline` and sets the run's
answer in CHANNEL_OFFLINE for every later `python -m channel` call, so one run never mixes the two.
"""
from __future__ import annotations

import os
import subprocess
import time
import urllib.error
import urllib.request

from . import settings

MODES = ("auto", "on", "off")
PROBE_URL = "https://api.anthropic.com"          # any HTTP answer counts as the internet being up
LAN_HOST = "192.168.0.245"                       # the server that keeps the films and receives the webhook
CACHE_S = 60                                     # auto mode: how long one internet answer is trusted in a process

_cache: tuple[float, bool] | None = None


class NetworkDown(RuntimeError):
    """The job cannot run: the LAN is down, or the internet is needed (mode off) and is down."""


def mode() -> str:
    m = str(settings.get("offline.mode", "auto") or "auto")
    return m if m in MODES else "auto"


def internet_up(timeout: float = 8) -> bool:
    try:
        urllib.request.urlopen(PROBE_URL, timeout=timeout)
        return True
    except urllib.error.HTTPError:            # the server answered (an error page is still an answer)
        return True
    except Exception:                          # noqa: BLE001  no route, DNS failure, timeout
        return False


def lan_up() -> bool:
    try:
        return subprocess.run(["ping", "-c1", "-W2", LAN_HOST], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def active() -> bool:
    """True when this run must use the local models only."""
    global _cache
    env = os.environ.get("CHANNEL_OFFLINE", "")
    if env in ("0", "1"):                      # set by the job's network gate: the whole run agrees
        return env == "1"
    m = mode()
    if m == "on":
        return True
    if m == "off":
        return False
    now = time.time()
    if _cache is None or now - _cache[0] > CACHE_S:
        _cache = (now, not internet_up())
    return _cache[1]


def gate(tries: int = 20, wait_s: float = 30) -> str:
    """Wait for the network a job needs. Returns "online" or "offline"; raises NetworkDown when the job cannot run.

    on   : the LAN only, at once (offline by design)
    off  : the LAN and the internet, else it fails after `tries` (today's rule)
    auto : both if they come within `tries`; else offline when the LAN is up (the film is still made and copied to the LAN)
    """
    m = mode()
    for i in range(tries):
        lan = lan_up()
        if m == "on":
            if lan:
                return "offline"
        elif lan and internet_up():
            return "online"
        if i < tries - 1:
            time.sleep(wait_s)
    if m == "auto" and lan_up():
        return "offline"
    raise NetworkDown("the LAN is down" if not lan_up() else "the internet is down (offline mode is off)")


def status() -> dict:
    lan = lan_up()
    net = internet_up()
    return {"mode": mode(), "model": str(settings.get("offline.model", "")), "vision_model": str(settings.get("offline.vision_model", "")),
            "internet": net, "lan": lan, "active_now": active()}
