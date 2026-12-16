"""character_sheet=face: a character's picture is a face close-up; the prompts say the body and the clothes."""
from moviemaker import agent, config, planner, reviewer, series as SR
from moviemaker.schema import Character, Plan

RED = "maroon silk sari with a gold border"


def plan(creature=False, blocking=None, **shot):
    a = {"id": "a", "duration_s": 4, "characters": ["maya", "ravi"], "keyframe_prompt": "Maya and Ravi stand.",
         "video_prompt": "They talk.", "blocking": blocking or [], **shot}
    return Plan.model_validate({"title": "T", "logline": "", "style": "film grain",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "long black hair", "height_cm": 160,
                        "body": "slim", "wardrobe": RED},
                       {"id": "ravi", "name": "Ravi", "age": 34, "description": "short beard", "creature": creature,
                        "wardrobe": "checked towel"}],
        "locations": [{"id": "yard", "name": "Yard", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "yard", "shots": [a]}]})


def specs(tmp_path, p, drop=(), **render):
    s = config.load()
    r = config.default_render() | {"keyframe_mode": "shot"} | render
    for k in drop:
        r.pop(k)
    return agent.specs({"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
                        "rating": "all_ages", "render": r}, p, s, tmp_path)


def test_new_films_use_face_sheets_and_the_channel_does_not():
    assert config.default_render()["character_sheet"] == "face"
    assert config.QUALITY_PRESETS["channel"]["character_sheet"] == "outfit"


def test_the_sheet_is_a_face_close_up(tmp_path):
    refs = specs(tmp_path, plan(creature=True))["refs"]
    maya = refs["character:maya"]["prompt"]
    assert "close-up portrait" in maya and "long black hair" in maya and "no shoulders, no body" in maya
    for word in ("sari", "160 cm", "slim", "full body", "Wearing", "head to feet"):
        assert word not in maya, word
    ravi = refs["character:ravi"]["prompt"]                     # an animal's body is its look
    assert "close-up" not in ravi and "checked towel" in ravi


def test_keyframe_prompt_says_everyones_body_and_clothes(tmp_path):
    k = specs(tmp_path, plan())["keyframes"]["a"]["prompt"]
    assert f"Maya wears {RED}." in k and "Ravi wears checked towel." in k
    assert "Maya (30-year-old, 160 cm, slim) is the person" in k
    assert "The pictures of Maya and Ravi show only the face" in k and "body and outfit" not in k and "'s picture." not in k
    p = plan(blocking=[{"character": "maya", "attire": "blue cotton sari, wet"}])
    k = specs(tmp_path, p)["keyframes"]["a"]["prompt"]
    assert "Maya wears blue cotton sari, wet." in k and RED not in k and "Ravi wears checked towel" in k
    assert f"Maya wears {RED}." in specs(tmp_path, plan(), prompt_rev=1)["keyframes"]["a"]["prompt"]


def test_clip_prompts_take_only_the_body_from_the_sheet(tmp_path):
    for extra in ({}, {"clip_mode": "ref2va"}, {"keyframe_mode": "scene", "chain_refs": "all", "clip_refs": "off"}):
        p = plan()
        second = p.scenes[0].shots[0].model_copy(update={"id": "b", "start": "continue"}, deep=True)
        p.scenes[0].shots.append(second)
        sp = specs(tmp_path, p, **extra)
        c = sp["clips"]["b"]
        assert c["refs"], extra
        for name in ("Maya", "Ravi"):
            assert f"is {name}'s face (take only the face, skin tone and hair" in c["prompt"], (extra, c["prompt"])
        assert c["prompt"].count("<Picture 1>") == 1
        assert f"Maya wearing {RED}" in c["prompt"] and "Ravi wearing checked towel" in c["prompt"]   # no blocking


def test_end_frame_says_the_end_clothes(tmp_path):
    p = plan(blocking=[{"character": "maya", "attire": RED}],
             blocking_end=[{"character": "maya", "attire": "maroon silk sari, grey shawl"}],
             video_prompt="Maya puts on a grey shawl.")
    k = specs(tmp_path, p)["keyframes"]["a~end"]["prompt"]
    assert "Maya wears maroon silk sari, grey shawl." in k and "only the face" in k


def test_without_the_key_nothing_changes(tmp_path):
    for p in (plan(), plan(blocking=[{"character": "maya", "attire": "blue sari"}])):
        for rev in (1, 2, 3):
            old = specs(tmp_path, p, drop=("character_sheet",), prompt_rev=rev)
            same = specs(tmp_path, p, character_sheet="outfit", prompt_rev=rev)
            for stage in ("refs", "keyframes", "clips"):
                assert {k: v["sig"] for k, v in old[stage].items()} == {k: v["sig"] for k, v in same[stage].items()}
            assert "close-up" not in old["refs"]["character:maya"]["prompt"] and RED in old["refs"]["character:maya"]["prompt"]
            assert "only the face" not in old["keyframes"]["a"]["prompt"]


def test_the_reviewer_is_told_about_face_sheets(tmp_path):
    from PIL import Image
    f = tmp_path / "k.png"
    Image.new("RGB", (8, 8)).save(f)
    seen = []

    class LLM:
        def json(self, model, system, user, **kw):
            seen.append(user)
            return reviewer.Review(score=8, passed=True)
    for names in (["Maya"], []):
        reviewer.review_keyframe(LLM(), image=f, refs=[("Maya", f)], prompt="p", style="", log=print, face_sheets=names)
    assert "reference pictures of Maya are face close-ups" in seen[0] and "close-ups" not in seen[1]


def test_planner_text_follows_the_setting():
    for mode, has in (("face", "name every garment"), ("outfit", "Never describe a character's clothing")):
        ctx = planner._ctx({"character_sheet": mode})
        texts = [planner._fill(config.prompt_text(n), task="", guide="", **ctx) for n in ("planner", "series", "shot_prompt_guide")]
        assert has in texts[0] and not any("{{" in t for t in texts), texts
        assert ("close-up of\nthe face" in texts[2]) == (mode == "face")
    assert planner._ctx({})["wardrobe_rule"] == planner.SHEET_TEXT["outfit"]["wardrobe_rule"]


def test_episodes_use_the_series_choice_and_old_casts_load():
    assert "character_sheet" in SR.LOCKED_RENDER
    assert Character(id="m", name="M", description="d").creature is False


def test_an_animal_is_never_called_a_person(tmp_path):
    p = plan(creature=True, characters=["ravi"], blocking=[{"character": "ravi", "place": "frame centre", "posture": "standing upright"}])
    for face in ("face", "outfit"):
        s = specs(tmp_path, p, character_sheet=face, prompt_rev=3)
        for text in (s["refs"]["character:ravi"]["prompt"], s["keyframes"]["a"]["prompt"], s["clips"]["a"]["prompt"]):
            for word in ("person", "people", "34-year-old", "arms at the sides", "skin tone", "two arms"):
                assert word not in text, (word, text)
    assert "Wearing only checked towel" in s["refs"]["character:ravi"]["prompt"] and "Ravi is the character in <image1>" in s["keyframes"]["a"]["prompt"]
    assert "It appears once." in s["keyframes"]["a"]["prompt"]
