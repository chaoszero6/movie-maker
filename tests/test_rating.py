from moviemaker import rating
from moviemaker.schema import Plan


def plan(ages, text="They fly a kite on the beach."):
    return Plan.model_validate({
        "title": "T", "logline": "l", "style": "s",
        "characters": [{"id": f"c{i}", "name": f"C{i}", "age": a, "description": "d"} for i, a in enumerate(ages)],
        "locations": [{"id": "beach", "name": "Beach", "description": "sand"}],
        "scenes": [{"id": "s1", "title": "x", "location_id": "beach", "summary": text, "shots": [
            {"id": "s1_01", "duration_s": 5, "characters": ["c0"], "keyframe_prompt": text, "video_prompt": text}]}]})


def test_kids_all_ages():
    assert rating.rate(plan([8, 35]), "")[0] == "all_ages"


def test_missing_age_all_ages():
    assert rating.rate(plan([None, 40]), "")[0] == "all_ages"


def test_adult_cast():
    assert rating.rate(plan([25, 31]), "")[0] == "adult"


def test_minor_word_in_story_makes_all_ages():
    assert rating.rate(plan([25, 31]), "Their little boy watches.")[0] == "all_ages"


def test_robin_breast_is_not_blocked():
    assert not rating.refusal(plan([7]), "A robin with a red breast sings to the girl.")


def test_minor_sexual_rates_adult_not_refused():
    assert not rating.refusal(plan([12], "the girl is naked"), "")
    assert rating.rate(plan([12], "the girl is naked"), "")[0] == "adult"


def test_lora_ratings():
    lib = rating.seed_library({})
    assert rating.lora_rating("some_style.safetensors", lib) == ("mature", False)
    assert rating.lora_rating("minimax/h3_nsfw_v1.safetensors", {"minimax/h3_nsfw_v1.safetensors":
                                                                 {"rating": "all_ages"}})[0] == "mature"
    lib["kids_cartoon.safetensors"] = {"rating": "all_ages"}
    g = {"1": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "kids_cartoon.safetensors"}},
         "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "some_style.safetensors"}}}
    probs = rating.check_graph_loras(g, "all_ages", lib)
    assert len(probs) == 1 and "some_style" in probs[0]
    assert not rating.check_graph_loras(g, "adult", lib)
