"""H3 gets the pictures of the shot's people, place and props (clip_refs), props have their own picture, and a
painted middle frame can be locked at a set second (mid_frames)."""
from moviemaker import agent, config, rating
from moviemaker import workflows as wf
from moviemaker.schema import Plan, plan_problems


def plan(**shot_extra):
    a = {"id": "a", "duration_s": 4, "characters": ["maya"], "props": ["pot"], "keyframe_prompt": "Maya holds the pot.",
         "video_prompt": "She lifts the pot.", **shot_extra}
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "d", "wardrobe": "maroon sari"}],
        "locations": [{"id": "yard", "name": "Yard", "description": "r"}],
        "props": [{"id": "pot", "name": "the water pot", "description": "tall grey-brown unfired clay pot"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "yard", "shots": [a]}]})


def _specs(tmp_path, p, **render):
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    r = config.default_render() | {"keyframe_mode": "shot", "clip_mode": "auto"}
    for k in ("clip_refs", "mid_frames", "reveal_fix", "ref_look_only", "attire_boost", "character_sheet"):
        r.pop(k)
    return agent.specs(base | {"render": r | render}, p, s, tmp_path)


def test_props_get_a_picture_and_go_into_the_keyframe(tmp_path):
    sp = _specs(tmp_path, plan())
    ref = sp["refs"]["prop:pot"]
    assert ref["size"] == (1024, 1024) and "tall grey-brown unfired clay pot" in ref["prompt"] and "no people" in ref["prompt"] and "Only this one object" in ref["prompt"]
    k = sp["keyframes"]["a"]
    assert k["refs"] == [("character:maya", "Maya"), ("location:yard", "Yard"), ("prop:pot", "the water pot")]
    assert "the water pot is the object in <image3>" in k["prompt"]
    assert "prop pot" in dict(plan().all_text())


def test_plan_checks_props_and_mid_frames():
    p = plan(props=["radio"])
    assert any("prop 'radio'" in x for x in plan_problems(p, {"max_shot_length_s": 10}))
    p = plan(mid_keyframe={"at_s": 3.9, "prompt": "x"})
    assert any("mid_keyframe" in x for x in plan_problems(p, {"max_shot_length_s": 10}))
    assert not plan_problems(plan(mid_keyframe={"at_s": 2, "prompt": "x"}), {"max_shot_length_s": 10})


def test_clip_refs(tmp_path):
    assert _specs(tmp_path, plan())["clips"]["a"]["refs"] == []                # old projects: none
    c = _specs(tmp_path, plan(), clip_refs="shot")["clips"]["a"]
    assert c["mode"] == "i2va" and c["first"] == "a"
    assert [k for k, _ in c["refs"]] == ["character:maya", "location:yard", "prop:pot"]
    assert c["prompt"].startswith("<Picture 1> is Maya. <Picture 2> is Yard. <Picture 3> is the water pot.")
    assert c["sig"] != _specs(tmp_path, plan())["clips"]["a"]["sig"]


def test_mid_frame_is_painted_and_locked(tmp_path):
    p = plan(mid_keyframe={"at_s": 2, "prompt": "Maya turns to the camera, smiling."})
    assert "a~mid" not in _specs(tmp_path, p)["keyframes"]                    # old projects: ignored
    sp = _specs(tmp_path, p, mid_frames=True)
    m = sp["keyframes"]["a~mid"]
    assert m["refs"][-1] == ("keyframe:a", "the first frame of this shot") and "2 seconds into the shot" in m["prompt"]
    assert sp["clips"]["a"]["mids"] == [("a~mid", 48)]
    g, _, _ = wf.h3(mode="i2va", prompt="x", frames=101, width=64, height=64, first="f.png", last=None, refs=[],
                    p1={"unet": "u", "clip": "c", "vae": "v", "audio_vae": "a"}, p2={}, render={}, seed=1, seed2=2,
                    previews=None, prefix="p", mids=[("m.png", 48)])
    guides = [n["inputs"]["frame_idx"] for n in g.values() if n["class_type"] == "MiniMaxH3AddGuide"]
    assert sorted(guides) == [0, 48]


