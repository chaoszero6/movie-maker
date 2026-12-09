"""Signatures stay stable while a film is being made, and edits make only their dependants stale."""
from pathlib import Path

from moviemaker import agent, config
from moviemaker.schema import Plan


def setup(tmp_path: Path):
    plan = Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "ann", "name": "Ann", "age": 30, "description": "d"}],
        "locations": [{"id": "room", "name": "Room", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "a", "duration_s": 2, "characters": ["ann"], "keyframe_prompt": "k1", "video_prompt": "v1",
             "continuous_with_next": True},
            {"id": "b", "duration_s": 2, "characters": ["ann"], "keyframe_prompt": "k2", "video_prompt": "v2"}]}]})
    s = config.load()
    data = {"render": config.default_render() | {"keyframe_mode": "shot", "prompt_rev": 1}, "models": s["models"], "refs": {}, "shots": {}, "title": "T",
            "previews": {}, "seed_offsets": {}, "rating": "adult"}
    return plan, s, data


def put(tmp_path, data, group, key, spec, name):
    f = tmp_path / name
    f.write_bytes(b"x")
    e = {"file": name, "sig": spec["sig"], "hard": spec["hard"]}
    if group == "refs":
        data["refs"][key] = e
    else:
        data["shots"].setdefault(key, {})[group] = e


def test_keyframe_sig_stable_when_refs_appear(tmp_path):
    plan, s, data = setup(tmp_path)
    sp = agent.specs(data, plan, s, tmp_path)
    kf_before = {k: v["sig"] for k, v in sp["keyframes"].items()}
    for k, v in sp["refs"].items():                      # refs and keyframes made in the same round
        put(tmp_path, data, "refs", k, v, k.replace(":", "_") + ".png")
    for k, v in sp["keyframes"].items():
        put(tmp_path, data, "keyframe", k, v, f"{k}.png")
    sp2 = agent.specs(data, plan, s, tmp_path)
    assert {k: v["sig"] for k, v in sp2["keyframes"].items()} == kf_before
    assert all(v["current"] for v in sp2["keyframes"].values())


def test_patched_clip_and_picked_candidate_make_downstream_stale(tmp_path):
    plan, s, data = setup(tmp_path)
    sp = agent.specs(data, plan, s, tmp_path)
    for k, v in sp["refs"].items():
        put(tmp_path, data, "refs", k, v, k.replace(":", "_") + ".png")
    for k, v in agent.specs(data, plan, s, tmp_path)["keyframes"].items():
        put(tmp_path, data, "keyframe", k, v, f"{k}.png")
    for k, v in agent.specs(data, plan, s, tmp_path)["clips"].items():
        put(tmp_path, data, "clip", k, v, f"{k}.mp4")
    sp = agent.specs(data, plan, s, tmp_path)
    data["film"] = {"sig": sp["film"]["sig"], "file": "T.mp4"}
    (tmp_path / "T.mp4").write_bytes(b"x")
    assert agent.impact(data, plan, s, tmp_path) == {"plan": False, "refs": [], "keyframes": [], "clips": [], "reangles": [],
                                                     "chain_cascade": [], "sound": [], "film": False}
    # a review patch swaps the clip file, keeping its signature: only the film is redone
    (tmp_path / "a-fix.mp4").write_bytes(b"x")
    data["shots"]["a"]["clip"]["file"] = "a-fix.mp4"
    imp = agent.impact(data, plan, s, tmp_path)
    assert imp["clips"] == [] and imp["film"] is True
    # picking another keyframe candidate redoes that shot's clip and the clip that ends on it (fl2va), not more
    (tmp_path / "b-c2.png").write_bytes(b"x")
    data["shots"]["b"]["keyframe"]["file"] = "b-c2.png"
    imp = agent.impact(data, plan, s, tmp_path)
    assert sorted(imp["clips"]) == ["a", "b"] and imp["keyframes"] == []
