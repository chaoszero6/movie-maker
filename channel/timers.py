"""systemd timers from settings, the time windows the scripts use, and one-off repost timers.

The main channel has three timers (hahakids-*). Another channel has one, mmchan-<id>-post, and only while its schedule names days."""
from __future__ import annotations

import datetime as dt
import difflib
import subprocess
import time
from pathlib import Path

from . import paths, registry, settings, status

UNIT_DIR = Path("/etc/systemd/system")
WEBHOOK_DIR = Path("/root/temp")                    # the Home Assistant switch-off webhooks (root-only files)
SERVICES = {"film": "hahakids-daily-film", "evening": "hahakids-evening-post", "noon": "hahakids-noon-post"}
TIME_KEY = {"film": "film_time", "evening": "evening_time", "noon": "noon_time"}
DESC = {"film": "Haha Kids Tamil daily film at {t} (PC powered on by Home Assistant at {ha})",
        "evening": "Haha Kids Tamil evening post at {t} (PC powered on by Home Assistant shortly before)",
        "noon": "Haha Kids Tamil weekend post at {t} on {days} (PC powered on by Home Assistant shortly before)"}
# (run_from, run_until, boot_from, boot_to) as minute offsets from the job time; None = no limit. They reproduce the old constants:
# film 03:50-04:30 boot, start allowed until 05:00; evening 19:15-19:35 boot, until 20:30; noon 12:10-12:50 boot, 12:30-13:35.
OFFSETS = {"film": (None, 60, -10, 30), "evening": (None, 60, -15, 5), "noon": (-5, 60, -25, 15)}
WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _hhmm_add(t: str, minutes: int) -> str:
    h, m = map(int, t.split(":"))
    total = max(0, min(24 * 60 - 1, h * 60 + m + minutes))
    return f"{total // 60:02d}:{total % 60:02d}"


def window(job: str) -> dict:
    t = settings.get(f"schedule.{TIME_KEY[job]}")
    rf, ru, bf, bt = OFFSETS[job]
    # Another channel has one audience-neutral post a day: with the PC switched on late it still goes out that day.
    late = not paths.is_main() and job in ("evening", "noon")
    return {"time": t, "run_from": "00:00" if rf is None else _hhmm_add(t, rf), "run_until": "23:30" if late else _hhmm_add(t, ru),
            "boot_from": _hhmm_add(t, bf), "boot_to": _hhmm_add(t, bt)}


def films_today(day: str) -> int:
    from . import schedule
    return schedule.films_on(day)


def two_film_days() -> list[str]:
    fpd = settings.get("schedule.films_per_day")
    return [d for d in WD if fpd.get(d) == 2]


def post_unit() -> str:
    """The unit (without suffix) that posts the current channel's film of the day."""
    return SERVICES["evening"] if paths.is_main() else status.unit_prefix() + "post"


def _env_lines() -> str:
    return "" if paths.is_main() else f"Environment=CHANNEL_DATA={paths.DATA}\n"


def noon_unit() -> str:
    return status.unit_prefix() + "noon"


def film_unit() -> str:
    """The unit (without suffix) that makes the film of a channel other than the main one (channel/making.py)."""
    return status.unit_prefix() + "film"


