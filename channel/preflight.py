"""Before posting: is the browser signed in to the right Instagram profile, YouTube channel and Pinterest board, and allowed to post?

One container task (extension or X control) that looks at the open account and, when it is another one, switches with the site's own account
switcher, then looks again. It changes nothing else. Result lines: PREFLIGHT {...}. A missing or garbled report counts as FAILED, never as
passed. `block` in a result means: do not post there, because the open account is wrong, unknown or not signed in. An account that is not in
the switcher gives `needs_login`: only the owner can sign in (once, through noVNC). `detect()` lists the accounts Chrome is signed in to so the owner can pick them in the dashboard.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

from . import browser, jobprog, paths, registry, settings

PLATFORMS = ("instagram", "youtube", "pinterest")
NOVNC = "http://192.168.0.207:6080"                      # where the owner signs in once
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
LINE = re.compile(r"(PREFLIGHT|ACCOUNT)\s+(\{.*\})")


def _head() -> str:
    dev = settings.get("accounts.browser.device_id")
    return (f"Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId\n{dev}) "
            "before anything else; never use the Windows browser (the owner's own PC).\n\n"
            "READ-ONLY. Change nothing, publish nothing, delete nothing, reply to nothing. Never type or ask for a password; if a page asks you to "
            "sign in, shows a CAPTCHA, a checkpoint or 'verify it's you', do not try to get past it: report it.\n")


def _run_task(name: str, text: str, timeout: int, mode: str | None = None) -> str:
    ws = paths.WORKSPACE
    (ws / f"{name}.md").write_text(text, encoding="utf-8")
    try:
        os.chown(ws / f"{name}.md", 1000, 1000)
    except OSError:
        pass
    env = paths.env(CHROME_MODE=mode or os.environ.get("CHROME_MODE", "x"))
    jobprog.task(name, env["CHROME_MODE"])
    jobprog.step("browser", "Browser task", "running", f"handed to the browser ({env['CHROME_MODE']} mode); it waits first if the browser is busy")
    subprocess.run(["bash", str(paths.CODE / "jobs" / "youtube" / "chrome_run.sh"), name, str(timeout)], env=env, capture_output=True, timeout=timeout * 3 + 600)
    out = ws / f"{name}.out"
    return out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""


def parse(text: str, tag: str) -> list[dict]:
    rows = []
    for m in LINE.finditer(text.replace("`", "").replace("**", "")):
        if m.group(1) == tag:
            try:
                rows.append(json.loads(m.group(2)))
            except ValueError:
                pass
    return rows


def task_text(platforms: tuple[str, ...]) -> str:
    a = settings.get("accounts")
    parts = [_head(), "The one change you may make here is to switch between accounts that are ALREADY signed in, with the site's own account switcher. Never log an "
             "account out, never add or remove one, never type a user name or a password.\n"
             "Check the accounts below. For each platform open the page, look, and do NOT start posting anything.\n"]
    if "instagram" in platforms:
        parts.append(f"INSTAGRAM: open {a['instagram']['profile_url']} . The logged-in profile must be @{a['instagram']['handle']} (look at your own "
                     f"profile link, not at the page you opened). If another account is active, use the account switcher (More > Switch accounts, or Switch next to the "
                     f"account name on the home page), pick @{a['instagram']['handle']}, reload and look again. If it is not in the list, or Instagram wants a password for "
                     "it, leave everything as it is and report needs_login true. Check the Create (+) entry "
                     "is present and there is no checkpoint, 'suspicious login', 'action blocked' or 'try again later' page.\n")
    if "youtube" in platforms:
        y = a["youtube"]
        who = ", ".join(x for x in (y["handle"], f"id {y['channel_id']}" if y["channel_id"] else "") if x)
        who = f"\"{y['channel_name']}\" ({who})" if y["channel_name"] else who
        parts.append(f"YOUTUBE: open https://studio.youtube.com/{'channel/' + y['channel_id'] if y['channel_id'] else ''} . The channel shown under 'Your channel' (avatar menu) must be "
                     f"{who}. If another channel is active, or Studio says you have no permission, switch with the avatar menu > Switch account: it lists the channels of "
                     "every Google account signed in here, also under other e-mail addresses. Then open Studio again and look again. If the channel is in no list, report "
                     "needs_login true. Read the channel id (UC…) from Studio's address. Check that Create > Upload videos is present and enabled, and that no banner says the "
                     "account must be verified or that you do not have permission.\n")
    if "pinterest" in platforms:
        p = a["pinterest"]
        parts.append(f"PINTEREST: open https://in.pinterest.com/{p['profile']}/ . The logged-in profile must be @{p['profile']}, and the board "
                     f"\"{p['board']}\" must exist and not be archived. Open the Create Pin page (https://in.pinterest.com/pin-creation-tool/) and check it loads.\n")
    parts.append("\nFinish with exactly one line per platform, nothing else on that line, in this form (JSON, true/false):\n"
                 'PREFLIGHT {"platform":"instagram|youtube|pinterest","signed_in":true,"account_seen":"<name or handle you saw>","handle":"<@handle you saw, if any>",'
                 '"channel_id":"<YouTube only: UC…>","matches":true,"switched":false,"needs_login":false,"can_post":true,"detail":"<short reason if anything is false>"}\n'
                 "A sign-in page, a CAPTCHA, a checkpoint or a wrong account means signed_in or matches false. switched is true when you had to switch. If you cannot tell, say false.\n")
    return "".join(parts)


def _strict() -> bool:
    """Must an unconfirmed account stop the post? Always when several channels share the browser; with one channel it is the owner's setting."""
    return not paths.is_main() or registry.multi() or bool(settings.get("accounts.preflight.enforce", False))


