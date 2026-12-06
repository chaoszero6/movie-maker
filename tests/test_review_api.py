"""Review endpoints: comment → (mocked) LLM fix plan → apply queues patches and edits the plan for reshoots."""
import shutil
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker import assemble as asm, config
    from moviemaker.project import new_project
    from moviemaker.schema import Plan
    from tests.test_assemble_review import clip
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    plan = Plan.model_validate({"title": "T", "logline": "", "style": "s", "characters": [], "locations": [{"id": "room", "name": "Room", "description": "a room"}],
                                "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
                                    {"id": "a", "duration_s": 2, "keyframe_prompt": "k", "video_prompt": "v1"},
                                    {"id": "b", "duration_s": 2, "keyframe_prompt": "k", "video_prompt": "v2"}]}]})
    p.write_plan(plan)
    ca, cb = clip(p.dir / "clips" / "a.mp4", 56, "red", 400), clip(p.dir / "clips" / "b.mp4", 56, "blue", 600)
    out, tl = asm.assemble(clips=[(ca, False, "s1", "a"), (cb, False, "s1", "b")],
                           render=dict(config.default_render(), title_card=False, transition="cut",
                                       output_resize="none"), size=(320, 176), title="T", work=p.dir / "work",
                           out=p.dir / "T.mp4", music=None, log=lambda m: None)
    p.update(lambda d: d.update(film={"file": "T.mp4", "sig": "x", "timeline": tl}, shots={
        "a": {"clip": {"file": "clips/a.mp4", "mode": "i2va"}}, "b": {"clip": {"file": "clips/b.mp4", "mode": "i2va"}}}))
    return TestClient(appmod.app), p, appmod


def test_review_flow(env, monkeypatch):
    c, p, appmod = env
    r = c.get(f"/api/projects/{p.id}/review").json()
    assert [t["shot"] for t in r["timeline"]] == ["a", "b"] and r["peaks"] and r["thumbs"]
    cm = c.post(f"/api/projects/{p.id}/review/comments", json={"start": 1.5, "end": 3.0, "text": "glitch"}).json()
    assert [m["shot"] for m in cm["shots"]] == ["a", "b"]
    assert cm["shots"][0]["start_frame"] == 36 and cm["shots"][1]["end_frame"] == 15

    from moviemaker import reviewer

    def fake_plan(llm, context, style, images, log, check, extra=""):
        fp = reviewer.FixPlan(summary="s", fixes=[
            reviewer.Fix(comment_id=cm["id"], action="patch", shot_id="a", start_frame=36, end_frame=55, prompt="p"),
            reviewer.Fix(comment_id=cm["id"], action="reshoot", shot_id="b", prompt="new v2")])
        assert check(fp) == []
        bad = reviewer.FixPlan(summary="s", fixes=[reviewer.Fix(comment_id="nope", action="trim", shot_id="a",
                                                                start_frame=50, end_frame=90)])
        assert len(check(bad)) == 2
        return fp
    monkeypatch.setattr(reviewer, "plan_fixes", fake_plan)

    class L:
        vision = False
    monkeypatch.setattr(appmod, "client", lambda s, name: L())
    fp = c.post(f"/api/projects/{p.id}/review/plan", json={}).json()
    assert [f["action"] for f in fp["fixes"]] == ["patch", "reshoot"]
    r = c.post(f"/api/projects/{p.id}/review/apply", json={"fixes": fp["fixes"]})
    assert r.status_code == 200, r.text
    d = p.load()
    assert [f["shot_id"] for f in d["fixes_pending"]] == ["a"]
    assert p.plan().shot("b")[1].video_prompt == "new v2"
    assert d["review"]["fix_plan"] is None
    assert d["review"]["comments"][0]["status"] == "fixing"
