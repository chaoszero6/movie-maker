"""Home Assistant REST: keep the PC's power-on times (input_datetime helpers) in step with the schedule.

Disabled until the owner has made the helpers and pasted a long-lived token (docs/channel/runbook/home-assistant.md).
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.request

from . import settings


class HAError(RuntimeError):
    pass


def _call(method: str, path: str, body: dict | None = None) -> dict | list:
    cfg = settings.get("ha")
    token = settings.secret("ha_token")
    if not token:
        raise HAError("no Home Assistant token (Channel → Settings → Home Assistant)")
    req = urllib.request.Request(cfg["url"].rstrip("/") + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise HAError(f"Home Assistant answered HTTP {e.code} for {path}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise HAError(f"cannot reach Home Assistant: {e}") from e


def test() -> dict:
    d = _call("GET", "/api/")
    return {"ok": True, "detail": str(d.get("message", "connected"))}


def _set(entity: str, **fields) -> None:
    _call("POST", "/api/services/input_datetime/set_datetime", {"entity_id": entity, **fields})


def _minus(hhmm: str, minutes: int) -> str:
    h, m = map(int, hhmm.split(":"))
    t = (h * 60 + m - minutes) % (24 * 60)
    return f"{t // 60:02d}:{t % 60:02d}:00"


def sync() -> dict:
    """Set film/evening/noon helpers to (job time - lead). Returns what was sent, or why nothing was."""
    cfg = settings.load()
    if not cfg["ha"]["enabled"]:
        return {"ok": False, "skipped": "Home Assistant sync is off", "sent": {}}
    lead = int(cfg["schedule"]["ha_lead_min"])
    sent = {}
    for job, key in (("film", "film_time"), ("evening", "evening_time"), ("noon", "noon_time")):
        t = _minus(cfg["schedule"][key], lead)
        _set(cfg["ha"]["helpers"][job], time=t)
        sent[cfg["ha"]["helpers"][job]] = t
    return {"ok": True, "sent": sent}


def oneoff(when: dt.datetime) -> dict:
    cfg = settings.load()
    if not cfg["ha"]["enabled"]:
        return {"ok": False, "skipped": "Home Assistant sync is off"}
    lead = int(cfg["schedule"]["ha_lead_min"])
    t = when - dt.timedelta(minutes=lead)
    _set(cfg["ha"]["helpers"]["oneoff"], date=t.strftime("%Y-%m-%d"), time=t.strftime("%H:%M:%S"))
    return {"ok": True, "sent": t.strftime("%Y-%m-%d %H:%M:%S")}