def _other() -> dict[str, str]:
    """The timers and services of a channel other than the main one: the post while posting days are chosen, the film while film making is
    on (its timer only with a set time; after_main is started by run_daily.sh). Empty while neither is on."""
    out: dict[str, str] = {}
    name = registry.current()["name"].replace("%", "")
    days = [d for d in WD if d in settings.get("schedule.post_days", [])]
    if days:
        t = settings.get("schedule.evening_time")
        # Home Assistant wakes the PC for this post: a slow boot past the time must still run it (the script has its own time window)
        late = "true" if (WEBHOOK_DIR / f"pc-{registry.current()['id']}-webhook.url").is_file() else "false"
        out[f"{post_unit()}.timer"] = (f"[Unit]\nDescription={name}: post at {t} on {', '.join(days)}\n\n[Timer]\nOnCalendar={','.join(d.capitalize() for d in days)} *-*-* {t}:00\n"
                                       f"Persistent={late}\nAccuracySec=1s\n\n[Install]\nWantedBy=timers.target\n")
        out[f"{post_unit()}.service"] = (f"[Unit]\nDescription={name}: post the next film\nAfter=network-online.target docker.service\nWants=network-online.target\n\n[Service]\n"
                                         f"Type=oneshot\nUser=root\nEnvironment=HOME=/root\n{_env_lines()}WorkingDirectory={paths.DATA}\n"
                                         f"ExecStart=/bin/bash {paths.CODE}/jobs/daily/post_evening.sh\nTimeoutStartSec=infinity\n")
    from . import schedule
    two = schedule.two_post_days()
    if two:
        t = settings.get("schedule.noon_time")
        late = "true" if (WEBHOOK_DIR / f"pc-{registry.current()['id']}-webhook.url").is_file() else "false"
        out[f"{noon_unit()}.timer"] = (f"[Unit]\nDescription={name}: second post at {t} on {', '.join(two)}\n\n[Timer]\nOnCalendar={','.join(d.capitalize() for d in two)} *-*-* {t}:00\n"
                                       f"Persistent={late}\nAccuracySec=1s\n\n[Install]\nWantedBy=timers.target\n")
        out[f"{noon_unit()}.service"] = (f"[Unit]\nDescription={name}: post the day's second film\nAfter=network-online.target docker.service\nWants=network-online.target\n\n[Service]\n"
                                         f"Type=oneshot\nUser=root\nEnvironment=HOME=/root\n{_env_lines()}Environment=POST_SLOT=noon\nWorkingDirectory={paths.DATA}\n"
                                         f"ExecStart=/bin/bash {paths.CODE}/jobs/daily/post_evening.sh\nTimeoutStartSec=infinity\n")
    m = settings.get("making", {})
    if m.get("when") in ("after_main", "time"):
        how = "after hahakidstamil's 04:00 job" if m["when"] == "after_main" else f"at {m['time']}"
        out[f"{film_unit()}.service"] = (f"[Unit]\nDescription={name}: make the next film ({how})\nAfter=network-online.target movie-maker.service\nWants=network-online.target\n\n[Service]\n"
                                         f"Type=oneshot\nUser=root\nEnvironment=HOME=/root\n{_env_lines()}Environment=PYTHONPATH={paths.REPO}\n"
                                         f"WorkingDirectory={paths.DATA}\nExecStart=/usr/bin/python3 -m channel make-film\nTimeoutStartSec=infinity\n")
        fdays = [d for d in WD if d in m.get("days", [])]
        if m["when"] == "time" and fdays:
            out[f"{film_unit()}.timer"] = (f"[Unit]\nDescription={name}: make a film at {m['time']} on {', '.join(fdays)}\n\n[Timer]\n"
                                           f"OnCalendar={','.join(d.capitalize() for d in fdays)} *-*-* {m['time']}:00\nPersistent=false\nAccuracySec=1s\n\n"
                                           f"[Install]\nWantedBy=timers.target\n")
    return out


def _own_timers() -> list[str]:
    return [f"{post_unit()}.timer", f"{noon_unit()}.timer", f"{film_unit()}.timer"]


def render() -> dict[str, str]:
    """{unit file name: text} for the channel's timers."""
    if not paths.is_main():
        return _other()
    out = {}
    for job in ("film", "evening", "noon"):
        t = settings.get(f"schedule.{TIME_KEY[job]}")
        if job == "noon":
            days = two_film_days()
            cal = f"{','.join(d.capitalize() for d in days)} *-*-* {t}:00" if days else "2099-01-01 00:00:00"   # never fires
            full = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
            desc = DESC[job].format(t=t, days=" and ".join(full[d] for d in days) or "no day")
        else:
            lead = int(settings.get("schedule.ha_lead_min", 5))
            cal, desc = f"*-*-* {t}:00", DESC[job].format(t=t, ha=_hhmm_add(t, -lead))
        out[f"{SERVICES[job]}.timer"] = (f"[Unit]\nDescription={desc}\n\n[Timer]\nOnCalendar={cal}\nPersistent=true\nAccuracySec=1s\n\n"
                                         f"[Install]\nWantedBy=timers.target\n")
    return out


def diff() -> list[dict]:
    res = []
    for name, text in render().items():
        f = UNIT_DIR / name
        cur = f.read_text(encoding="utf-8") if f.is_file() else ""
        if cur != text:
            res.append({"unit": name, "diff": "".join(difflib.unified_diff(cur.splitlines(True), text.splitlines(True), "current", "new"))})
    if not paths.is_main():
        new = render()
        for name in _own_timers():
            if name not in new and _enabled(name):
                why = {f"{post_unit()}.timer": "no posting days are chosen", f"{noon_unit()}.timer": "no day has two posts"}.get(name, "film making is off or has no set time")
                res.append({"unit": name, "diff": f"the timer is switched off: {why}\n"})
    return res


def _enabled(name: str | None = None) -> bool:
    """Is this timer of the channel (default: its post timer) switched on in systemd?"""
    f = UNIT_DIR / (name or f"{post_unit()}.timer")
    return f.is_file() and subprocess.run(["systemctl", "is-enabled", "--quiet", f.name], capture_output=True, timeout=20).returncode == 0


def switch_off() -> None:
    """Stop the timers of a channel other than the main one (its unit files stay)."""
    if paths.is_main():
        return
    for name in _own_timers():
        if _enabled(name):
            _sh("systemctl", "disable", "--now", name)


