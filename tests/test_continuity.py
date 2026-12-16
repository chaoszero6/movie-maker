"""Blocking, continuity warnings, and the prompt_rev switch (old projects keep their prompts and signatures)."""
from pathlib import Path

from moviemaker import agent, config
from moviemaker.keyframes import character_prompt, keyframe_prompt, is_contact
from moviemaker.render import video_cast_prompt
from moviemaker.schema import Plan, continuity_problems, plan_problems


def plan():
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 34, "height_cm": 160, "body": "slim", "voice": "soft alto", "description": "d"},
                       {"id": "arjun", "name": "Arjun", "age": 36, "height_cm": 182, "body": "broad", "voice": "deep", "description": "d"}],
        "locations": [{"id": "room", "name": "Room", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "a", "duration_s": 3, "characters": ["maya", "arjun"], "keyframe_prompt": "k1", "video_prompt": "They talk.",
             "blocking": [{"character": "maya", "frame": "left", "posture": "sitting", "place": "on the sofa", "holding_right": "steel cup"},
                          {"character": "arjun", "frame": "right", "posture": "standing", "facing": "Maya"}]},
            {"id": "b", "duration_s": 3, "characters": ["maya", "arjun"], "keyframe_prompt": "k2", "video_prompt": "Maya smiles.",
             "blocking": [{"character": "maya", "frame": "right", "posture": "sitting", "place": "on the sofa"},
                          {"character": "arjun", "frame": "left", "posture": "standing"}]}]}]})


def test_continuity_warnings():
    probs = continuity_problems(plan())
    assert any("steel cup" in p for p in probs)
    assert any("swap sides" in p for p in probs)
    p = plan()
    p.scenes[0].shots[0].video_prompt = "Maya puts the steel cup down and Arjun walks to the left."
    assert continuity_problems(p) == []


def test_prompts_rev1_unchanged_rev2_has_cast():
    p = plan()
    sc, sh = p.scenes[0], p.scenes[0].shots[0]
    old = keyframe_prompt(p, sc, sh, "k1")
    assert "Maya is the person in <image1>." in old and "cm" not in old
    new = keyframe_prompt(p, sc, sh, "k1", rev=2)
    assert "Maya (34-year-old, 160 cm, slim) is the person in <image1>: left, sitting on the sofa" in new
    assert "holding steel cup in the right hand" in new and "Arjun is about 22 cm taller than Maya." in new
    assert "head to the knees" in character_prompt(p, p.characters[0]) and "full body" in character_prompt(p, p.characters[0], 2)
    cast = video_cast_prompt(p, sh)
    assert "Maya (S1), 34-year-old, 160 cm, slim; voice: soft alto" in cast and "Arjun (S2)" in cast and "At the start: Maya left" in cast


def test_specs_legacy_render_equals_rev1(tmp_path):
    p = plan()
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    legacy = config.default_render()
    for k in ("prompt_rev", "keyframe_mode", "character_sheet"):
        legacy.pop(k, None)
    a = agent.specs(base | {"render": legacy}, p, s, tmp_path)
    b = agent.specs(base | {"render": legacy | {"prompt_rev": 1}}, p, s, tmp_path)
    assert {k: v["sig"] for k, v in a["keyframes"].items()} == {k: v["sig"] for k, v in b["keyframes"].items()}
    c = agent.specs(base | {"render": legacy | {"prompt_rev": 2}}, p, s, tmp_path)
    assert c["keyframes"]["a"]["sig"] != a["keyframes"]["a"]["sig"]
    assert "Cast:" in c["clips"]["a"]["prompt"] and "Cast:" not in a["clips"]["a"]["prompt"]


def test_plan_problems_for_new_fields():
    p = plan()
    p.scenes[0].shots[0].blocking[0].character = "ghost"
    p.scenes[0].shots[0].ref_characters = ["ghost"]
    out = plan_problems(p)
    assert any("blocking names" in o for o in out) and any("ref_characters" in o for o in out)
    p = plan()
    p.scenes[0].shots[0].blocking[0].contact = "her head on his shoulder"
    assert is_contact(p.scenes[0].shots[0])


def test_contact_shot_gets_boost_and_pose_changes_sig(tmp_path):
    p = plan()
    p.scenes[0].shots[0].blocking[0].contact = "her head on his right shoulder"
    s = config.load()
    r = config.default_render() | {"qwen_turbo": True, "qwen_cfg": 1.0, "qwen_steps": 8, "keyframe_candidates": 1,
                                    "contact_candidates": 3, "character_sheet": "outfit"}
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    sp = agent.specs(base | {"render": r}, p, s, tmp_path)
    a, b = sp["keyframes"]["a"], sp["keyframes"]["b"]
    assert a["q"][:2] == (20, 3.0) and b["q"][:2] == (8, 1.0)
    assert a["candidates"] == 3 and b["candidates"] == 1
    assert "fused bodies" in a["negative"] and "fused bodies" not in b["negative"]
    assert a["extra_loras"] == [] and len(b["extra_loras"]) == 1
    assert "Exactly 2 people" in a["prompt"]
    (tmp_path / "pose.png").write_bytes(b"x")
    d2 = base | {"render": r, "shots": {"a": {"pose": {"file": "pose.png"}}}}
    c = agent.specs(d2, p, s, tmp_path)["keyframes"]["a"]
    assert "exactly as posed in <image4>" in c["prompt"] and c["sig"] != a["sig"] and c["pose"] == "pose.png"


def test_contact_image_count_follows_setting(tmp_path):
    """0 = same as other shots (the new default); a number sets it; a project without the key keeps the old 3."""
    p = plan()
    p.scenes[0].shots[0].blocking[0].contact = "her head on his right shoulder"
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    r = config.default_render() | {"keyframe_candidates": 2}
    assert config.default_render()["contact_candidates"] == 0

    def n(render):
        k = agent.specs(base | {"render": render}, p, s, tmp_path)["keyframes"]
        return k["a"]["candidates"], k["b"]["candidates"]
    assert n(r | {"contact_candidates": 0}) == (2, 2)
    assert n(r | {"contact_candidates": 1}) == (1, 2)
    assert n(r | {"contact_candidates": 4}) == (4, 2)
    old = dict(r)
    old.pop("contact_candidates")
    assert n(old) == (3, 2)
    assert n(old | {"keyframe_candidates": 4}) == (4, 4)
