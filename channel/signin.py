"""When the Claude sign-ins end, for the dashboard: the PC's own (story writer, SEO) and the browser container's (every post).

Only `loggedIn` and `loginExpiresAt` of `claude auth status` are kept; a sign-in can't be renewed past that date by using it.
The container's last known answer is kept in data/channels/signin.json, for when the container is stopped.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime

from . import browser, paths

FRESH_S, WARN_DAYS = 300, 5
CONTAINER_CLAUDE = "/home/agent/.local/bin/claude"
PLACES = (
    ("host", "This PC (story ideas, SEO)", [shutil.which("claude") or "/root/.local/bin/claude", "auth", "status"], "claude auth login"),
    ("browser", "Browser container (posting)", ["docker", "exec", "-u", "agent", browser.CONTAINER, CONTAINER_CLAUDE, "auth", "status"],
     f"docker exec -it -u agent {browser.CONTAINER} {CONTAINER_CLAUDE} auth login"),
)


def _ask(cmd: list[str]) -> dict | None:
    """{"logged_in", "expires"} or None when it can't be asked (container stopped, no claude)."""
    try:
        d = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout)
        return {"logged_in": bool(d["loggedIn"]), "expires": str(d.get("loginExpiresAt") or "")}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def level(logged_in: bool, expires: str, now: float) -> tuple[str, float | None]:
    """('expired' | 'soon' | 'ok', days left or None when no date is known)."""
    try:
        days = (datetime.fromisoformat(expires.replace("Z", "+00:00")).timestamp() - now) / 86400
    except ValueError:
        days = None
    if not logged_in or (days is not None and days <= 0):
        return "expired", days
    return ("soon" if days is not None and days <= WARN_DAYS else "ok"), days


def status(now: float | None = None) -> list[dict]:
    now = now or time.time()
    f = paths.CHANNELS / "signin.json"
    try:
        kept = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    out, changed = [], False
    for key, label, cmd, fix in PLACES:
        row = kept.get(key)
        if not row or now - row.get("at", 0) > FRESH_S:
            new = _ask(cmd)
            if new:
                row, changed = {**new, "at": now}, True
                kept[key] = row
        if not row:
            continue
        lv, days = level(row["logged_in"], row["expires"], now)
        out.append({"key": key, "label": label, "fix": fix, "expires": row["expires"], "level": lv,
                    "days": None if days is None else int(days), "checked": time.strftime("%F %H:%M", time.localtime(row["at"]))})
    if changed:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(kept), encoding="utf-8")
    return out
