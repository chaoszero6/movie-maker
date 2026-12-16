"""One interface over two adapters.

    anthropic   the Anthropic Messages API through the official SDK. Claude by default; a base_url pointing
                elsewhere (llm-manager's /v1/messages) works too.
    openai      Chat Completions through the openai SDK: OpenAI, llm-manager (/v1), or any compatible server.

Every structured answer is asked for as JSON in the prompt, then parsed and checked with pydantic, with up
to three repair rounds that send the validation errors back. That path works on every provider, local
models included. llm-manager answers 503 + Retry-After while the GPU belongs to a render: those requests
are retried until `wait_s` runs out. A request someone aborts on the llm-manager page comes back as HTTP 499
(`request_aborted`, with `x-should-retry: false`): it raises LLMAborted and is never retried.
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Type, TypeVar

from pydantic import BaseModel, ValidationError

from . import config

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMRefused(LLMError):
    """The model declined (Anthropic stop_reason 'refusal')."""


class LLMAborted(LLMError):
    """Someone aborted the request on the llm-manager page (HTTP 499, request_aborted). Never retried."""


def _aborted(e: Exception) -> bool:
    if getattr(e, "status_code", None) == 499:
        return True
    resp = getattr(e, "response", None)
    if resp is not None and getattr(resp, "headers", None) is not None and resp.headers.get("x-llm-manager-aborted"):
        return True
    return "request_aborted" in str(getattr(e, "body", "") or "") or "request aborted on the llm-manager" in str(e)


@dataclass
class Image:
    data: bytes
    media_type: str = "image/jpeg"

    @classmethod
    def from_file(cls, path: Path, max_side: int = 1024) -> "Image":
        from PIL import Image as PILImage
        with PILImage.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
        return cls(buf.getvalue(), "image/jpeg")

    def b64(self) -> str:
        return base64.standard_b64encode(self.data).decode()


def _official_anthropic(base_url: str) -> bool:
    return not base_url or "anthropic.com" in base_url


class Client:
    def __init__(self, profile: dict, name: str = ""):
        self.p = profile
        self.name = name
        self.fallback_client = None          # set by client() when the profile names a `fallback` profile
        self.provider = profile.get("provider", "openai")
        self.model = profile.get("model", "")
        self.key = config.api_key(profile)
        self.timeout = float(profile.get("timeout") or 900)
        self.max_tokens = int(profile.get("max_tokens") or 16000)
        base = (profile.get("base_url") or "").rstrip("/")
        headers = config.parse_headers(profile.get("headers", ""))
        if self.provider == "claude_code":
            self._c = None                # no SDK: runs the `claude` CLI (the Claude Code login), see _claude_code
            self._official = False
        elif self.provider == "anthropic":
            import anthropic
            kw = {"timeout": self.timeout, "max_retries": 2}
            if headers:
                kw["default_headers"] = headers
            if base:
                kw["base_url"] = base[:-3] if base.endswith("/v1") else base
            self._c = anthropic.Anthropic(api_key=self.key or None, **kw)
            self._official = _official_anthropic(base)
        else:
            import openai
            self._c = openai.OpenAI(api_key=self.key or "none", base_url=base or None, timeout=self.timeout,
                                    max_retries=1, default_headers=headers or None)
            self._official = False

    @property
    def vision(self) -> bool:
        return bool(self.p.get("vision"))

    # ------------------------------------------------------------------------------------------ raw call
    def text(self, system: str, user: str, images: list[Image] | None = None, max_tokens: int | None = None,
             wait_s: float = 3600, on_wait: Callable[[str], None] | None = None) -> str:
        """One request, the answer's text. Retries while llm-manager says the GPU is busy (503).

        When the profile fails with a provider error (rate limit, timeout, server error, …) and the
        profile names a `fallback` profile, that one tries once and the event log says which. An
        abort or a refusal is never followed by a fallback. The fallback itself does not fall back."""
        try:
            return self._text(system, user, images, max_tokens, wait_s, on_wait)
        except (LLMAborted, LLMRefused):
            raise
        except LLMError as e:
            if self.fallback_client is None:
                raise
            if on_wait:
                on_wait(f"{self.name or self.provider} failed — trying fallback {self.fallback_client.name}: {str(e)[:160]}")
            return self.fallback_client.text(system, user, images=images, max_tokens=max_tokens,
                                             wait_s=wait_s, on_wait=on_wait)

    def _text(self, system: str, user: str, images: list[Image] | None, max_tokens: int | None,
              wait_s: float, on_wait: Callable[[str], None] | None) -> str:
        deadline = time.time() + wait_s
        while True:
            try:
                if self.provider == "claude_code":
                    return self._claude_code(system, user, images or [])
                if self.provider == "anthropic":
                    return self._anthropic(system, user, images or [], max_tokens or self.max_tokens)
                return self._openai(system, user, images or [], max_tokens or self.max_tokens)
            except LLMError:
                raise
            except Exception as e:  # noqa: BLE001 - provider SDK errors are mapped below
                if _aborted(e):
                    msg = getattr(e, "message", None) or str(e)
                    m = re.search(r"request aborted on the llm-manager page(?::\s*(.*?))?(?:\s*\(path:|$)", msg)
                    reason = (m.group(1) or "").strip() if m else ""
                    raise LLMAborted(f"{self.name or self.model}: the request was aborted on the llm-manager page"
                                     + (f": {reason}" if reason else "")) from e
                status = getattr(e, "status_code", None)
                if status == 503 and time.time() < deadline:
                    retry = 60.0
                    resp = getattr(e, "response", None)
                    if resp is not None:
                        try:
                            retry = float(resp.headers.get("retry-after") or 60)
                        except ValueError:
                            pass
                    if on_wait:
                        on_wait(f"{self.name or self.model}: the GPU is busy, waiting {retry:.0f} s")
                    time.sleep(min(max(retry, 5), 120))
                    continue
                raise LLMError(f"{self.name or self.provider} ({self.model}): {type(e).__name__}: "
                               f"{getattr(e, 'message', None) or e}") from e

    def _claude_code(self, system: str, user: str, images: list[Image]) -> str:
        """One request through `claude -p` (the Claude Code login, no API key). Pictures are written to a temp folder and
        read with the Read tool; every other tool is switched off, so it only answers."""
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory(prefix="mm-claude-") as tmp:
            prompt = system.rstrip() + "\n\n---\n" + user
            allow = []
            if images:
                names = []
                for i, im in enumerate(images, 1):
                    f = f"{tmp}/image{i}.{'png' if 'png' in im.media_type else 'jpg'}"
                    open(f, "wb").write(im.data)
                    names.append(f)
                prompt += "\n\nThe picture(s) are these files; open each with your Read tool before answering:\n" + "\n".join(names)
                allow = ["--allowedTools", "Read", "--add-dir", tmp]
            cmd = ["claude", "-p", "--model", self.model or "claude-opus-5-5", "--permission-mode", "dontAsk", *allow,
                   "--disallowedTools", "Bash,Edit,Write,Glob,Grep,WebSearch,WebFetch,Task" + ("" if images else ",Read")]
            if self.p.get("effort"):
                cmd += ["--effort", str(self.p["effort"])]
            try:
                r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=tmp, timeout=self.timeout)
            except subprocess.TimeoutExpired as e:
                raise LLMError(f"{self.name or 'claude'}: the claude CLI took longer than {self.timeout:.0f} s") from e
            except FileNotFoundError as e:
                raise LLMError("the claude CLI is not installed or not on PATH") from e
        out = (r.stdout or "").strip()
        if r.returncode != 0 or not out:
            tail = ((r.stderr or "") + out)[-400:].strip()
            raise LLMError(f"{self.name or 'claude'} ({self.model}): claude CLI exit {r.returncode}: {tail}")
        return out

    def _anthropic(self, system: str, user: str, images: list[Image], max_tokens: int) -> str:
        content = [{"type": "image", "source": {"type": "base64", "media_type": im.media_type, "data": im.b64()}}
                   for im in images]
        content.append({"type": "text", "text": user})
        kw = {"model": self.model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": content}]}
        effort = self.p.get("effort")
        if effort and self.model.startswith("claude"):
            kw["output_config"] = {"effort": effort}
        use_fallback = self._official and self.p.get("refusal_fallback") and self.model.startswith("claude")
        if use_fallback:
            with self._c.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                                              **kw) as stream:
                msg = stream.get_final_message()
        else:
            with self._c.messages.stream(**kw) as stream:
                msg = stream.get_final_message()
        if msg.stop_reason == "refusal":
            details = getattr(msg, "stop_details", None)
            cat = getattr(details, "category", None) if details else None
            raise LLMRefused(f"{self.model} declined the request" + (f" ({cat})" if cat else ""))
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        if msg.stop_reason == "max_tokens" and not text.strip():
            raise LLMError(f"{self.model}: the answer hit max_tokens before any text")
        return text

    def _openai(self, system: str, user: str, images: list[Image], max_tokens: int) -> str:
        if images:
            content = [{"type": "image_url", "image_url": {"url": f"data:{im.media_type};base64,{im.b64()}"}}
                       for im in images] + [{"type": "text", "text": user}]
        else:
            content = user
        kw = {"model": self.model, "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": content}],
              "max_tokens": max_tokens}
        if self.p.get("effort"):
            kw["reasoning_effort"] = self.p["effort"]
        resp = self._c.chat.completions.create(**kw)
        choice = resp.choices[0]
        text = choice.message.content or ""
        if not text.strip() and getattr(choice.message, "refusal", None):
            raise LLMRefused(f"{self.model} declined: {choice.message.refusal}")
        return text

    # ---------------------------------------------------------------------------------- structured JSON
    def json(self, model: Type[T], system: str, user: str, images: list[Image] | None = None,
             extra_check: Callable[[T], list[str]] | None = None, attempts: int = 3,
             on_wait: Callable[[str], None] | None = None, max_tokens: int | None = None) -> T:
        """Ask for one JSON object matching `model`; repair up to `attempts` times with the errors."""
        schema = json.dumps(model.model_json_schema(), ensure_ascii=False)
        system = (system.rstrip() + "\n\nAnswer with ONE JSON object and nothing else: no prose before or after, "
                  "no markdown fence. It must validate against this JSON Schema:\n" + schema)
        prompt = user
        last_err = ""
        for attempt in range(attempts + 1):
            raw = self.text(system, prompt, images=images, on_wait=on_wait, max_tokens=max_tokens)
            try:
                obj = model.model_validate(extract_json(raw))
                problems = extra_check(obj) if extra_check else []
                if not problems:
                    return obj
                last_err = "\n".join(f"- {p}" for p in problems)
            except (ValueError, ValidationError) as e:
                last_err = str(e)[:4000]
            if attempt == attempts:
                break
            prompt = (user + "\n\n---\nYour previous answer was:\n" + raw[:12000] +
                      "\n\nIt has these problems:\n" + last_err +
                      "\n\nWrite the whole JSON object again with every problem fixed.")
        raise LLMError(f"no valid answer after {attempts + 1} tries: {last_err[:600]}")

    def list_models(self) -> list[dict]:
        if self.provider == "claude_code":
            return [{"id": m, "name": m} for m in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")]
        if self.provider == "anthropic":
            return [{"id": m.id, "name": getattr(m, "display_name", m.id)} for m in self._c.models.list()]
        out = []
        for m in self._c.models.list():
            extra = getattr(m, "model_extra", None) or {}
            out.append({"id": m.id, "name": m.id, "status": extra.get("status", "")})
        return out


def extract_json(text: str):
    """The first JSON object in a model's answer (tolerates fences, prose and <think> blocks)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence and "{" in fence.group(1):
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("the JSON object in the answer is not closed (cut off?)")


def client(settings: dict, profile_name: str) -> Client:
    profiles = settings["llm"]["profiles"]
    if profile_name not in profiles:
        raise LLMError(f"no LLM profile named {profile_name!r} (Settings → LLM profiles)")
    c = Client(profiles[profile_name], profile_name)
    fb = (profiles[profile_name].get("fallback") or "").strip()
    if fb and fb != profile_name and fb in profiles:      # one hop: the fallback itself never falls back
        c.fallback_client = Client(profiles[fb], fb)
    return c
