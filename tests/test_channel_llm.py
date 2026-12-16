import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from channel import llm, settings
from tests._chan import patch_paths


class _H(BaseHTTPRequestHandler):
    seen: list = []
    answers: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._send(200, {"data": [{"id": "m-b"}, {"id": "m-a"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _H.seen.append((self.path, self.headers.get("Authorization"), body))
        if self.headers.get("X-Mode") == "x":
            pass
        mode = _H.answers.pop(0) if _H.answers else "ok"
        if mode == "401":
            return self._send(401, {"error": "key"})
        if mode == "499":
            return self._send(499, {"error": "aborted"})
        if mode == "400json" and "response_format" in body:
            return self._send(400, {"error": "no json mode"})
        text = {"bad": "this is not json", "ok": '{"ok": true}', "400json": '{"ok": true}'}[mode]
        self._send(200, {"choices": [{"message": {"content": text}}]})

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def server(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    _H.seen, _H.answers = [], []
    srv = HTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/v1"
    settings.set_secret("llm_key:cloud1", "KEY123")
    settings.save({"llm_endpoints": {"cloud1": {"base_url": base, "vision": False}},
                   "llm_manager": {"base_url": base},
                   "llm": {"analyst": {"backend": "openai", "endpoint": "cloud1", "model": "gpt-x"},
                           "healer": {"backend": "llm-manager", "model": "local-1"}}})
    yield base
    srv.shutdown()


def test_openai_backend_sends_key_and_json_mode(server):
    assert llm.ask("analyst", "sys", "usr") == {"ok": True}
    path, auth, body = _H.seen[0]
    assert path == "/v1/chat/completions" and auth == "Bearer KEY123"
    assert body["model"] == "gpt-x" and body["response_format"] == {"type": "json_object"}
    assert body["messages"][0] == {"role": "system", "content": "sys"}


def test_bad_json_is_retried_once_with_the_error(server):
    _H.answers = ["bad", "ok"]
    assert llm.ask("analyst", "", "usr") == {"ok": True}
    assert "not valid JSON" in _H.seen[1][2]["messages"][-1]["content"]
    _H.answers = ["bad", "bad"]
    with pytest.raises(llm.LLMError):
        llm.ask("analyst", "", "usr")


def test_endpoint_without_json_mode_is_retried_without_it(server):
    _H.answers = ["400json"]
    assert llm.ask("analyst", "", "usr") == {"ok": True}
    assert "response_format" not in _H.seen[-1][2]


def test_llm_manager_499_is_aborted_and_sends_no_key(server):
    _H.answers = ["499"]
    with pytest.raises(llm.LLMAborted):
        llm.ask("healer", "", "usr")
    _H.answers = []
    llm.ask("healer", "", "usr")
    assert _H.seen[-1][1] is None


def test_models_and_test(server):
    assert llm.models("openai", "cloud1") == ["m-a", "m-b"]
    assert llm.models("claude") == llm.CLAUDE_MODELS
    assert llm.test("analyst")["ok"] is True


def test_key_never_reaches_an_error_message(server, monkeypatch):
    settings.save({"llm_endpoints": {"cloud1": {"base_url": "http://127.0.0.1:9/v1"}}})
    with pytest.raises(llm.LLMError) as e:
        llm.ask("analyst", "", "usr")
    assert "KEY123" not in str(e.value)


def test_claude_backend_through_a_fake_cli(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/bash\ncat > "' + str(tmp_path / "prompt.txt") + '"\necho \'{"result": "```json\\n{\\"ok\\": true}\\n```"}\'\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("CHANNEL_CLAUDE_BIN", str(fake))
    assert llm.ask("writer", "SYSTEM", "USER") == {"ok": True}
    assert "SYSTEM" in (tmp_path / "prompt.txt").read_text()


def test_agent_refuses_non_claude_backends(server, tmp_path):
    settings.save({"llm": {"writer": {"backend": "llm-manager", "model": "m"}}})
    with pytest.raises(llm.NeedsJsonPath):
        llm.agent("writer", str(tmp_path / "p.md"), str(tmp_path), str(tmp_path / "o"))


def test_llm_manager_sends_its_key_and_a_401_says_where_to_put_it(server):
    settings.set_secret("llm_key:llm-manager", "LMKEY9")
    _H.answers = ["ok"]
    assert llm.ask("healer", "sys", "user") == {"ok": True}
    assert _H.seen[-1][1] == "Bearer LMKEY9"
    settings.set_secret("llm_key:llm-manager", "")
    _H.answers = ["401"]
    with pytest.raises(llm.LLMError) as e:
        llm.ask("healer", "sys", "user")
    assert "API key" in str(e.value) and "LMKEY9" not in str(e.value)
