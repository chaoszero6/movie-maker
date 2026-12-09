"""Director chat history is kept in chat.json; apply checks the plan hasn't changed."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker import config
    from moviemaker.project import new_project
    from moviemaker.schema import Plan
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    p.write_plan(Plan.model_validate({"title": "T", "logline": "", "style": "s", "characters": [],
        "locations": [{"id": "room", "name": "Room", "description": "a room"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "a", "duration_s": 2, "keyframe_prompt": "k", "video_prompt": "v1"}]}]}))
    ops = [{"op": "update_shot", "shot_id": "a", "fields": {"video_prompt": "v2"}}]
    monkeypatch.setattr(appmod.agent, "propose", lambda *a, **k: {"summary": "changes v", "ops": ops})
    return TestClient(appmod.app), p


def test_chat_persists_and_applies(env):
    c, p = env
    r = c.post(f"/api/projects/{p.id}/chat", json={"message": "change it"}).json()
    items = c.get(f"/api/projects/{p.id}/chat").json()["items"]
    assert len(items) == 1 and items[0]["status"] == "pending" and items[0]["id"] == r["id"]
    assert c.post(f"/api/projects/{p.id}/chat_apply", json={"id": r["id"]}).status_code == 200
    assert c.get(f"/api/projects/{p.id}/chat").json()["items"][0]["status"] == "applied"
    assert p.plan().scenes[0].shots[0].video_prompt == "v2"


def test_apply_outdated_is_409(env):
    c, p = env
    r1 = c.post(f"/api/projects/{p.id}/chat", json={"message": "one"}).json()
    r2 = c.post(f"/api/projects/{p.id}/chat", json={"message": "two"}).json()
    assert c.post(f"/api/projects/{p.id}/chat_apply", json={"id": r1["id"]}).status_code == 200
    assert c.post(f"/api/projects/{p.id}/chat_apply", json={"id": r2["id"]}).status_code == 409
    c.post(f"/api/projects/{p.id}/chat_discard", json={"id": r2["id"]})
    c.post(f"/api/projects/{p.id}/chat_clear", json={})
    assert c.get(f"/api/projects/{p.id}/chat").json()["items"] == []
