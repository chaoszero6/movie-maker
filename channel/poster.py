"""The browser poster: runs a task file (workspace/<task>.md) in the container's Chrome and writes workspace/<task>.out.

Claude-in-Chrome and X control are started by jobs/youtube/chrome_run.sh. The third mode, `dsh` (DeepSeek Harness with a local
model), is run from here so that the API key can be passed in the child's ENVIRONMENT (never on a command line or in a file).
Claude and dsh never drive the one Chrome at the same time: a lock file plus a look at the container's own task.
"""
from __future__ import annotations

import fcntl
import os
import re
import signal
import subprocess
import time
from pathlib import Path

from . import browser, paths, settings

ENDPOINT = "http://127.0.0.1:9224"                    # dsh-browser-proxy: the container Chrome first
OVERLAY = Path.home() / ".dsh" / "overlays" / "browser-attach.patch.yml"
PREAMBLE = paths.CODE / "jobs" / "youtube" / "dsh_control.md"
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{2,40}$")


def cfg() -> dict:
    d = settings.get("llm.poster.dsh", {}) or {}
    return {"profile": str(d.get("profile") or "headless"), "timeout_s": int(d.get("timeout_s") or 3600), "key_env": str(d.get("key_env") or "LLM_MANAGER_API_KEY"),
            "model": str(d.get("model") or "current"), "effort": str(d.get("effort") or "low")}


def backend() -> str:
    return str(settings.get("llm.poster.backend", "claude"))


def _container_busy() -> bool:
    try:
        r = subprocess.run(["docker", "exec", "claude-desktop", "pgrep", "-f", r"claude --chrome( |$)|xcontrol_run"], capture_output=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def model_overlay(model: str, effort: str) -> Path:
    """dsh's own default model (a local Strata server on :8324) is often not running. This overlay points the task at the local llm-manager
    (:8600, the provider already defined in the profile), whose model name `current` means whichever model is loaded (or the last one used)."""
    effort = {"medium": "high"}.get(effort, effort)          # the llm-manager's Qwen templates have off, low, high, xhigh (dsh rejects "medium")
    if not re.match(r"^[A-Za-z0-9_.:-]{1,60}$", model) or effort not in ("off", "low", "high", "xhigh"):
        raise ValueError("bad dsh model or effort")
    f = paths.DATA / "dsh-poster.patch.yml"
    paths.DATA.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# written by channel/poster.py from Settings; the patch replaces the whole row's config\n- id: agent-default-model\n  config:\n"
                 f"    provider: llm-manager\n    model: {model}\n    reasoningEffort: {effort}\n", encoding="utf-8")
    return f


def command(profile: str, model: str = "current", effort: str = "medium", browser: bool = True) -> list[str]:
    cmd = ["dsh", "--profile", profile]
    if browser:
        cmd += ["--patch", str(OVERLAY)]
    return cmd + ["--patch", str(model_overlay(model, effort)), "-"]


