import json
import subprocess

import pytest

from channel import heal, llm, paths, preflight, screen
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    ev = d / "daily" / "2026-12-11" / "evening"; ev.mkdir(parents=True)
    (ev / "status.log").write_text("19:36 youtube: upload FAILED\n")
    (ev / "run.log").write_text("file chooser did not open\n")
    monkeypatch.setattr(paths, "WORKSPACE", d / "ws"); (d / "ws").mkdir()
    monkeypatch.setattr(screen, "shot", lambda *a, **k: b"jpg")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "true false", ""))
    return d


def ask(answer, calls=None):
    def f(role, system, user, **k):
        if calls is not None:
            calls.append((system, user))
        return answer
    return f


def log_lines(d):
    return [json.loads(x) for x in (d / "daily" / "2026-12-11" / "evening" / "heal.jsonl").read_text().splitlines()]


def test_a_not_whitelisted_action_becomes_give_up(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "d", "action": "delete_everything", "args": {}}))
    r = heal.step("2026-12-11", "evening", "youtube", "film-x", 1)
    assert r["directive"] == "give_up" and heal.directive_line(r).startswith("HEAL give_up")
    assert log_lines(chan)[0]["action"] == "give_up"


def test_captcha_in_the_evidence_gives_up_without_asking_the_llm(chan, monkeypatch):
    (chan / "daily" / "2026-12-11" / "evening" / "ig.log").write_text("Instagram shows a CAPTCHA, please verify it's you\n")
    calls = []
    monkeypatch.setattr(llm, "ask", ask({"action": "retry_platform"}, calls))
    r = heal.step("2026-12-11", "evening", "instagram", "film-x", 1)
    assert r["directive"] == "give_up" and calls == [] and "owner" in r["why"]


def test_verify_posted_records_the_url_and_heals(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "the Reel was live", "action": "verify_posted", "args": {}}))
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: 'VERIFIED {"platform":"instagram","found":true,"url":"https://www.instagram.com/reel/AAA/"}')
    r = heal.step("2026-12-11", "evening", "instagram", "film-x", 1)
    assert r["directive"] == "healed"
    assert "film-x https://www.instagram.com/reel/AAA/" in (paths.INSTAGRAM / "posted.log").read_text()


def test_verify_posted_not_found_means_retry(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "d", "action": "verify_posted"}))
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: 'VERIFIED {"platform":"youtube","found":false,"url":""}')
    r = heal.step("2026-12-11", "evening", "youtube", "film-x", 1)
    assert r["directive"] == "retry" and not (paths.YOUTUBE / "uploads_ok.txt").exists()


def test_flags_for_the_retry(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "d", "action": "find_youtube_draft"}))
    assert heal.directive_line(heal.step("2026-12-11", "evening", "youtube", "film-x", 1)) == "HEAL retry skip_upload"
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "d", "action": "switch_x_mode"}))
    assert heal.directive_line(heal.step("2026-12-11", "evening", "youtube", "film-x", 2)) == "HEAL retry x_mode"


def test_llm_down_means_give_up_with_the_reason(chan, monkeypatch):
    def boom(*a, **k):
        raise llm.LLMAborted("aborted on the llm-manager page")
    monkeypatch.setattr(llm, "ask", boom)
    r = heal.step("2026-12-11", "evening", "youtube", "film-x", 1)
    assert r["directive"] == "give_up" and "aborted" in r["why"]


def test_dry_run_executes_nothing(chan, monkeypatch):
    ran = []
    monkeypatch.setattr(llm, "ask", ask({"diagnosis": "d", "action": "restart_container"}))
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: ran.append(1) or "")
    r = heal.step("2026-12-11", "evening", "youtube", "film-x", 1, dry_run=True)
    assert r["directive"] == "restart_container" and ran == []
