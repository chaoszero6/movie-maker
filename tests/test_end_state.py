"""Each person's state at the start and the end of every shot (blocking / blocking_end)."""
from moviemaker import planner, rating
from moviemaker.render import video_cast_prompt
from moviemaker.schema import Plan, continuity_problems, end_blocking, plan_problems
from tests.test_continuity import plan


def _with_end(end_attire="sari, dupatta gone", vp="Maya draws the dupatta off and stands up."):
    p = plan()
    a, b = p.scenes[0].shots
    a.video_prompt = vp
    a.blocking[0].attire = "sari with dupatta"
    a.blocking_end = [a.blocking[0].model_copy(update={"posture": "standing", "attire": end_attire}),
                      a.blocking[1].model_copy()]
    b.blocking[0].posture, b.blocking[0].attire = "standing", end_attire
    b.blocking[0].holding_right = "steel cup"
    b.blocking[0].frame, b.blocking[1].frame = "left", "right"
    return p


def test_round_trip_and_end_blocking():
    p = _with_end()
    q = Plan.model_validate(p.model_dump(mode="json"))
    a = q.scenes[0].shots[0]
    assert a.blocking_end[0].posture == "standing" and end_blocking(a)[0].attire == "sari, dupatta gone"
    assert end_blocking(q.scenes[0].shots[1]) == q.scenes[0].shots[1].blocking     # no end: the start
    assert plan_problems(q, {"max_shot_length_s": 10}) == []


def test_video_prompt_gets_the_end_and_old_plans_do_not_change():
    old = video_cast_prompt(plan(), plan().scenes[0].shots[0], 3)
    assert "At the end" not in old
    p = _with_end()
    text = video_cast_prompt(p, p.scenes[0].shots[0], 3)
    assert "At the end: Maya" in text and "standing" in text.split("At the end")[1]
    assert "Arjun" not in text.split("At the end")[1]          # nothing changes for him: not repeated


def test_continuity_uses_the_end_state():
    p = _with_end()
    assert not [w for w in continuity_problems(p) if "Maya" in w], continuity_problems(p)
    p.scenes[0].shots[1].blocking[0].attire = "sari with dupatta"          # puts it back on with no action
    assert any("ended in" in w for w in continuity_problems(p))
    p = _with_end(vp="They talk.")                                          # clothes change with no action shown
    assert any("during the shot" in w for w in continuity_problems(p))


def test_content_check_reads_the_end_state():
    p = _with_end()
    p.scenes[0].shots[0].blocking_end[0].attire = "nude"
    texts = dict(p.all_text())
    assert "nude" in texts["shot a end state maya"]
    p.scenes[0].shots[0].blocking_end[0].attire = "nude, having sex"
    p.characters[0].age = 15
    assert not rating.refusal(p, "", "")         # a minor with sexual words only in the end state is not refused…
    assert rating.rate(p, "", "")[0] == "adult"  # …sexual content rates the film adult
    p.scenes[0].shots[0].end_keyframe_prompt = "a schoolgirl"
    assert "shot a end keyframe" in dict(p.all_text())


def test_missing_end_state_copies_the_start():
    p = plan()
    sh = p.scenes[0].shots[0]
    planner.fill_end_state(sh)
    assert [b.character for b in sh.blocking_end] == ["maya", "arjun"] and sh.blocking_end[0] == sh.blocking[0]


def test_guide_text_only_when_on():
    assert "blocking_end" in planner._ctx({"end_state": True})["end_state"]
    assert planner._ctx({})["end_state"] == ""


def test_two_wordings_of_one_state_are_the_same():
    from moviemaker.schema import _same
    assert _same("red blouse and underskirt only; the saree heaped at her feet",
                 "red blouse and plain underskirt only; the unwrapped silk saree lies pooled on the mat", True)
    assert not _same("red blouse undone and gaping at the back, underskirt", "red blouse and underskirt", True)
    assert not _same("sari with dupatta", "sari, dupatta gone", True)
    assert not _same("topless above the underskirt", "red blouse and underskirt", True)


