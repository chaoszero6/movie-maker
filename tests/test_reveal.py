"""A face that comes into view mid-shot (the camera tilts up from the legs): the sheet goes to H3, and optionally
the last frame is painted too and the clip runs first-to-last."""
from moviemaker import agent, config
from moviemaker.keyframes import reveals
from moviemaker.schema import Plan


def plan(flags=False):
    a = {"id": "a", "duration_s": 5, "characters": ["maya"], "keyframe_prompt": "Close-up of Maya's feet in silver anklets on the stone steps.",
         "video_prompt": "The camera slowly tilts up from her feet to her smiling face.",
         "blocking": [{"character": "maya", "frame": "center", "posture": "standing", "place": "on the steps"}]}
    if flags:
        a["keyframe_prompt"] = "Maya on the steps."
        a["blocking"][0]["face_visible"] = False
        a["blocking_end"] = [dict(a["blocking"][0], face_visible=True, visible="waist up")]
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "d"}],
        "locations": [{"id": "steps", "name": "Steps", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "steps", "shots": [a,
            {"id": "b", "duration_s": 3, "characters": ["maya"], "keyframe_prompt": "Medium shot of Maya.", "video_prompt": "She waves."}]}]})


def _specs(tmp_path, p, **render):
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    r = config.default_render() | {"keyframe_mode": "shot", "clip_mode": "auto"}
    r.pop("reveal_fix"); r.pop("clip_refs"); r.pop("mid_frames"); r.pop("character_sheet")
    return agent.specs(base | {"render": r | render}, p, s, tmp_path)


def test_reveal_detection():
    assert reveals(plan(), plan().scenes[0].shots[0]) == ["maya"]
    assert reveals(plan(True), plan(True).scenes[0].shots[0]) == ["maya"]
    assert reveals(plan(), plan().scenes[0].shots[1]) == []
    p = plan(True)
    p.scenes[0].shots[0].blocking_end[0].face_visible = False          # still hidden at the end: no reveal
    assert reveals(p, p.scenes[0].shots[0]) == []


def test_old_projects_are_unchanged(tmp_path):
    a = _specs(tmp_path, plan())
    assert "a~end" not in a["keyframes"] and a["clips"]["a"]["mode"] == "i2va" and a["clips"]["a"]["refs"] == []
    assert a["clips"]["b"] == _specs(tmp_path, plan(), reveal_fix="end_keyframe")["clips"]["b"]


def test_refs_fix_gives_h3_the_sheet(tmp_path):
    c = _specs(tmp_path, plan(), reveal_fix="refs")["clips"]["a"]
    assert c["mode"] == "i2va" and c["refs"] == [("character:maya", "Maya")] and "<Picture 1> is Maya." in c["prompt"]


def test_end_keyframe_fix_paints_the_last_frame(tmp_path):
    sp = _specs(tmp_path, plan(True), reveal_fix="end_keyframe")
    e = sp["keyframes"]["a~end"]
    assert e["refs"][-1] == ("keyframe:a", "the first frame of this shot")
    assert "FIRST frame of this same shot" in e["prompt"] and "Maya's face is fully visible" in e["prompt"]
    assert "waist up" in e["prompt"]
    c = sp["clips"]["a"]
    assert c["mode"] == "fl2va" and c["first"] == "a" and c["last"] == "a~end" and c["refs"]
    assert not e["current"] and "b~end" not in sp["keyframes"]
    # a shot set to fl2va into the next shot (continuous) or ref2va gets no end frame
    p = plan(True)
    p.scenes[0].shots[0].overrides.mode = "ref2va"
    assert "a~end" not in _specs(tmp_path, p, reveal_fix="end_keyframe")["keyframes"]


def test_end_frame_follows_the_first_frame(tmp_path):
    p = plan(True)
    one = _specs(tmp_path, p, reveal_fix="end_keyframe")["keyframes"]["a~end"]["sig"]
    p.scenes[0].shots[0].keyframe_prompt = "Maya on the steps at dusk."
    assert _specs(tmp_path, p, reveal_fix="end_keyframe")["keyframes"]["a~end"]["sig"] != one


