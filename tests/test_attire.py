"""Per-shot attire: undressing is tracked shot by shot, and the prompts say what each person wears."""
from moviemaker import keyframes as kf
from moviemaker.render import video_cast_prompt
from moviemaker.schema import Plan


def plan(attire_a="", attire_b=""):
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "a", "name": "Meera", "age": 26, "description": "d",
                        "wardrobe": "maroon lehenga, rust dupatta, bangles."},
                       {"id": "b", "name": "Vikram", "age": 31, "description": "d", "wardrobe": "indigo sherwani"}],
        "locations": [{"id": "r", "name": "Room", "description": "d"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "r", "shots": [
            {"id": "s1_01", "duration_s": 4, "characters": ["a", "b"], "keyframe_prompt": "k", "video_prompt": "v",
             "blocking": [{"character": "a", "posture": "sitting", "attire": attire_a},
                          {"character": "b", "posture": "kneeling", "attire": attire_b}]}]}]})


def prompt(p, rev):
    sc = p.scenes[0]
    return kf.keyframe_prompt(p, sc, sc.shots[0], "k", "", rev)


def test_shot_attire_is_written_and_replaces_the_keep_outfit_rule():
    t = prompt(plan("blouse and underskirt only, dupatta gone"), 2)
    assert "Meera wears blouse and underskirt only, dupatta gone." in t
    assert "clothes are exactly as written for this shot" in t and "and outfit" not in t
    assert "Vikram wears" not in t                       # rev 2: no attire, no wardrobe line for him


def test_usual_wardrobe_from_rev_3_and_old_text_before():
    assert "Meera wears maroon lehenga, rust dupatta, bangles." in prompt(plan(), 3)
    assert "Vikram wears indigo sherwani." in prompt(plan(), 3)
    old = prompt(plan(), 2)
    assert "wears" not in old and "hair, body and outfit" in old          # rev 2 plans keep their old prompt exactly


def test_attire_wins_over_wardrobe_and_video_prompt_has_it():
    p = plan("nude", "unbuttoned sherwani, bare chest")
    t = prompt(p, 3)
    assert "Meera wears nude." in t and "Vikram wears unbuttoned sherwani, bare chest." in t
    v = video_cast_prompt(p, p.scenes[0].shots[0], 3)
    assert "Meera sitting, wearing nude" in v and "Vikram kneeling, wearing unbuttoned sherwani, bare chest" in v
    assert "wearing" not in video_cast_prompt(plan(), plan().scenes[0].shots[0], 2)


def test_attire_is_part_of_the_content_check():
    texts = dict(plan("nude").all_text())
    assert "nude" in texts["shot s1_01 blocking a"]


def test_clothes_change_without_an_action_is_warned():
    from moviemaker.schema import continuity_problems
    p = plan("lehenga and dupatta", "")
    sc = p.scenes[0]
    second = sc.shots[0].model_copy(deep=True)
    second.id = "s1_02"
    second.blocking[0].attire = "blouse only"
    sc.shots.append(second)
    assert any("clothes change" in w for w in continuity_problems(p))
    sc.shots[0].video_prompt = "He draws the dupatta off her shoulder and lets it fall."
    assert not any("clothes change" in w for w in continuity_problems(p))
