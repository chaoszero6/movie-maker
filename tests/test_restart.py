"""Restart from a stage: that stage and every later one start fresh, earlier ones are kept, nothing is deleted."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker import agent, config  # noqa: E402
from moviemaker.project import new_project  # noqa: E402
from moviemaker.schema import Plan  # noqa: E402

PLAN = {"title": "T", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "d"}],
        "locations": [{"id": "room", "name": "Room", "description": "a room"}],
        "scenes": [{"id": "s1", "location_id": "room", "shots": [
            {"id": "a", "characters": ["maya"], "keyframe_prompt": "k", "video_prompt": "v1"},
            {"id": "b", "characters": ["maya"], "keyframe_prompt": "k", "video_prompt": "v2"}]}]}


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    p = new_project(title="T", input_kind="hint", text="a hint", notes="", run_mode="autonomous",
                    render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    p.write_story("a story")
    p.write_plan(Plan.model_validate(PLAN))
    (p.dir / "work" / "plan_parts").mkdir(parents=True)
    (p.dir / "work" / "plan_parts" / "bible.json").write_text("{}")
    files = {}
    for rel in ("refs/maya.png", "refs/room.png", "refs/maya-upload.png", "keyframes/a.png", "keyframes/b-upload.png",
                "clips/a.mp4", "clips/b.mp4"):
        f = p.dir / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
        files[rel] = f

    def fn(d):
        d["refs"] = {"character:maya": {"file": "refs/maya-upload.png", "user": True, "pinned": True},
                     "location:room": {"file": "refs/room.png", "sig": "r"}}
        d["shots"] = {"a": {"keyframe": {"file": "keyframes/a.png", "sig": "k"}, "review_tries": {"x": 2},
                            "clip": {"file": "clips/a.mp4", "sig": "c"}},
                      "b": {"keyframe": {"file": "keyframes/b-upload.png", "user": True, "pinned": True},
                            "clip": {"file": "clips/b.mp4", "sig": "c"}}}
        d["approvals"] = {"plan": True, "keyframes": True}
    p.update(fn)
    return p, files


def test_from_clips_keeps_images(proj):
    p, files = proj
    out = agent.restart_from(p, "clips")
    d = p.load()
    assert sorted(out["clips"]) == ["a", "b"] and out["keyframes"] == [] and out["refs"] == []
    assert all("clip" not in st and "keyframe" in st for st in d["shots"].values())
    assert d["approvals"] == {"plan": True, "keyframes": True}
    assert d["seed_offsets"] == {"clip:a": 1, "clip:a:p2": 1, "clip:b": 1, "clip:b:p2": 1}
    assert all(f.is_file() for f in files.values())                  # nothing deleted


def test_from_keyframes_keeps_uploads_and_refs(proj):
    p, _ = proj
    out = agent.restart_from(p, "keyframes")
    d = p.load()
    assert out["keyframes"] == ["a"]                                   # b is an upload: kept
    assert "keyframe" not in d["shots"]["a"] and "review_tries" not in d["shots"]["a"]
    assert d["shots"]["b"]["keyframe"]["user"]
    assert set(d["refs"]) == {"character:maya", "location:room"}
    assert d["approvals"]["keyframes"] is False and d["approvals"]["plan"] is True


def test_from_refs_without_uploads_or_new_seeds(proj):
    p, _ = proj
    out = agent.restart_from(p, "refs", new_seeds=False, keep_uploads=False)
    d = p.load()
    assert sorted(out["refs"]) == ["character:maya", "location:room"] and d["refs"] == {}
    assert sorted(out["keyframes"]) == ["a", "b"]
    assert not d.get("seed_offsets")


def test_from_plan_sets_the_plan_aside(proj):
    p, _ = proj
    out = agent.restart_from(p, "plan")
    d = p.load()
    assert p.plan() is None and p.story() == "a story"
    assert any(m.startswith("plan.") and m.endswith(".json.old") for m in out["moved"])
    assert not (p.dir / "work" / "plan_parts").exists()
    assert d["refs"] == {} and d["shots"] == {} and d["approvals"] == {"plan": False, "keyframes": False}


def test_from_story(proj):
    p, _ = proj
    out = agent.restart_from(p, "story")
    assert p.story() == "" and p.plan() is None
    assert len([m for m in out["moved"] if m.startswith("story.")]) == 1
    assert p.load()["state"]["status"] == "idle"


def test_scope_preview_changes_nothing(proj):
    p, _ = proj
    before = p.load()
    assert agent.restart_scope(before, "keyframes")["keyframes"] == ["a"]
    assert p.load()["shots"] == before["shots"]
    with pytest.raises(ValueError):
        agent.restart_scope(before, "film")


def test_api_restart(proj, monkeypatch):
    from fastapi.testclient import TestClient
    import server.app as appmod
    submitted = []
    monkeypatch.setattr(appmod.worker, "submit", lambda task: submitted.append(task))
    p, _ = proj
    c = TestClient(appmod.app)
    assert c.post(f"/api/projects/{p.id}/restart", json={"from": "nope"}).status_code == 400
    r = c.post(f"/api/projects/{p.id}/restart", json={"from": "clips", "preview": True}).json()
    assert sorted(r["clips"]) == ["a", "b"] and "clip" in p.load()["shots"]["a"] and not submitted
    r = c.post(f"/api/projects/{p.id}/restart", json={"from": "clips"}).json()
    assert sorted(r["clips"]) == ["a", "b"] and len(submitted) == 1
    assert "clip" not in p.load()["shots"]["a"]
    p.update(lambda d: d.update(refused="no"))
    assert c.post(f"/api/projects/{p.id}/restart", json={"from": "plan"}).status_code == 403