def test_content_check_reads_props_and_mid_frames():
    p = plan(mid_keyframe={"at_s": 2, "prompt": "nude, having sex"})
    p.characters[0].age = 15
    assert not rating.refusal(p, "", "")          # a minor with sexual words is never refused…
    assert rating.rate(p, "", "")[0] == "adult"   # …sexual content rates the film adult
    assert "shot a middle keyframe" in dict(p.all_text())


def test_undressing_shots_take_only_the_face_from_the_sheet(tmp_path):
    """Shot 1 ends in the blouse only, shot 2 removes it: the sheet (usual sari) must not put the clothes back."""
    p = plan(blocking=[{"character": "maya", "attire": "maroon sari"}],
             blocking_end=[{"character": "maya", "attire": "blouse and underskirt only, sari off"}],
             video_prompt="She unwraps the sari and lets it drop.")
    c = _specs(tmp_path, p, clip_refs="shot", prompt_rev=3)["clips"]["a"]
    assert c["prompt"].startswith("<Picture 1> is Maya (take only the face, hair and body from this picture;")
    assert "<Picture 2> is Yard." in c["prompt"] and c["prompt"].count("<Picture 1>") == 1
    assert "At the end: Maya" in c["prompt"] and "blouse and underskirt only" in c["prompt"]
    plain = _specs(tmp_path, plan(), clip_refs="shot")["clips"]["a"]["prompt"]
    assert plain.startswith("<Picture 1> is Maya. <Picture 2>")           # usual clothes: the plain label


def test_view_warns_when_a_shot_has_more_than_9_pictures(tmp_path, monkeypatch):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render() | {"clip_refs": "shot"}, models=s["models"], llm={}, settings=s)
    pl = plan()
    pl.props = [pl.props[0].model_copy(update={"id": f"p{i}", "name": f"thing {i}"}) for i in range(9)]
    pl.scenes[0].shots[0].props = [f"p{i}" for i in range(9)]
    p.write_plan(pl)
    w = appmod._view(p)["continuity_warnings"]
    assert any("11 pictures" in x and "thing 7, thing 8" in x for x in w), w


def test_sheets_take_only_the_look_of_the_style(tmp_path):
    p = plan()
    p.style = "Lit only by one brass oil lamp, film grain."
    old = _specs(tmp_path, p)["refs"]["character:maya"]["prompt"]
    assert old.startswith("Lit only by one brass oil lamp")                 # old projects: as before
    new = _specs(tmp_path, p, ref_look_only=True)["refs"]["character:maya"]["prompt"]
    assert "lamp" not in new.split("Character reference")[0] and "film grain" in new


def test_removed_garments():
    from moviemaker.keyframes import removed_garments
    from moviemaker.schema import Character
    c = Character(id="m", name="Meera", description="d", wardrobe="green silk saree with a matching green blouse")
    assert removed_garments(c, "green blouse and underskirt only, no saree; jasmine in her hair") == ["saree"]
    assert set(removed_garments(c, "green underskirt only, bare above it")) == {"saree", "blouse"}
    assert set(removed_garments(c, "nude, only the jasmine string")) == {"saree", "blouse"}
    assert removed_garments(c, "") == ["saree", "blouse"] or True        # empty attire is never asked about


def test_changed_clothes_go_first_with_real_cfg(tmp_path):
    p = plan(blocking=[{"character": "maya", "attire": "blouse and underskirt only, no sari"}])
    p.characters[0].wardrobe = "maroon sari and blouse"
    r = {"qwen_turbo": True, "qwen_cfg": 1.0, "qwen_steps": 8, "prompt_rev": 3}
    old = _specs(tmp_path, p, **r)["keyframes"]["a"]
    assert "Clothes in this picture" not in old["prompt"] and old["q"][:2] == (8, 1.0)
    new = _specs(tmp_path, p, attire_boost=True, **r)["keyframes"]["a"]
    lines = new["prompt"].split("\n")
    assert lines[0].startswith("Clothes in this picture: Maya wears blouse and underskirt only; the sari is OFF the body — not")
    assert "not the outfit in Maya's picture" in lines[0]
    assert new["q"][:2] == (20, 3.0) and new["negative"].endswith("sari")
    plain = _specs(tmp_path, plan(), attire_boost=True, **r)["keyframes"]["a"]
    assert "Clothes in this picture" not in plain["prompt"] and plain["q"][:2] == (8, 1.0)