def _same_account(p: str, r: dict) -> bool:
    """The report says it matches; believe it only if the names it read do not say otherwise."""
    norm = lambda x: str(x or "").strip().lstrip("@").lower()
    a = settings.get(f"accounts.{p}") or {}
    if p == "youtube" and a.get("channel_id") and CHANNEL_ID.match(str(r.get("channel_id") or "")):
        return r["channel_id"] == a["channel_id"]
    seen, want = norm(r.get("handle")), norm(a.get("handle"))
    if p in ("instagram", "youtube") and seen and want:
        cut = seen.rstrip(".…")                              # the page shortens a long name: "@HahaKidsEntertainmentTa…"
        return want.startswith(cut) if cut != seen and len(cut) >= 8 else seen == want
    # a channel that is known by its @name only must be read with that name: nothing else proves it
    return not (p == "youtube" and want and not a.get("channel_id"))


def _results(text: str, platforms) -> dict[str, dict]:
    got = {r.get("platform"): r for r in parse(text, "PREFLIGHT")}
    out = {}
    for p in platforms:
        r = got.get(p)
        if not r:
            out[p] = {"platform": p, "ok": False, "signed_in": False, "matches": False, "can_post": False, "switched": False, "needs_login": False,
                      "account_seen": "", "detail": "no report from the browser task"}
        else:
            signed, match, can = r.get("signed_in") is True, r.get("matches") is True and _same_account(p, r), r.get("can_post") is True
            detail = str(r.get("detail", ""))[:240]
            if r.get("matches") is True and not match:
                detail = f"another account is open ({r.get('handle') or r.get('account_seen') or '?'})"
            out[p] = {"platform": p, "ok": signed and match and can, "signed_in": signed, "matches": match, "can_post": can, "switched": r.get("switched") is True,
                      "needs_login": r.get("needs_login") is True and not (signed and match), "account_seen": str(r.get("account_seen", ""))[:80], "detail": detail}
            if out[p]["needs_login"]:
                out[p]["detail"] = f"log in once at {NOVNC}" + (f" ({detail})" if detail else "")
        out[p]["block"] = not out[p]["ok"] if settings.get("accounts.preflight.enforce", False) else _strict() and not (out[p]["signed_in"] and out[p]["matches"])
    return out


