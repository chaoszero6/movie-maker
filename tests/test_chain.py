"""One keyframe per scene: later shots continue from the previous clip (its tail) or cut to a new angle."""
import shutil

import pytest

from moviemaker import agent, config
from moviemaker import assemble as asm
from moviemaker import workflows as wf
from moviemaker.render import shot_start
from moviemaker.schema import Plan, plan_problems
from tests.test_assemble_review import clip


def plan():
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "a", "name": "Ann", "age": 30, "description": "d"},
                       {"id": "b", "name": "Bob", "age": 31, "description": "d"}],
        "locations": [{"id": "room", "name": "Room", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "s1_01", "duration_s": 5, "characters": ["a"], "keyframe_prompt": "k1", "video_prompt": "v1"},
            {"id": "s1_02", "duration_s": 5, "characters": ["a", "b"], "keyframe_prompt": "", "video_prompt": "v2", "start": "continue"},
            {"id": "s1_03", "duration_s": 5, "characters": ["a", "b"], "keyframe_prompt": "", "video_prompt": "v3", "start": "cut",
             "camera": {"view": "right side view", "elevation": "eye-level shot", "distance": "wide shot"}}]},
            {"id": "s2", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "s2_01", "duration_s": 5, "characters": ["a"], "keyframe_prompt": "k4", "video_prompt": "v4"}]}]})


def base(tmp_path, **render):
    s = config.load()
    r = config.default_render() | {"keyframe_mode": "scene", "clip_refs": "off", "character_sheet": "outfit"} | render
    return plan(), s, {"render": r, "models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {},
                       "seed_offsets": {}, "rating": "adult"}


def test_shot_start_rules():
    p = plan()
    sc = p.scenes[0]
    assert [shot_start(sc, sh, "scene") for sh in sc.shots] == ["keyframe", "continue", "cut"]
    assert shot_start(p.scenes[1], p.scenes[1].shots[0], "scene") == "keyframe"     # a scene's first shot
    assert [shot_start(sc, sh, "shot") for sh in sc.shots] == ["keyframe"] * 3


def test_plan_allows_empty_keyframe_prompt_only_in_scene_mode():
    assert plan_problems(plan(), {"keyframe_mode": "scene"}) == []
    assert any("must not be empty" in p for p in plan_problems(plan(), {"keyframe_mode": "shot"}))


