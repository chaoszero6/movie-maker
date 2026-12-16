"""A profile that names a `fallback` profile tries it once when the first fails (rate limit, timeout,
server error) and the event log says which. An abort or a refusal never falls back, the fallback
itself never falls back, and an unknown fallback name is ignored."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker.llm import LLMAborted, LLMError, LLMRefused, client  # noqa: E402

OK_BODY = {"id": "x", "choices": [{"message": {"content": "fallback answer"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
ERR_BODY = {"error": {"message": "OpenCode Go usage limit reached", "type": "rate_limit_error"}}
ABORT_BODY = {"type": "error", "error": {"type": "request_aborted", "code": "request_aborted",
                                         "message": "request aborted on the llm-manager page: stuck"}}
REFUSE_BODY = {"id": "x", "choices": [{"message": {"content": "", "refusal": "too spicy"},
                                       "finish_reason": "stop"}],
               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


@pytest.fixture
def srv():
    """One server: /bad answers 429 (a used-up quota), /ok answers, /abort and /refuse as named."""
    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("content-length") or 0))
            if self.path.startswith("/bad"):
                body, code, abort = ERR_BODY, 429, False
            elif self.path.startswith("/abort"):
                body, code, abort = ABORT_BODY, 499, True
            elif self.path.startswith("/refuse"):
                body, code, abort = REFUSE_BODY, 200, False
            else:
                body, code, abort = OK_BODY, 200, False
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            if abort:
                self.send_header("x-llm-manager-aborted", "1")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def settings_with(port, a_path="/bad", a_fallback=None, b_path="/ok", b_fallback=None):
    a = {"provider": "openai", "base_url": f"{port}{a_path}", "model": "a", "api_key": "k"}
    b = {"provider": "openai", "base_url": f"{port}{b_path}", "model": "b", "api_key": "k"}
    if a_fallback:
        a["fallback"] = a_fallback
    if b_fallback:
        b["fallback"] = b_fallback
    return {"llm": {"profiles": {"a": a, "b": b}, "planner": "a", "reviewer": "b"}}


def test_fallback_tried_once_and_logged(srv):
    s = settings_with(srv, a_fallback="b")
    logs = []
    out = client(s, "a").text("sys", "usr", on_wait=logs.append)
    assert out == "fallback answer"
    assert any("fallback" in m and "b" in m for m in logs)


def test_without_fallback_the_error_stands(srv):
    s = settings_with(srv)
    with pytest.raises(LLMError) as ei:
        client(s, "a").text("sys", "usr")
    assert "a" in str(ei.value)


def test_unknown_fallback_name_is_ignored(srv):
    s = settings_with(srv, a_fallback="nope")
    with pytest.raises(LLMError):
        client(s, "a").text("sys", "usr")


def test_fallback_that_fails_too_raises(srv):
    # a -> b, and b names a back: the fallback is one hop, so this must raise, not loop
    s = settings_with(srv, a_path="/bad", a_fallback="b", b_path="/bad", b_fallback="a")
    with pytest.raises(LLMError):
        client(s, "a").text("sys", "usr")


def test_abort_never_falls_back(srv):
    s = settings_with(srv, a_path="/abort", a_fallback="b")
    with pytest.raises(LLMAborted):
        client(s, "a").text("sys", "usr")


def test_refusal_never_falls_back(srv):
    s = settings_with(srv, a_path="/refuse", a_fallback="b")
    with pytest.raises(LLMRefused):
        client(s, "a").text("sys", "usr")