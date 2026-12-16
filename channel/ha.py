"""Home Assistant on 245: the PC plug automations always mirror the current schedules of every channel.

`plan()` says what should be there: one switch-on per distinct time (job time minus `schedule.ha_lead_min`) and one switch-off webhook
per job. `sync()` rewrites the PC plug automations (ids `pc_plug_*`, except the manual `pc_plug_on_now`) in HA's automations.yaml over
ssh, leaves every other automation as it is, checks the config and reloads HA (with a saved token) or restarts its container. Nothing is
touched when the file already matches. A webhook id never changes while its URL file exists, so the job scripts keep working.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import secrets as pysecrets
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import paths, registry, schedule, settings, timers

WD = timers.WD
MANUAL = "pc_plug_on_now"
SWITCH = "switch.pc_smart_plug"
FILM_DOC = Path("/root/temp/pc-agent-notify-home-assistant.md")           # run_daily.sh reads its webhook from here
HOOK = re.compile(r"https?://[^\s\"']+/api/webhook/([A-Za-z0-9_]+)")
_lock = threading.Lock()


class HAError(RuntimeError):
    pass


def _main():
    """Home Assistant and the lead time are set once, in the main channel."""
    return paths.use(paths.MAIN_DATA)


def config() -> dict:
    with _main():
        return {**settings.get("ha"), "lead": int(settings.get("schedule.ha_lead_min", 5))}


# ---- webhooks ----------------------------------------------------------------------------------------------------------
def _url_file(key: str) -> Path:
    name = {"film": FILM_DOC.name, "evening": "pc-evening-webhook.url", "oneoff": "pc-oneoff-webhook.url"}.get(key, f"pc-{key}-webhook.url")
    return timers.WEBHOOK_DIR / name


def webhook(key: str, cfg: dict, create: bool = False) -> str:
    """The switch-off URL of a job, '' when there is none yet. `create` makes the URL file (never for the film job's document)."""
    f = _url_file(key)
    try:
        m = HOOK.search(f.read_text(encoding="utf-8"))
    except OSError:
        m = None
    if m:
        return m.group(0)
    if not create:
        return ""
    if key == "film":
        raise HAError(f"the morning job's webhook URL is missing from {f}")
    url = f"{cfg['url'].rstrip('/')}/api/webhook/pc_{re.sub(r'[^a-z0-9]+', '_', key)}_job_done_{pysecrets.token_hex(12)}"
    f.touch(mode=0o600)
    f.write_text(url + "\n", encoding="utf-8")
    f.chmod(0o600)
    return url


# ---- what should be there ------------------------------------------------------------------------------------------------
def _minus(hhmm: str, minutes: int) -> str:
    h, m = map(int, hhmm.split(":"))
    t = (h * 60 + m - minutes) % (24 * 60)
    return f"{t // 60:02d}:{t % 60:02d}"


def _job(key: str, label: str, at: str, days: list[str], lead: int, date: str = "") -> dict:
    on = _minus(at, lead)
    if on > at and days:                                    # the switch-on falls on the evening before
        days = [WD[(WD.index(d) - 1) % 7] for d in days]
    return {"key": key, "label": label, "time": at, "on": on, "days": [d for d in WD if d in days], "date": date}


def _reposts(lead: int, now: dt.datetime) -> list[dict]:
    """Posts rescheduled from the dashboard that are still to come."""
    out = []
    for f in sorted(timers.UNIT_DIR.glob("*-repost-*.timer")):
        m = re.search(r"^OnCalendar=(\d{4}-\d\d-\d\d \d\d:\d\d)", f.read_text(encoding="utf-8"), re.M)
        if not m:
            continue
        when = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
        if when <= now:
            continue
        cid = f.name.split("-repost-")[0]
        key = "oneoff" if cid == "hahakids" else cid.removeprefix("mmchan-")
        on = when - dt.timedelta(minutes=lead)
        out.append({"key": key, "label": f"{'hahakidstamil' if key == 'oneoff' else key}: rescheduled post", "time": f"{when:%H:%M}",
                    "on": f"{on:%H:%M}", "days": [], "date": f"{on:%Y-%m-%d}"})
    return out


def jobs(now: dt.datetime | None = None) -> list[dict]:
    """Every job the PC has to be woken for, over all channels."""
    lead = config()["lead"]
    with _main():
        s = settings.get("schedule")
        two = timers.two_film_days()
    out = [_job("film", "hahakidstamil: film", s["film_time"], WD, lead), _job("evening", "hahakidstamil: post", s["evening_time"], WD, lead)]
    if two:
        out.append(_job("oneoff", "hahakidstamil: second post", s["noon_time"], two, lead))
    for c in registry.channels():
        if c["main"]:
            continue
        with paths.use(registry.folder(c["id"])):
            post_days, sc, m = settings.get("schedule.post_days", []), settings.get("schedule"), settings.get("making", {})
            second = schedule.two_post_days()
        if post_days:
            out.append(_job(c["id"], f"{c['name']}: post", sc["evening_time"], post_days, lead))
        if second:
            out.append(_job(c["id"], f"{c['name']}: second post", sc["noon_time"], second, lead))
        if m.get("when") == "time" and m.get("days"):
            out.append(_job(c["id"], f"{c['name']}: film", m["time"], m["days"], lead))
    return out + _reposts(lead, now or dt.datetime.now())


def plan(create: bool = False) -> list[dict]:
    """jobs() with each job's switch-off URL."""
    cfg = config()
    return [{**j, "webhook": webhook(j["key"], cfg, create)} for j in jobs()]


# ---- the YAML ------------------------------------------------------------------------------------------------------------
def _on_blocks(rows: list[dict]) -> list[str]:
    slots: dict[tuple[str, str], dict] = {}
    for j in rows:
        s = slots.setdefault((j["date"], j["on"]), {"days": set(), "labels": []})
        s["days"] |= set(j["days"])
        s["labels"].append(f"{j['label']} at {j['time']}")
    out = []
    for (date, on), s in sorted(slots.items()):
        ident = f"pc_plug_on_{date.replace('-', '')}_{on.replace(':', '')}" if date else f"pc_plug_on_{on.replace(':', '')}"
        cond = ""
        if date:
            cond = f"  conditions:\n    - condition: template\n      value_template: \"{{{{ now().date().isoformat() == '{date}' }}}}\"\n"
        elif len(s["days"]) < 7:
            cond = f"  conditions:\n    - condition: time\n      weekday: [{', '.join(d for d in WD if d in s['days'])}]\n"
        out.append(f"- id: {ident}\n  alias: {json.dumps(f'PC plug - switch on at {on}' + (f' on {date}' if date else ''))}\n"
                   f"  description: {json.dumps('For ' + '; '.join(s['labels']) + '. Written by the Movie Maker dashboard.')}\n"
                   f"  triggers:\n    - trigger: time\n      at: \"{on}:00\"\n{cond}"
                   f"  actions:\n    - action: switch.turn_on\n      target:\n        entity_id: {SWITCH}\n  mode: single\n")
    return out


def _off_block(key: str, url: str) -> str:
    wid = url.rstrip("/").rsplit("/", 1)[-1]
    return (f"- id: pc_plug_off_{re.sub(r'[^a-z0-9]+', '_', key)}\n  alias: {json.dumps(f'PC plug - switch off 1 min after the {key} job is done')}\n"
            f"  triggers:\n    - trigger: webhook\n      webhook_id: {wid}\n      allowed_methods:\n        - POST\n      local_only: true\n"
            f"  actions:\n    - delay: \"00:01:00\"\n    - action: switch.turn_off\n      target:\n        entity_id: {SWITCH}\n"
            f"  mode: single\n  max_exceeded: silent\n")


def rewrite(old: str, rows: list[dict], cfg: dict) -> str:
    """`old` with its PC plug automations replaced by the ones `rows` (a plan with URLs) needs."""
    head, *blocks = re.split(r"(?m)^(?=- )", old)
    keep = []
    for b in blocks:
        m = re.search(r"(?m)^(?:- |  )id:\s*['\"]?([\w-]+)", b)
        if not m or not m.group(1).startswith("pc_plug_") or m.group(1) == MANUAL:
            keep.append(b.rstrip() + "\n")
    # the main channel's three webhooks are always there: a rescheduled or hand-started run may need them
    hooks = {k: webhook(k, cfg, True) for k in ("film", "evening", "oneoff")}
    hooks.update({j["key"]: j["webhook"] for j in rows})
    return head + "".join(keep) + "".join(_on_blocks(rows)) + "".join(_off_block(k, u) for k, u in sorted(hooks.items()))


# ---- talking to 245 ------------------------------------------------------------------------------------------------------
def _ssh(cfg: dict, cmd: str, stdin: str | None = None) -> str:
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", cfg["host"], cmd],
                           input=stdin, capture_output=True, text=True, timeout=240)
    except (OSError, subprocess.SubprocessError) as e:
        raise HAError(f"cannot reach {cfg['host']}: {e}") from e
    if r.returncode != 0:
        raise HAError(f"{cfg['host']}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _where(cfg: dict) -> tuple[str, str]:
    if not re.match(r"^[\w.-]+@[\w.-]+$", cfg["host"]) or not re.match(r"^/[\w./-]+$", cfg["config_dir"]) or not re.match(r"^[\w.-]+$", cfg["container"]):
        raise HAError("the Home Assistant host (user@address), config folder or container name is not valid")
    return f"{cfg['config_dir'].rstrip('/')}/automations.yaml", cfg["container"]


def _reload(cfg: dict) -> str:
    with _main():
        token = settings.secret("ha_token")
    if token:
        req = urllib.request.Request(cfg["url"].rstrip("/") + "/api/services/automation/reload", method="POST", data=b"{}",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=30).read()
            return "automations reloaded"
        except (urllib.error.URLError, OSError):
            pass
    _ssh(cfg, f"docker restart {cfg['container']} >/dev/null")
    return "Home Assistant restarted"


def test() -> dict:
    cfg = config()
    path, container = _where(cfg)
    _ssh(cfg, f"test -w {path} && docker inspect {container} >/dev/null")
    return {"ok": True, "detail": f"ssh to {cfg['host']} works; {path} is writable"}


def sync() -> dict:
    """Make 245 match the schedules. {"ok", "changed", "detail", "jobs"} or {"ok": False, "skipped"} when switched off."""
    cfg = config()
    if not cfg["enabled"]:
        return {"ok": False, "skipped": "Home Assistant sync is off", "jobs": []}
    path, container = _where(cfg)
    with _lock:
        rows = plan(create=True)
        old = _ssh(cfg, f"cat {path}")
        new = rewrite(old, rows, cfg)
        if new == old:
            return {"ok": True, "changed": False, "detail": "Home Assistant already matches the schedules", "jobs": rows}
        backup = f"{path}.bak-sync-{time.strftime('%Y%m%d_%H%M%S')}"
        _ssh(cfg, f"cp -p {path} {backup} && cat > {path}", new)
        try:
            _ssh(cfg, f"docker exec {container} python -m homeassistant --script check_config -c /config")
        except HAError:
            _ssh(cfg, f"cp -p {backup} {path}")
            raise HAError("Home Assistant rejected the new automations; the old file is back in place") from None
        how = _reload(cfg)
    return {"ok": True, "changed": True, "detail": f"updated; {how}", "jobs": rows}


def sync_quietly() -> dict:
    """For callers whose own work is done already: an error is reported, never raised."""
    try:
        return sync()
    except (HAError, OSError, ValueError) as e:
        return {"ok": False, "error": str(e)[:400], "jobs": []}