def test_chain_graph(models, render):
    p1 = dict(models["video_pass1"])
    p2 = dict(models["video_pass2"], enabled=False, scale=1.0, steps=4, denoise=0.35, inherit_loras=True)
    g, _, _ = wf.h3(mode="chain", prompt="x", frames=141, width=864, height=480, first=None, last=None, refs=["r.png"],
                    p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t", tail="abc.mp4")
    classes = [n["class_type"] for n in g.values()]
    assert "LoadVideo" in classes and "GetVideoComponents" in classes
    guide = next(n for n in g.values() if n["class_type"] == "MiniMaxH3AddGuide")
    assert guide["inputs"]["frame_idx"] == 0 and "audio" in guide["inputs"]
    enc = next(n for n in g.values() if n["class_type"] == "MiniMaxH3ReferenceToVideo")
    assert "ref_images.ref_image_0" in enc["inputs"]
    g2, _, _ = wf.h3(mode="chain", prompt="x", frames=141, width=864, height=480, first=None, last=None, refs=[],
                     p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t", tail="abc.png")
    assert "LoadVideo" not in [n["class_type"] for n in g2.values()]
    with pytest.raises(ValueError):
        wf.h3(mode="chain", prompt="x", frames=141, width=864, height=480, first=None, last=None, refs=[], p1=p1,
              p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t")


def test_specs_scene_mode(tmp_path):
    p, s, d = base(tmp_path)
    sp = agent.specs(d, p, s, tmp_path)
    assert list(sp["keyframes"]) == ["s1_01", "s2_01"] and list(sp["reangles"]) == ["s1_03"]
    c2, c3 = sp["clips"]["s1_02"], sp["clips"]["s1_03"]
    assert c2["mode"] == "chain" and c2["tail_of"] == "s1_01" and c2["trim_first"] == 22 and c2["first"] is None
    assert c2["frames"] == 141                                  # 5 s + the 22-frame overlap on the 5+17n grid
    assert [k for k, _ in c2["refs"]] == ["character:b"]        # only the person new to the shot
    assert "continues seamlessly" in c2["prompt"] and "<Picture 1> is Bob." in c2["prompt"]
    assert c3["mode"] == "i2va" and c3["first"] == "s1_03" and c3["tail_of"] is None
    ra = sp["reangles"]["s1_03"]
    assert ra["prompt"] == "<qma> right side view eye-level shot wide shot" and ra["source"] == "s1_02"
    assert any("qma" in l["name"] for l in ra["models"]["loras"]) and ra["q"][:2] == (30, 3.0)
    assert sp["clips"]["s2_01"]["mode"] == "i2va"                # first shot of scene 2 has its own keyframe
    # chain_refs=all gives every character of the shot a sheet
    p, s, d = base(tmp_path, chain_refs="all")
    assert len(agent.specs(d, p, s, tmp_path)["clips"]["s1_02"]["refs"]) == 2


def test_chain_cascade_and_tail_hash(tmp_path):
    p, s, d = base(tmp_path)
    sp = agent.specs(d, p, s, tmp_path)
    # clip 1 rendered and current, with a tail
    (tmp_path / "c1.mp4").write_bytes(b"x")
    d["shots"]["s1_01"] = {"clip": {"file": "c1.mp4", "sig": sp["clips"]["s1_01"]["sig"], "hard": sp["clips"]["s1_01"]["hard"],
                                    "tail": {"file": "t.mp4", "hash": "H1"}, "last": {"file": "l.png", "hash": "L1"}}}
    sp2 = agent.specs(d, p, s, tmp_path)
    assert sp2["clips"]["s1_01"]["current"]
    sig_after = sp2["clips"]["s1_02"]["sig"]
    assert sig_after != sp["clips"]["s1_02"]["sig"]             # it now depends on the real tail, not on "pending"
    # same pictures again (new file, same tail hash): the next shot stays current
    d["shots"]["s1_01"]["clip"]["file"] = "c1b.mp4"
    (tmp_path / "c1b.mp4").write_bytes(b"y")
    assert agent.specs(d, p, s, tmp_path)["clips"]["s1_02"]["sig"] == sig_after
    # different last frames: it becomes stale
    d["shots"]["s1_01"]["clip"]["tail"]["hash"] = "H2"
    assert agent.specs(d, p, s, tmp_path)["clips"]["s1_02"]["sig"] != sig_after


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_tail_extract_trim_and_hash(tmp_path):
    c = clip(tmp_path / "c.mp4", 56, "red", 440)
    tail = asm.extract_tail(c, 22, tmp_path / "tail")
    info = asm.probe(tail)
    assert info["frames"] == 22 and info["audio"]
    still = asm.extract_tail(c, 1, tmp_path / "last")
    assert still.suffix == ".png" and still.is_file()
    h1 = asm.tail_hash(c, 22)
    assert h1 == asm.tail_hash(c, 22) and h1 != asm.tail_hash(clip(tmp_path / "d.mp4", 56, "blue", 440), 22)
    n = asm.normalise(c, tmp_path / "n.mp4", (320, 176), False, trim_first=22)
    assert asm.probe(n)["frames"] == 56 - 22
    n2 = asm.normalise(c, tmp_path / "n2.mp4", (320, 176), True, trim_first=22)
    assert asm.probe(n2)["frames"] == 56 - 22 - 1


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_make_clips_chains_in_film_order(tmp_path, monkeypatch):
    """The clips stage renders in film order, works the specs out again after each job (a clip depends on the
    one before it), and saves the tail/last frame the next shot starts from. ComfyUI is mocked."""
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render() | {"keyframe_mode": "scene", "pass2_enabled": False, "clip_refs": "off"}, models=s["models"],
                    llm={"planner": "local"}, settings=s)
    pl = plan()
    p.write_plan(pl)
    sp = agent.specs(p.load(), pl, s, p.dir)
    from PIL import Image
    for key, spec in sp["refs"].items():            # pictures that already exist
        f = p.dir / "refs" / (key.replace(":", "_") + ".png")
        f.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64)).save(f)
        p.update(lambda d, key=key, f=f, spec=spec: d["refs"].update({key: {"file": p.rel(f), "sig": spec["sig"], "hard": spec["hard"]}}))
    for sid, spec in agent.specs(p.load(), pl, s, p.dir)["keyframes"].items():
        f = p.dir / "keyframes" / f"{sid}.png"
        f.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64)).save(f)
        p.update(lambda d, sid=sid, f=f, spec=spec: d["shots"].setdefault(sid, {}).update(
            keyframe={"file": p.rel(f), "sig": spec["sig"], "hard": spec["hard"]}))
    calls = []

    def fake_clip(comfy, *, mode, tail, first, refs, out, frames, **kw):
        calls.append((out.stem.split("-")[0], mode, tail.name if tail else None, first.name if first else None, len(refs)))
        out.parent.mkdir(parents=True, exist_ok=True)
        clip(out, 56, "red", 440)
        return out, {}

    def fake_image(comfy, *, refs, out, prompt, **kw):
        calls.append((out.stem.split("-")[0], "reangle", prompt, refs[0].name))
        Image.new("RGB", (64, 64)).save(out)
    monkeypatch.setattr(agent, "clip_job", fake_clip)
    monkeypatch.setattr(agent, "image_job", fake_image)
    r = agent.Runner(agent.Task(project=p.id), s, lambda *a: None)
    r.job = {}
    monkeypatch.setattr(r, "_set_job", lambda **k: setattr(r, "job", {"label": "x"}))
    r._make_clips(pl, 4)
    assert [c[0] for c in calls] == ["s1_01", "s1_02", "s1_03", "s1_03", "s2_01"]
    assert calls[0][1] == "i2va" and calls[1][1] == "chain" and calls[1][2].endswith("-tail.mp4") and calls[1][4] == 1
    assert calls[2][1] == "reangle" and calls[2][2].startswith("<qma>") and calls[2][3].endswith("-last.png")
    assert calls[3][1] == "i2va" and calls[3][3].startswith("s1_03")
    d = p.load()
    assert d["shots"]["s1_01"]["clip"]["tail"]["hash"] and d["shots"]["s1_02"]["clip"]["trim_first"] == 22
    assert d["shots"]["s1_03"]["keyframe"]["derived"] == "reangle"
    after = agent.specs(d, pl, s, p.dir)
    assert all(c["current"] for c in after["clips"].values()) and all(c["current"] for c in after["reangles"].values())
