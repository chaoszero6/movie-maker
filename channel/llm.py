"""One call, three backends: Claude (the `claude` CLI), an OpenAI-compatible cloud endpoint, the local llm-manager.

    ask(role, system, user, images=None) -> parsed JSON (dict or list)      # no tools: the model only answers
    agent(role, prompt_file, cwd, out)  -> exit code                       # Claude only: runs with tools (the writer)
    models(backend, endpoint=None)      -> [model ids]
    test(role)                          -> {"ok", "detail", "ms"}

The backend of a role is in settings (`llm.<role>`). A failure is raised, never answered by another backend (no silent
fallback). Keys come from secrets.json and are never logged.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import settings

CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
AGENT_TOOLS = "Bash,Read,Write,Edit,Glob,Grep,WebSearch,WebFetch"
AGENT_DENY = ("Bash(rm:*),Bash(git:*),Bash(ssh:*),Bash(scp:*),Bash(systemctl:*),Bash(shutdown:*),Bash(poweroff:*),"
              "Bash(reboot:*),Bash(upsmon:*),Bash(curl:*)")


class LLMError(RuntimeError):
    pass


class LLMAborted(LLMError):
    """llm-manager answered 499: the request was aborted on its monitor page. Give up cleanly."""


class NeedsJsonPath(LLMError):
    """The role's backend cannot run as an agent with tools; the caller must use its JSON path."""


def claude_bin() -> str:
    return os.environ.get("CHANNEL_CLAUDE_BIN", "claude")


def role_cfg(role: str) -> dict:
    cfg = settings.load()["llm"].get(role)
    if not cfg:
        raise LLMError(f"no LLM role named {role!r}")
    return cfg


def offline_now() -> bool:
    from . import offline
    return offline.active()


def cfg_for(role: str, images: list[str] | None = None) -> dict:
    """The role's backend as it applies now. Offline (channel/offline.py) every role is answered by the local llm-manager:
    its text model, or its vision model when the request has pictures. The role's effort is kept."""
    from . import offline           # late import: offline imports settings only, but keeps llm light for the scripts
    cfg = role_cfg(role)
    if not offline.active():
        return cfg
    key = "vision_model" if images else "model"
    return {"backend": "llm-manager", "model": str(settings.get(f"offline.{key}", "") or ""), "effort": cfg.get("effort", "low")}


def extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        a, b = text.find(open_c), text.rfind(close_c)
        if a != -1 and b > a:
            try:
                return json.loads(text[a:b + 1])
            except ValueError:
                continue
    raise ValueError("no JSON in the answer: " + text[:200].replace("\n", " "))


# ---------------------------------------------------------------------------------------------- claude (CLI)
def _claude_text(cfg: dict, system: str, user: str, images: list[str] | None, timeout: int, web: bool = False) -> str:
    prompt = (system.strip() + "\n\n" if system else "") + user
    cmd = [claude_bin(), "-p", "--model", cfg.get("model", "claude-sonnet-5-5"), "--output-format", "json",
           "--permission-mode", "dontAsk"]
    if cfg.get("effort"):
        cmd += ["--effort", cfg["effort"]]
    tools = (["Read"] if images else []) + (["WebSearch", "WebFetch"] if web else [])
    if tools:
        cmd += ["--allowedTools", ",".join(tools)]
    if images:
        prompt += "\n\nLook at these image files with the Read tool before answering:\n" + "\n".join(images)
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise LLMError(f"claude timed out after {timeout}s") from e
    except OSError as e:
        raise LLMError(f"cannot run claude: {e}") from e
    blob = (r.stdout or "") + (r.stderr or "")
    if re.search(r"credits_required|requires usage credits", blob):
        raise LLMError("this Claude model needs paid usage credits")
    if r.returncode != 0:
        raise LLMError(f"claude failed (exit {r.returncode}): {blob[-300:].strip()}")
    try:
        d = json.loads(r.stdout)
        return str(d.get("result", "")) if isinstance(d, dict) else r.stdout
    except ValueError:
        return r.stdout


# ---------------------------------------------------------------------------------------------- OpenAI-compatible
def _endpoint(cfg: dict) -> tuple[str, str, bool, int]:
    s = settings.load()
    if cfg["backend"] == "llm-manager":
        m = s["llm_manager"]
        return m["base_url"].rstrip("/"), settings.secret("llm_key:llm-manager"), bool(m.get("vision")), int(m.get("timeout_s", 1800))
    name = cfg.get("endpoint")
    e = s["llm_endpoints"].get(name or "")
    if not e:
        raise LLMError(f"cloud endpoint {name!r} is not set up (Channel → Settings → Cloud endpoints)")
    return e["base_url"].rstrip("/"), settings.secret(f"llm_key:{name}"), bool(e.get("vision")), int(e.get("timeout_s", 600))


