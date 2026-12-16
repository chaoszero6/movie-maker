import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from channel import engines, paths, settings
from tests._chan import patch_paths


class H(BaseHTTPRequestHandler):
    polls = 0
    final = "done"
    posted = None

    def log_message(self, *a):
        pass

    def _send(self, obj):
        raw = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/status":
            return self._send({"current": None})
        if self.path == "/api/defaults":
            return self._send({"quality_presets": {"final": {"pass1_steps": 25, "pass2_enabled": True}}})
        H.polls += 1
        st = {"stage": "clips", "status": "running", "progress": H.polls} if H.polls < 2 else {"stage": "film", "status": H.final, "error": "boom"}
        self._send({"state": st, "film": {"file": "My Film.mp4"}})

    def do_POST(self):
        H.posted = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._send({"id": "proj1"})


@pytest.fixture
def api(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "REPO", tmp_path / "repo")
    (d / "queue" / "30-kutty").mkdir(parents=True)
    (d / "queue" / "30-kutty" / "mm.json").write_text(json.dumps({"title": "Kutty", "text": "story " * 50, "input_kind": "story", "notes": "entry notes", "render": {"pass1_steps": 12}}))
    (d / "queue" / "30-kutty" / "youtube.md").write_text("kit #shorts")
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    settings.save({"moviemaker": {"url": f"http://127.0.0.1:{srv.server_port}", "poll_s": 0}})
    H.polls, H.final, H.posted = 0, "done", None
    yield d
    srv.shutdown()


def test_done_project_lands_where_the_posting_scripts_look(api, tmp_path):
    (tmp_path / "repo" / "projects" / "proj1").mkdir(parents=True)
    (tmp_path / "repo" / "projects" / "proj1" / "My Film.mp4").write_bytes(b"film")
    assert engines.run("30-kutty") == 0
    assert (api / "stories" / "kutty" / "clips" / "film.mp4").read_bytes() == b"film"
    assert (api / "stories" / "kutty" / "youtube.md").read_text() == "kit #shorts"
    p = H.posted
    assert p["start"] and p["run_mode"] == "autonomous" and p["input_kind"] == "story"
    assert p["render"]["pass1_steps"] == 12 and p["render"]["pass2_enabled"] is True and p["render"]["orientation"] == "9:16"   # entry > settings > preset
    assert "entry notes" in p["notes"] and "Tamil" in p["notes"]
    assert (api / "queue" / "30-kutty" / "project_id").read_text().strip() == "proj1"


def test_a_refused_project_fails_with_its_error(api):
    H.final = "refused"
    with pytest.raises(engines.EngineError, match="refused: boom"):
        engines.run("30-kutty")
    assert not (api / "stories" / "kutty" / "clips" / "film.mp4").exists()


def test_a_missing_film_file_is_an_error(api):
    with pytest.raises(engines.EngineError, match="film file is missing"):
        engines.run("30-kutty")


def test_an_unreachable_dashboard_is_a_clear_error(api):
    settings.save({"moviemaker": {"url": "http://127.0.0.1:9"}})
    with pytest.raises(engines.EngineError, match="cannot reach"):
        engines.run("30-kutty")
