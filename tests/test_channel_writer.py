import json

import pytest

from channel import llm, paths, settings, writer
from tests._chan import patch_paths

STORY = "அம்மா! இங்க வா! " * 20


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    (d / "queue").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(writer, "RULES", d / "rules.md"); (d / "rules.md").write_text("rules")
    monkeypatch.setattr(writer, "RUNBOOK", d / "rb.md")
    (d / "queue" / "25-old").mkdir(parents=True)
    return d


def test_next_number_follows_the_queue(chan):
    assert writer.next_nn() == "26"


def mm_answer(**kw):
    return {"slug": "kutty-megam", "title": "Kutty Megam", "story": STORY, "notes": "warm", "youtube_md": "1. `t`\n#shorts\n", "idea_row": "| 26 | kutty-megam | sky | a | b |", **kw}


def test_moviemaker_entry_is_a_draft_unless_auto_ready(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: mm_answer())
    rid = "r1"; (paths.WRITER / rid).mkdir(parents=True)
    r = writer.make_one(rid, {"engine": "moviemaker", "hint": "", "auto_ready": False})
    e = paths.QUEUE / "26-kutty-megam"
    assert r["ok"] and not r["ready"] and not (e / "ready").exists()
    assert json.loads((e / "mm.json").read_text())["input_kind"] == "story" and (e / "youtube.md").is_file()
    assert "kutty-megam" in paths.USED_IDEAS.read_text()
    r = writer.make_one(rid, {"engine": "moviemaker", "hint": "", "auto_ready": True})
    assert r["ready"] and (paths.QUEUE / "27-kutty-megam" / "ready").is_file()


def test_a_story_with_a_banned_word_never_becomes_ready(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: mm_answer(story=STORY + " ஐயோ!"))
    (paths.WRITER / "r").mkdir(parents=True)
    r = writer.make_one("r", {"engine": "moviemaker", "auto_ready": True})
    assert not r["ok"] and not r["ready"] and "ஐயோ" in r["detail"]


def test_json_writer_repairs_with_the_checker_output_then_stops_at_three(chan, monkeypatch):
    settings.save({"llm": {"writer": {"backend": "llm-manager", "model": "m"}}})
    asked = []
    monkeypatch.setattr(llm, "ask", lambda role, system, user, **k: asked.append(user) or {"slug": "ant-story", "film_py": "print('built')\n", "idea_row": ""})
    results = iter([(False, "check_plan: clip 2 too long"), (False, "again"), (False, "still")])
    monkeypatch.setattr(writer, "check_entry", lambda e: next(results))
    (paths.WRITER / "r").mkdir(parents=True)
    entry = writer._legacy_json("r", {"hint": "x"}, "26")
    assert entry.name == "26-ant-story" and len(asked) == 3
    assert "clip 2 too long" in asked[1] and "Previous film.py" in asked[1]
    assert (paths.WRITER / "r" / "last_error_26.txt").read_text() == "still"


def test_json_writer_stops_when_the_checks_pass(chan, monkeypatch):
    settings.save({"llm": {"writer": {"backend": "llm-manager", "model": "m"}}})
    monkeypatch.setattr(llm, "ask", lambda *a, **k: {"slug": "ant-story", "film_py": "print('built')\n", "idea_row": "| 26 | ant-story | a | b | c |"})
    monkeypatch.setattr(writer, "check_entry", lambda e: (True, "[ok]"))
    (paths.WRITER / "r").mkdir(parents=True)
    assert writer._legacy_json("r", {}, "26").name == "26-ant-story"
    assert "ant-story" in paths.USED_IDEAS.read_text()


def test_bad_slug_is_refused(chan, monkeypatch):
    settings.save({"llm": {"writer": {"backend": "llm-manager", "model": "m"}}})
    monkeypatch.setattr(llm, "ask", lambda *a, **k: {"slug": "../evil", "film_py": ""})
    with pytest.raises(llm.LLMError):
        writer._legacy_json("r", {}, "26")


def test_run_records_the_outcome(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: mm_answer())
    rid = "run1"; (paths.WRITER / rid).mkdir(parents=True)
    (paths.WRITER / rid / "request.json").write_text(json.dumps({"engine": "moviemaker", "count": 2, "auto_ready": True, "kind": "hint"}))
    assert writer.run(rid) == 0
    st = json.loads((paths.WRITER / rid / "status.json").read_text())
    assert st["state"] == "done" and len(st["entries"]) == 2 and all(e["ready"] for e in st["entries"])
    assert writer.list_requests()[0]["id"] == "run1"