def run(task: str, timeout: int | None = None) -> int:
    """Run workspace/<task>.md through dsh. Report: workspace/<task>.out. Returns 0 when dsh finished (the caller reads the report)."""
    if not re.match(r"^[A-Za-z0-9_.-]{1,80}$", task):
        raise ValueError("bad task name")
    c = cfg()
    timeout = int(timeout or c["timeout_s"])
    src = paths.WORKSPACE / f"{task}.md"
    if not src.is_file():
        raise FileNotFoundError(f"no task file {src}")
    if not OVERLAY.is_file():
        raise FileNotFoundError(f"{OVERLAY} is missing (the dsh browser-attach overlay)")
    # the tasks were written for the container (/home/agent/workspace); dsh runs on the host where the same folder is /opt/claude-desktop/workspace
    prompt = PREAMBLE.read_text(encoding="utf-8") + src.read_text(encoding="utf-8").replace("/home/agent/workspace", str(paths.WORKSPACE))
    (paths.WORKSPACE / f"{task}.dsh.md").write_text(prompt, encoding="utf-8")
    out = paths.WORKSPACE / f"{task}.out"
    env = paths.env(DSH_BROWSER_ENDPOINT=ENDPOINT)
    key = settings.secret("dsh_api_key")
    if key and ENV_NAME.match(c["key_env"]):
        env[c["key_env"]] = key                              # environment only: not in argv, not in a file, not in a log
    paths.DATA.mkdir(parents=True, exist_ok=True)
    with open(paths.MAIN_DATA / "browser.lock", "a+") as lk:            # one browser for every channel
        deadline = time.time() + 4 * 3600
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.time() > deadline:
                    raise TimeoutError("the browser stayed busy for 4 hours")
                time.sleep(15)
                continue
            if _container_busy():
                fcntl.flock(lk, fcntl.LOCK_UN)
                time.sleep(30)
                continue
            break
        with open(out, "w", encoding="utf-8") as fo:
            p = subprocess.Popen(command(c["profile"], c["model"], c["effort"]), stdin=subprocess.PIPE, stdout=fo, stderr=subprocess.STDOUT, env=env, start_new_session=True, text=True)
            try:
                p.communicate(prompt, timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(20)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                fo.write("\n[dsh stopped: timeout]\n")
        fcntl.flock(lk, fcntl.LOCK_UN)
    return 0


def test(mode: str | None = None) -> dict:
    """A read-only check of the chosen poster: open YouTube Studio, report the signed-in channel and the page title."""
    mode = mode or ("dsh" if backend() == "dsh" else "ext")
    name = f"poster_test_{time.strftime('%Y%m%d_%H%M%S')}"
    text = ("READ-ONLY check. In the open Chrome, open https://studio.youtube.com/ (reuse the current tab). Do not click anything that changes anything.\n"
            'When it has loaded, reply with exactly one line: POSTER_TEST {"signed_in": true|false, "channel": "<channel name or empty>", "title": "<page title>"}\n'
            "If a sign-in page, CAPTCHA or verification page is shown, reply POSTER_TEST {\"signed_in\": false, \"channel\": \"\", \"title\": \"<page title>\"} and stop.\n")
    (paths.WORKSPACE / f"{name}.md").write_text(text, encoding="utf-8")
    try:
        os.chown(paths.WORKSPACE / f"{name}.md", 1000, 1000)
    except OSError:
        pass
    t0 = time.time()
    with browser.hold():                                  # starts a stopped browser container, and stops it again after
        if mode == "dsh":
            run(name, 600)
        else:
            env = paths.env(CHROME_MODE=mode, **{browser.HELD: "1"})
            subprocess.run(["bash", str(paths.CODE / "jobs" / "youtube" / "chrome_run.sh"), name, "600"], env=env, capture_output=True, timeout=1800)
    out = paths.WORKSPACE / f"{name}.out"
    txt = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""
    m = re.search(r"POSTER_TEST\s*(\{.*\})", txt.replace("`", ""))
    secs = int(time.time() - t0)
    if not m:
        low = txt.lower()
        why = ("the model rejected the key or could not be reached (check the API key)" if any(w in low for w in ("401", "unauthorized", "api key", "apikey")) else
               "the browser could not be attached" if any(w in low for w in ("econnrefused", "cdp", "attach", "reserv")) else "no report line came back")
        return {"ok": False, "mode": mode, "detail": why, "seconds": secs, "tail": txt[-300:]}
    import json
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return {"ok": False, "mode": mode, "detail": "the report line was garbled", "seconds": secs, "tail": txt[-300:]}
    return {"ok": bool(d.get("signed_in")), "mode": mode, "detail": (f"signed in as {d.get('channel') or '?'} ({d.get('title', '')})" if d.get("signed_in") else f"not signed in ({d.get('title', '')})"), "seconds": secs}