def test_end_frame_api(tmp_path, monkeypatch):
    """keyframe:<sid>~end goes through the ordinary keyframe endpoints: edit, pick, upload, regenerate."""
    import io
    from fastapi.testclient import TestClient
    from PIL import Image
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    queued = []
    monkeypatch.setattr(appmod.worker, "submit", lambda task: queued.append(task))
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render() | {"keyframe_mode": "shot", "reveal_fix": "end_keyframe"},
                    models=s["models"], llm={"planner": "local"}, settings=s)
    p.write_plan(plan(True))
    for f in ("a.png", "a-end.png", "a-end-2.png"):
        Image.new("RGB", (64, 32), "grey").save(p.dir / "keyframes" / f)
    p.update(lambda d: d["shots"].update({"a": {"keyframe": {"file": "keyframes/a.png", "sig": "x", "hard": "h"}},
                                          "a~end": {"keyframe": {"file": "keyframes/a-end.png", "sig": "x", "hard": "h",
                                                                 "candidates": ["keyframes/a-end.png", "keyframes/a-end-2.png"]}}}))
    c = TestClient(appmod.app)
    r = c.post(f"/api/projects/{p.id}/images/edit", data={"target": "keyframe:a~end", "kind": "instruct",
                                                          "prompt": "make her smile", "character": "maya"})
    assert r.status_code == 200, r.text
    assert p.load()["edits_pending"][0]["source"] == "keyframes/a-end.png"
    assert c.post(f"/api/projects/{p.id}/shots/a~end/keyframe/pick", json={"index": 1}).status_code == 200
    assert p.load()["shots"]["a~end"]["keyframe"]["file"] == "keyframes/a-end-2.png"
    buf = io.BytesIO()
    Image.new("RGB", (64, 32), "white").save(buf, "PNG")
    r = c.post(f"/api/projects/{p.id}/shots/a~end/keyframe/upload", files={"file": ("u.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    assert p.load()["shots"]["a~end"]["keyframe"]["user"] is True
    r = c.post(f"/api/projects/{p.id}/shots/a~end/keyframe/regenerate", json={"prompt": "Maya smiling, waist up."})
    assert r.status_code == 200, r.text
    assert p.plan().scenes[0].shots[0].end_keyframe_prompt == "Maya smiling, waist up."
    assert p.plan().scenes[0].shots[0].keyframe_prompt == "Maya on the steps."


def test_chained_reveal_gets_an_end_frame(tmp_path):
    """Scene mode: the face comes into view in a shot that continues the previous clip."""
    p = plan(True)
    a, b = p.scenes[0].shots
    a.blocking[0].face_visible, a.blocking_end = False, [a.blocking[0].model_copy()]           # a: still hidden
    b.start, b.video_prompt = "continue", "The camera keeps tilting up to her smiling face."
    b.blocking = [a.blocking[0].model_copy()]
    b.blocking_end = [a.blocking[0].model_copy(update={"face_visible": True, "visible": "face and shoulders"})]
    sp = _specs(tmp_path, p, keyframe_mode="scene", reveal_fix="end_keyframe")
    assert "a~end" not in sp["keyframes"] and "b~end" in sp["keyframes"]
    e = sp["keyframes"]["b~end"]
    assert e["refs"][-1] == ("keyframe:a", "an earlier frame of this scene") and "earlier frame of this same scene" in e["prompt"]
    c = sp["clips"]["b"]
    assert c["mode"] == "chain" and c["last"] == "b~end" and ("character:maya", "Maya") in c["refs"]
    from moviemaker import workflows as wf
    g, _, _ = wf.h3(mode="chain", prompt="x", frames=45, width=64, height=64, first=None, last="end.png", refs=[],
                    p1={"unet": "u", "clip": "c", "vae": "v", "audio_vae": "a"}, p2={}, render={}, seed=1, seed2=2,
                    previews=None, prefix="p", tail="t.mp4")
    assert any(n["class_type"] == "LoadImage" and n["inputs"].get("image") == "end.png" for n in g.values())
