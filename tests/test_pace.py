"""Pace: the prompts get the pace text, dialogue must fit the shot at that pace, series default to slow."""
from moviemaker import config, planner
from moviemaker.llm import Client
from moviemaker.planner import BibleOut, SceneBrief


def test_ctx_has_pace_text():
    assert "Slow pace" in planner._ctx({"pace": "slow"})["pace"]
    assert "Normal pace" in planner._ctx({})["pace"]
    for name in ("hint", "planner", "shot_prompt_guide", "series"):
        assert "{{pace}}" in config.prompt_text(name)


def test_dialogue_must_fit(monkeypatch):
    seen = {}

    def fake_json(self, model, system, user, images=None, extra_check=None, on_wait=None):
        out = model.model_validate({"shots": [{"id": "s1_01", "duration_s": 3, "characters": [],
            "keyframe_prompt": "k", "video_prompt": 'Ann: "' + " ".join(["word"] * 30) + '"'}]})
        seen["probs"] = extra_check(out)
        return out
    monkeypatch.setattr(Client, "json", fake_json)
    llm = Client({"provider": "openai", "base_url": "http://x/v1", "model": "m", "api_key": "k"}, "t")
    bible = BibleOut(title="T", logline="", style="s", characters=[], locations=[{"id": "r", "name": "R", "description": "d"}], scenes=[])
    scene = SceneBrief(id="s1", title="t", summary="s", location_id="r", target_seconds=3)
    planner.write_shots(llm, "story", bible, scene, "", config.default_render() | {"pace": "slow"}, lambda m: None, [])
    assert any("don't fit" in p for p in seen["probs"])


def test_series_defaults_slow(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    c = TestClient(appmod.app)
    pid = c.post("/api/projects", json={"kind": "series", "text": "a premise", "start": False}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["render"]["pace"] == "slow"
    pid2 = c.post("/api/projects", json={"text": "a story", "start": False}).json()["id"]
    assert c.get(f"/api/projects/{pid2}").json()["render"]["pace"] == "normal"
