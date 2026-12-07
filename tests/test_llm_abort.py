"""A request aborted on the llm-manager page (HTTP 499, request_aborted) raises LLMAborted at once: no retries."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker.llm import Client, LLMAborted  # noqa: E402

BODY = {"type": "error", "error": {"type": "request_aborted", "code": "request_aborted",
                                   "message": "request aborted on the llm-manager page: stuck on the CPU"}}


@pytest.fixture
def manager():
    hits = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("content-length") or 0))
            hits.append(self.path)
            data = json.dumps(BODY).encode()
            self.send_response(499)
            self.send_header("content-type", "application/json")
            self.send_header("x-should-retry", "false")
            self.send_header("x-llm-manager-aborted", "1")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1", hits
    srv.shutdown()


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_abort_is_not_retried(manager, provider):
    url, hits = manager
    c = Client({"provider": provider, "base_url": url, "model": "m", "api_key": "k"}, name="local")
    with pytest.raises(LLMAborted) as e:
        c.text("system", "user", wait_s=60)
    assert len(hits) == 1
    assert "aborted on the llm-manager page: stuck on the CPU" in str(e.value)