def _learn(text: str, res: dict[str, dict]) -> None:
    """The first good check of a YouTube link with only an @name also finds the channel id and name: keep them."""
    y = res.get("youtube", {})
    if paths.is_main() or not (y.get("signed_in") and y.get("matches")) or settings.get("accounts.youtube.channel_id"):
        return
    r = next((x for x in parse(text, "PREFLIGHT") if x.get("platform") == "youtube"), {})
    if CHANNEL_ID.match(str(r.get("channel_id") or "")):
        settings.save({"accounts": {"youtube": {"channel_id": r["channel_id"], "channel_name": str(r.get("account_seen", ""))[:80]}}})


def latest() -> dict:
    try:
        return json.loads((paths.PREFLIGHT / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check(platforms=PLATFORMS, force: bool = False, mode: str | None = None) -> dict:
    """{platform: {ok, block, detail, ...}} for the platforms that are on and have an account. A good result younger than max_age_min is reused
    (unless force, or another channel has used the browser since)."""
    platforms = tuple(p for p in platforms if p in PLATFORMS and settings.platform_state(p) == "on")
    if not platforms:
        return {}
    with browser.hold():
        return _check(platforms, force, mode)


def _check(platforms, force: bool, mode: str | None) -> dict:
    cur = latest()
    max_age = int(settings.get("accounts.preflight.max_age_min", 60)) * 60
    if not force and browser.still_mine() and all(p in cur.get("results", {}) and time.time() - cur.get("at", 0) < max_age and cur["results"][p].get("ok") for p in platforms):
        return {p: cur["results"][p] for p in platforms}
    name = f"preflight_{time.strftime('%Y%m%d_%H%M%S')}"
    browser.claim()
    text = _run_task(name, task_text(platforms), 900, mode)
    res = _results(text, platforms)
    _learn(text, res)
    paths.PREFLIGHT.mkdir(parents=True, exist_ok=True)
    merged = {**cur.get("results", {}), **res}
    snap = {"at": time.time(), "when": time.strftime("%F %T"), "results": merged}
    (paths.PREFLIGHT / "latest.json").write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
    (paths.PREFLIGHT / f"{name}.json").write_text(json.dumps({"results": res, "report": text[-4000:]}, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


def detect(mode: str | None = None) -> dict:
    text = _head() + ("List every account this Chrome is signed in to, without changing anything:\n"
                      "- Instagram: the active profile (open https://www.instagram.com/ and the profile menu) and any other accounts the account switcher lists.\n"
                      "- YouTube: open https://studio.youtube.com/ and the avatar menu > Switch account: every channel (name, @handle, channel id from its URL).\n"
                      "- Pinterest: open https://in.pinterest.com/ : the active profile (username) and its boards (names).\n"
                      "Finish with one line per item: ACCOUNT {\"platform\":\"instagram|youtube|pinterest\",\"kind\":\"profile|channel|board\",\"name\":\"...\","
                      "\"handle\":\"...\",\"id\":\"...\",\"active\":true}\n")
    with browser.hold():
        out = _run_task(f"detect_{time.strftime('%Y%m%d_%H%M%S')}", text, 900, mode)
    rows = parse(out, "ACCOUNT")
    (paths.PREFLIGHT).mkdir(parents=True, exist_ok=True)
    (paths.PREFLIGHT / "detected.json").write_text(json.dumps({"when": time.strftime("%F %T"), "accounts": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"accounts": rows, "report": out[-1500:]}


def detected() -> dict:
    try:
        return json.loads((paths.PREFLIGHT / "detected.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"accounts": []}


def gate(platforms=PLATFORMS) -> tuple[list[str], dict]:
    """(platforms that may be posted, results). Disabled preflight lets everything through."""
    if not settings.get("accounts.preflight.enabled", True):
        return list(platforms), {}
    res = check(platforms)
    return [p for p in platforms if res.get(p, {}).get("ok")], res


def lines(res: dict[str, dict]) -> list[str]:
    """What `python -m channel preflight` prints for post_evening.sh: OK / FAIL per platform, and BLOCK where nothing may be posted."""
    out = []
    for p, r in res.items():
        out.append(f"{'OK' if r['ok'] else 'FAIL'} {p} {'switched to ' if r['ok'] and r.get('switched') else ''}{r['detail'] or r['account_seen']}")
        if r.get("block"):
            out.append(f"BLOCK {p}")
    return out