def test_clothes_carry_over_a_scene_change():
    p = _with_end()
    from moviemaker.schema import Scene
    nxt = p.scenes[0].shots[1].model_copy(update={"id": "c", "blocking": [p.scenes[0].shots[1].blocking[0].model_copy(update={"attire": ""})]})
    p.scenes.append(Scene(id="s2", title="", summary="", location_id="room", shots=[nxt]))
    p.scenes[0].shots[1].blocking_end = [p.scenes[0].shots[1].blocking[0].model_copy(update={"attire": "topless, underskirt only"})]
    w = continuity_problems(p)
    assert any("c: Maya ended b in 'topless, underskirt only'" in x and "usual wardrobe" in x for x in w), w
    nxt.blocking[0].attire = "topless, underskirt only"
    assert not [x for x in continuity_problems(p) if x.startswith("c:")]
    nxt.blocking[0].attire = "red sari with blouse"
    assert any("starts the scene wearing" in x for x in continuity_problems(p))


def test_garment_on_the_floor_is_the_same_as_no_garment():
    from moviemaker.schema import _same
    assert _same("green blouse and underskirt only, no saree; jasmine in her hair",
                 "green blouse and underskirt only, saree pooled on the floor at her feet", True)


def test_clothes_change_locks_a_painted_last_frame(tmp_path):
    from moviemaker import agent, config
    p = _with_end()                       # shot a: sari with dupatta -> sari, dupatta gone
    p.scenes[0].shots[1].start = "cut"
    from moviemaker.schema import CameraAngle
    p.scenes[0].shots[1].camera = CameraAngle()
    b = p.scenes[0].shots[1]
    b.blocking_end = [b.blocking[0].model_copy(update={"attire": "blouse and underskirt only, no sari"})]
    b.video_prompt = "She unwraps the sari and lets it drop."
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {}, "rating": "adult"}
    r = config.default_render() | {"keyframe_mode": "scene", "prompt_rev": 3}
    old = dict(r)
    old.pop("lock_end_state")
    sp = agent.specs(base | {"render": old}, p, s, tmp_path)
    assert "a~end" not in sp["keyframes"] and sp["clips"]["a"]["mode"] == "i2va"
    sp = agent.specs(base | {"render": r}, p, s, tmp_path)
    assert {"a~end", "b~end"} <= set(sp["keyframes"])
    a, b = sp["clips"]["a"], sp["clips"]["b"]
    assert a["mode"] == "fl2va" and a["last"] == "a~end"
    assert b["mode"] == "fl2va" and b["first"] == "b" and b["last"] == "b~end"      # a cut shot too
    e = sp["keyframes"]["b~end"]
    assert "Clothes in this picture: Maya wears blouse and underskirt only; the sari is OFF the body" in e["prompt"]
    assert "but NOT its clothes" in e["prompt"]
    assert e["negative"].endswith("sari") or "sari" in e["negative"]


def test_worn_garments():
    from moviemaker.schema import worn_garments, _same
    assert worn_garments("sari, dupatta gone") == {"sari"}
    assert worn_garments("blouse and underskirt only, no sari") == {"blouse", "underskirt"}
    assert worn_garments("green blouse and underskirt only, saree pooled on the floor at her feet") == {"blouse", "underskirt"}
    assert worn_garments("nude, only the jasmine string") == set()
    assert worn_garments("saree worn with the pallu off the left shoulder") == {"saree"}
    assert not _same("sari, dupatta gone", "blouse and underskirt only, no sari", True)


def test_a_shot_can_refuse_the_painted_last_frame(tmp_path):
    from moviemaker import agent, config
    p = _with_end()
    b = p.scenes[0].shots[1]
    b.blocking_end = [b.blocking[0].model_copy(update={"attire": "blouse and underskirt only, no sari"})]
    s = config.load()
    base = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
            "rating": "adult", "render": config.default_render() | {"keyframe_mode": "scene", "prompt_rev": 3}}
    assert "b~end" in agent.specs(base, p, s, tmp_path)["keyframes"]
    b.overrides.end_frame = False
    sp = agent.specs(base, p, s, tmp_path)
    assert "b~end" not in sp["keyframes"] and sp["clips"]["b"].get("last") is None