def _http(url: str, key: str, body: dict | None, timeout: int) -> dict:
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code == 499:
            raise LLMAborted("the request was aborted on the llm-manager page") from e
        if e.code in (401, 403):
            raise LLMError(f"HTTP {e.code} from {url.split('?')[0]}: the server wants an API key"
                           + (" and rejected the one that is set" if key else ": add it in Channel > Settings (API key field)")) from e
        raise LLMError(f"HTTP {e.code} from {url.split('?')[0]}: {detail}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise LLMError(f"cannot reach {url.split('?')[0]}: {e}") from e


def _openai_text(cfg: dict, system: str, user: str, images: list[str] | None) -> str:
    base, key, vision, timeout = _endpoint(cfg)
    content: Any = user
    if images and vision:
        content = [{"type": "text", "text": user}]
        for p in images:
            mime = mimetypes.guess_type(p)[0] or "image/jpeg"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(Path(p).read_bytes()).decode()}"}})
    elif images:
        content = user + "\n\n(Screenshots exist but this model cannot see images; decide from the text.)"
    body: dict = {"model": cfg.get("model", ""), "temperature": 0.3,
                  "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}],
                  "response_format": {"type": "json_object"}}
    try:
        d = _http(f"{base}/chat/completions", key, body, timeout)
    except LLMError as e:
        if "HTTP 400" not in str(e):
            raise
        body.pop("response_format")                       # the endpoint has no JSON mode
        d = _http(f"{base}/chat/completions", key, body, timeout)
    try:
        return d["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"unexpected answer shape: {str(d)[:200]}") from e


def _text(cfg: dict, system: str, user: str, images: list[str] | None, timeout: int, web: bool = False) -> str:
    if cfg["backend"] == "claude":
        return _claude_text(cfg, system, user, images, timeout, web)
    if cfg["backend"] in ("openai", "llm-manager"):
        return _openai_text(cfg, system, user, images)
    raise LLMError(f"unknown backend {cfg['backend']!r}")


def ask(role: str, system: str, user: str, images: list[str] | None = None, timeout: int = 900, web: bool = False) -> Any:
    """`web`: the claude backend may search the web (other backends answer from what they know)."""
    cfg = cfg_for(role, images)
    text = _text(cfg, system, user, images, timeout, web)
    try:
        return extract_json(text)
    except ValueError as first:
        text = _text(cfg, system, user + f"\n\nYour last answer was not valid JSON ({first}). Answer again with ONLY the JSON.", images, timeout, web)
        try:
            return extract_json(text)
        except ValueError as e:
            raise LLMError(str(e)) from e


# ---------------------------------------------------------------------------------------------- agent (tools): Claude only
def agent(role: str, prompt_file: str, cwd: str, out: str, wait_usage_limit_h: float = 6) -> int:
    """Run the prompt as an agent with tools (like run_daily.sh claude_run). A usage limit waits 15 min and retries."""
    cfg = role_cfg(role)
    if cfg["backend"] != "claude" or offline_now():
        raise NeedsJsonPath(f"role {role!r} uses {cfg['backend']}, which cannot run an agent with tools")
    waited, other = 0.0, 0
    while True:
        cmd = [claude_bin(), "-p", Path(prompt_file).read_text(encoding="utf-8"), "--model", cfg["model"], "--effort", cfg.get("effort", "high"),
               "--output-format", "stream-json", "--verbose", "--permission-mode", "dontAsk",
               "--allowedTools", AGENT_TOOLS, "--disallowedTools", AGENT_DENY]
        with open(out, "ab") as fh:
            r = subprocess.run(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        if r.returncode == 0:
            return 0
        tail = Path(out).read_bytes()[-20000:].decode("utf-8", "replace")
        if re.search(r"credits_required|requires usage credits", tail):
            return 2
        if re.search(r"usage limit|rate.?limit|limit reached|hit your .*limit|limit will reset|overloaded", tail, re.I):
            if waited >= wait_usage_limit_h * 3600:
                return 3
            time.sleep(900)
            waited += 900
            continue
        other += 1
        if other >= 3:
            return r.returncode
        time.sleep(300)


# ---------------------------------------------------------------------------------------------- models and tests
def models(backend: str, endpoint: str | None = None) -> list[str]:
    if backend == "claude":
        return list(CLAUDE_MODELS)
    base, key, _vision, timeout = _endpoint({"backend": backend, "endpoint": endpoint})
    d = _http(f"{base}/models", key, None, min(timeout, 30))
    return sorted(str(m.get("id")) for m in d.get("data", []) if m.get("id"))


def test(role: str) -> dict:
    t0 = time.time()
    try:
        d = ask(role, "Answer with JSON only.", 'Reply with exactly {"ok": true}.', timeout=180)
        ok = isinstance(d, dict) and d.get("ok") is True
        return {"ok": ok, "detail": "answered" if ok else f"unexpected answer: {str(d)[:120]}", "ms": int((time.time() - t0) * 1000)}
    except LLMError as e:
        return {"ok": False, "detail": str(e)[:300], "ms": int((time.time() - t0) * 1000)}
