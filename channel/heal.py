"""Self-healing for a failed post. `step()` looks at the evidence, asks the healer LLM for ONE action from a fixed list, does the actions that
need no retry of the posting block itself, and returns a directive for post_evening.sh:

    healed            the platform's log now has the post's URL (verified in the browser)
    retry [flags]     run the platform's block again; flags: skip_upload (only fill in the YouTube draft), x_mode (use X control)
    give_up <why>     nothing safe is left; the Discord message carries the diagnosis and says how to reschedule

    python -m channel heal <day> <slot> <platform> <slug> <attempt> [--dry-run]     (last stdout line: the directive)
Never: CAPTCHA, passwords, 2-step or "verify it's you" pages (give_up before even asking the LLM); deleting posts; posting another film.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import llm, paths, preflight, screen, settings, tasks

ACTIONS = {
    "verify_posted": "open the profile/Studio/board read-only and check whether this film's post is already there (a false FAILED); if yes, record its URL",
    "retry_platform": "run this platform's posting block again unchanged (for a one-off glitch)",
    "find_youtube_draft": "YouTube only: the upload worked but the details step failed; find the Private draft and only fill in the details",
    "dismiss_dialog": "a popup, cookie banner, 'leave page?' or update dialog is in the way: close it (post nothing), then retry",
    "restart_container": "docker restart claude-desktop (never recreate), then retry",
    "switch_x_mode": "the Claude-in-Chrome extension is the problem: retry with X control (xdotool + screenshots)",
    "switch_channel": "YouTube/Instagram is on the wrong channel/account of the same login: switch through the account switcher, then retry",
    "recheck_preflight": "run the account check again, then retry",
    "wait_retry": "a temporary limit or outage: wait (args.minutes, at most 30) then retry",
    "give_up": "nothing safe is left to try",
}
FORBIDDEN = re.compile(r"captcha|password|verify it'?s you|2-?step|two-factor|\b2fa\b|security code|suspicious (login|activity)|confirm your identity|action blocked", re.I)
PLATFORM_LOG = {"instagram": "ig.log", "youtube": "run.log", "pinterest": "run.log"}


def _tail(p: Path, n: int) -> str:
    try:
        return "\n".join(p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def evidence(day: str, slot: str, platform: str, slug: str, n: int) -> dict:
    ev = paths.DAILY / day / slot
    ws = paths.WORKSPACE
    tasks = {"instagram": [f"ig_post_{slug}", f"ig_post_{slug}_b"], "youtube": [f"yt_evening_{slug}", f"yt_find_{slug}"], "pinterest": [f"pin_evening_{slug}"]}[platform]
    st = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}} {{.State.Restarting}}", "claude-desktop"], capture_output=True, text=True).stdout.strip()
    return {"status_tail": _tail(ev / "status.log", 40), "platform_log": _tail(ev / PLATFORM_LOG[platform], 80),
            "tasks": {t: _tail(ws / f"{t}.out", 60) for t in tasks if (ws / f"{t}.out").is_file()},
            "chrome_queue_tail": _tail(paths.YOUTUBE / "chrome_queue.log", 10), "container": st, "preflight": preflight.latest().get("results", {}).get(platform)}


def _log(day: str, slot: str, rec: dict) -> None:
    d = paths.DAILY / day / slot
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "heal.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": time.strftime("%F %T"), **rec}, ensure_ascii=False) + "\n")


def _record_url(platform: str, slug: str, url: str, day: str, slot: str) -> None:
    now = time.strftime("%F %T")
    if platform == "instagram":
        line, f = f"{now} {slug} {url} (found posted by the healer)\n", paths.INSTAGRAM / "posted.log"
    elif platform == "youtube":
        line, f = f"{day} {slug} {url} (public, verified by the healer, {slot} job)\n", paths.YOUTUBE / "uploads_ok.txt"
    else:
        line, f = f"{now} {slug} {url} video (found by the healer)\n", paths.PINTEREST_LOG
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(line)


def verify_posted(platform: str, slug: str, day: str, slot: str, mode: str | None) -> str | None:
    a = settings.get("accounts")
    where = {"instagram": f"the profile https://www.instagram.com/{a['instagram']['handle']}/ (Reels, posted today or in the last day)",
             "youtube": f"YouTube Studio https://studio.youtube.com/channel/{a['youtube']['channel_id']}/videos/short (the newest videos)",
             "pinterest": f"the board \"{a['pinterest']['board']}\" of https://in.pinterest.com/{a['pinterest']['profile']}/"}[platform]
    kit = paths.STORIES / slug / "youtube.md"
    text = (preflight._head() + f"Find out whether the film \"{slug.replace('-', ' ')}\" has ALREADY been posted on {platform}: look at {where}. "
            f"Its kit with the exact titles and caption is at {tasks.kit_path(slug)} (Read it). It counts only if it is "
            + ("PUBLIC (not Private/Draft/Scheduled)" if platform == "youtube" else "published")
            + ". Do not post or edit anything.\nFinish with exactly one line: VERIFIED {\"platform\":\"" + platform + "\",\"found\":true,\"url\":\"https://...\"} (found false and url \"\" if not found).\n")
    out = preflight._run_task(f"verify_{platform}_{slug}", text, 900, mode)
    for r in preflight.parse(out.replace("VERIFIED", "ACCOUNT"), "ACCOUNT"):
        if r.get("found") is True and str(r.get("url", "")).startswith("http"):
            return str(r["url"])
    return None


def _simple_task(name: str, instruction: str, mode: str | None) -> str:
    return preflight._run_task(name, preflight._head() + instruction + "\nReport one line: DONE <what you did>.\n", 600, mode)


def step(day: str, slot: str, platform: str, slug: str, attempt: int, dry_run: bool = False, mode: str | None = None) -> dict:
    ev = evidence(day, slot, platform, slug, attempt)
    blob = "\n".join([ev["platform_log"], *ev["tasks"].values()])
    if FORBIDDEN.search(blob):
        rec = {"platform": platform, "attempt": attempt, "diagnosis": "a sign-in, CAPTCHA or security check is in the way", "action": "give_up",
               "result": "give_up before asking the LLM: only the owner can pass this", "directive": "give_up"}
        _log(day, slot, rec)
        return {"directive": "give_up", "why": "the site asks for a sign-in, CAPTCHA or identity check: the owner must do it (noVNC)", **rec}
    if (ev["preflight"] or {}).get("needs_login"):
        why = f"this channel's {platform} account is not signed in in the browser: {ev['preflight'].get('detail', '')}"
        rec = {"platform": platform, "attempt": attempt, "diagnosis": why[:500], "action": "give_up", "result": "give_up: only the owner can sign in", "directive": "give_up"}
        _log(day, slot, rec)
        return {"directive": "give_up", "why": why[:300], **rec}
    shot = None
    try:
        hd = paths.DAILY / day / slot / "heal"
        hd.mkdir(parents=True, exist_ok=True)
        shot = hd / f"{platform}_{attempt}.jpg"
        shot.write_bytes(screen.shot(0))
    except Exception:                                       # noqa: BLE001  the screenshot is optional
        shot = None
    cfg = settings.get("heal")
    sysmsg = (f"You repair the unattended posting of {settings.get('about.film')} to Instagram, YouTube Shorts and Pinterest through a Chrome inside a container. "
              "Pick ONE action from this list; nothing else is allowed:\n" + "\n".join(f"- {k}: {v}" for k, v in ACTIONS.items()) +
              '\nAnswer JSON: {"diagnosis": "...", "action": "<one of the list>", "args": {}, "confidence": 0-1, "give_up_reason": "..."}. '
              "If the evidence says the post may exist already, choose verify_posted first. Attempt number: " + f"{attempt} of {cfg['max_attempts']}.")
    user = json.dumps({"platform": platform, "slug": slug, **ev}, ensure_ascii=False)[:24000]
    try:
        d = llm.ask("healer", sysmsg, user, images=[str(shot)] if shot else None)
        if not isinstance(d, dict):
            raise llm.LLMError("not an object")
    except llm.LLMError as e:
        d = {"diagnosis": f"the healer LLM is unavailable: {e}", "action": "give_up", "args": {}, "give_up_reason": str(e)[:200]}
    action = d.get("action") if d.get("action") in ACTIONS else "give_up"
    rec = {"platform": platform, "attempt": attempt, "diagnosis": str(d.get("diagnosis", ""))[:500], "action": action,
           "args": d.get("args") or {}, "shot": str(shot.relative_to(paths.DATA)) if shot else None}
    directive, flags, why, result = "retry", [], "", ""
    if dry_run:
        rec.update(result="dry run: not executed", directive=action)
        _log(day, slot, rec)
        return {"directive": action, **rec}
    try:
        if action == "give_up":
            directive, why, result = "give_up", str(d.get("give_up_reason") or d.get("diagnosis", ""))[:300], "gave up"
        elif action == "verify_posted":
            url = verify_posted(platform, slug, day, slot, mode)
            if url:
                _record_url(platform, slug, url, day, slot)
                directive, result = "healed", f"found {url}"
            else:
                result = "not found: it was not posted"
        elif action == "find_youtube_draft":
            flags, result = ["skip_upload"], "will only fill in the existing draft"
        elif action == "dismiss_dialog":
            _simple_task(f"dismiss_{platform}_{slug}", "Look at the screen. If a popup, cookie banner, 'leave page?', update or notification dialog is in the way, close it "
                         "(Cancel/Close/Not now/Stay on page). Post and publish NOTHING.", mode)
            result = "dialog task ran"
        elif action == "restart_container":
            subprocess.run(["docker", "restart", "claude-desktop"], capture_output=True, timeout=120)
            time.sleep(60)
            result = "container restarted"
        elif action == "switch_x_mode":
            flags, result = ["x_mode"], "retry with X control"
        elif action == "switch_channel":
            r = preflight.check((platform,), force=True, mode=mode).get(platform, {})       # the account check switches and looks again
            result = "the right account is open" + (" (switched)" if r.get("switched") else "") if r.get("matches") else f"not switched: {r.get('detail', '')}"
            if r.get("needs_login") or r.get("block"):
                directive, why = "give_up", "the right account could not be opened: " + r.get("detail", "")
        elif action == "recheck_preflight":
            r = preflight.check((platform,), force=True, mode=mode)
            result = f"account check: {r.get(platform, {}).get('detail') or ('ok' if r.get(platform, {}).get('ok') else 'failed')}"
            if not r.get(platform, {}).get("ok"):
                directive, why = "give_up", "the account check still fails: " + r[platform].get("detail", "")
        elif action == "wait_retry":
            mins = max(1, min(int((d.get("args") or {}).get("minutes", 10)), 30))
            time.sleep(mins * 60)
            result = f"waited {mins} min"
        else:
            result = "retry"
    except Exception as e:                                  # noqa: BLE001
        directive, why, result = "give_up", f"the healing action {action} failed: {e}"[:300], "error"
    rec.update(result=result, directive=directive, flags=flags)
    _log(day, slot, rec)
    return {"directive": directive, "flags": flags, "why": why or rec["diagnosis"], **rec}


def directive_line(r: dict) -> str:
    if r["directive"] == "retry":
        return "HEAL retry " + " ".join(r.get("flags", []))
    if r["directive"] == "give_up":
        return "HEAL give_up " + re.sub(r"\s+", " ", r.get("why", "") or r.get("diagnosis", ""))[:240]
    return f"HEAL {r['directive']}"