def _sh(*cmd: str) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def apply() -> dict:
    changed = diff()
    if not changed:
        return {"changed": [], "note": "the timers already match the settings"}
    if not paths.is_main():
        new = render()
        for name, text in new.items():
            (UNIT_DIR / name).write_text(text, encoding="utf-8")
        _sh("systemctl", "daemon-reload")
        for name in _own_timers():
            if name in new:
                _sh("systemctl", "enable", name)
                _sh("systemctl", "restart", name)
            elif _enabled(name):
                _sh("systemctl", "disable", "--now", name)
        return {"changed": [c["unit"] for c in changed], "diff": changed}
    stamp = time.strftime("%Y%m%d")
    for c in changed:
        f = UNIT_DIR / c["unit"]
        if f.is_file() and not f.with_name(f.name + f".bak-{stamp}-channel").exists():
            f.with_name(f.name + f".bak-{stamp}-channel").write_bytes(f.read_bytes())
        f.write_text(render()[c["unit"]], encoding="utf-8")
        (paths.CODE / "jobs" / "systemd" / c["unit"]).write_text(render()[c["unit"]], encoding="utf-8")
    _sh("systemctl", "daemon-reload")
    for c in changed:
        _sh("systemctl", "restart", c["unit"])
    return {"changed": [c["unit"] for c in changed], "diff": changed}


# ---- one-off repost of a failed or missed posting run -----------------------------------------------------------------
def repost_units(day: str, slot: str, at: str) -> dict[str, str]:
    """`at` = 'YYYY-MM-DD HH:MM'. The run is post_evening.sh for that day's film (slot evening|noon), forced, posting only what is missing."""
    dt.date.fromisoformat(day)
    when = dt.datetime.strptime(at, "%Y-%m-%d %H:%M")
    if slot not in ("evening", "noon"):
        raise ValueError("slot must be evening or noon")
    name = f"{status.unit_prefix()}repost-{day}-{slot}"
    who = "Haha Kids Tamil" if paths.is_main() else registry.current()["name"].replace("%", "")
    svc = (f"[Unit]\nDescription={who} repost of the {day} {slot} film (rescheduled from the dashboard)\n"
           f"After=network-online.target docker.service\nWants=network-online.target\n\n[Service]\nType=oneshot\nUser=root\n"
           f"Environment=HOME=/root\n{_env_lines()}Environment=POST_SLOT={slot}\nEnvironment=REPOST_DAY={day}\nEnvironment=REPOST_AT={when:%Y-%m-%dT%H:%M}\n"
           f"Environment=FORCE_RUN=1\nWorkingDirectory={paths.DATA}\nExecStart=/bin/bash {paths.CODE}/jobs/daily/post_evening.sh\n"
           f"TimeoutStartSec=infinity\n")
    tim = (f"[Unit]\nDescription=Repost of the {day} {slot} film at {at}\n\n[Timer]\nOnCalendar={when:%Y-%m-%d %H:%M}:00\nPersistent=false\n"
           f"AccuracySec=1s\n\n[Install]\nWantedBy=timers.target\n")
    return {f"{name}.service": svc, f"{name}.timer": tim}


def schedule_repost(day: str, slot: str, at: str) -> dict:
    when = dt.datetime.strptime(at, "%Y-%m-%d %H:%M")
    if when < dt.datetime.now() + dt.timedelta(minutes=1):
        raise ValueError("pick a time in the future")
    units = repost_units(day, slot, at)
    for name, text in units.items():
        (UNIT_DIR / name).write_text(text, encoding="utf-8")
    _sh("systemctl", "daemon-reload")
    _sh("systemctl", "enable", "--now", f"{status.unit_prefix()}repost-{day}-{slot}.timer")
    with open(paths.REPOSTS_LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%F %T')} scheduled {day} {slot} at {at}\n")
    return {"unit": f"{status.unit_prefix()}repost-{day}-{slot}.timer", "at": at}


def retry_now(day: str, slot: str) -> dict:
    """Start the repost service at once (it runs even if the posting time has passed)."""
    name = f"{status.unit_prefix()}repost-{day}-{slot}"
    units = repost_units(day, slot, (dt.datetime.now() + dt.timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M"))
    if not paths.is_main():          # "Post now" from someone at the PC: a fresh boot must not look like a Home Assistant one
        units[f"{name}.service"] = units[f"{name}.service"].replace("Environment=FORCE_RUN=1\n", "Environment=FORCE_RUN=1\nEnvironment=FORCE_HA_BOOT=0\n")
    (UNIT_DIR / f"{name}.service").write_text(units[f"{name}.service"], encoding="utf-8")
    _sh("systemctl", "daemon-reload")
    _sh("systemctl", "start", "--no-block", f"{name}.service")
    state = ""
    for _ in range(8):                                        # --no-block hides a start that fails: look for up to 4 s
        time.sleep(0.5)
        out = subprocess.run(["systemctl", "show", f"{name}.service", "-p", "ActiveState,Result,ExecMainStatus", "--no-pager"],
                             capture_output=True, text=True, timeout=10).stdout
        kv = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
        state = kv.get("ActiveState", "")
        if state == "failed":
            raise RuntimeError(f"the run could not start (systemd result: {kv.get('Result')}, exit {kv.get('ExecMainStatus')}); see: journalctl -u {name}.service")
        if state in ("active", "activating"):
            break
    return {"unit": f"{name}.service", "day": day, "slot": slot, "active": state}
