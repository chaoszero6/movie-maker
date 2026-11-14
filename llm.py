"""Minimal OpenAI-compatible chat-completions client (stdlib only).

Used for the local planner model (write_plan.py) and the cloud operator model (agent.py).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request


def _request(url: str, api_key: str, payload: dict | None, timeout: int,
             extra_headers: dict | None = None) -> dict:
    # A named client: some gateways (Cloudflare error 1010) reject Python's default User-Agent.
    headers = {"Content-Type": "application/json", "User-Agent": "movie-maker/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    headers.update(extra_headers or {})
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:800]
        raise RuntimeError(f"{url} -> HTTP {exc.code}: {body}") from None
    except OSError as exc:  # refused, reset, timed out
        raise RuntimeError(f"{url} unreachable: {exc}") from None


def reachable(base_url: str, api_key: str = "") -> bool:
    try:
        _request(f"{base_url.rstrip('/')}/models", api_key, None, 5)
        return True
    except RuntimeError:
        return False


def context_window(base_url: str, api_key: str = "") -> int:
    """The server's context size in tokens, when its /models listing reports one (else 0)."""
    try:
        models = _request(f"{base_url.rstrip('/')}/models", api_key, None, 5).get("data") or []
    except RuntimeError:
        return 0
    sizes = [(m.get("meta") or {}).get("n_ctx") for m in models if isinstance(m, dict)]
    return max((s for s in sizes if isinstance(s, int)), default=0)


def chat(base_url: str, api_key: str, model: str, messages: list, *, tools: list | None = None,
         effort: str = "", max_tokens: int | None = None, timeout: int = 600,
         headers: dict | None = None, extra: dict | None = None) -> dict:
    """One completion. Returns the first choice: {"message": {...}, "finish_reason": ...}."""
    body: dict = {"model": model, "messages": messages}
    if tools:
        body["tools"] = tools
    if effort and effort != "off":
        body["reasoning_effort"] = effort
    if max_tokens:
        body["max_tokens"] = max_tokens
    body.update(extra or {})  # server-specific fields, e.g. reasoning_budget_tokens
    data = _request(f"{base_url.rstrip('/')}/chat/completions", api_key, body, timeout, headers)
    try:
        return data["choices"][0]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"unexpected response from {base_url}: {json.dumps(data)[:400]}") from None


def parse_headers(spec: str) -> dict:
    """'Name: value; Other: value' (as written in .env) -> {'Name': 'value', ...}."""
    pairs = (item.split(":", 1) for item in spec.split(";") if ":" in item)
    return {name.strip(): value.strip() for name, value in pairs}


def text_of(message: dict) -> str:
    """Visible answer text, without inline <think>...</think> reasoning."""
    return re.sub(r"<think>.*?</think>", "", message.get("content") or "", flags=re.S).strip()
