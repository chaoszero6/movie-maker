"""Film length: set by the user (fixed, the old behaviour) or left to the writer (auto)."""
from moviemaker import config, planner


def test_fixed_is_the_old_text_and_the_default_for_old_projects():
    ctx = planner._ctx({"target_length_s": 30, "shot_length_s": 5, "max_shot_length_s": 10})
    assert ctx["length_rule"] == "Film length: about 30 seconds. Shots are usually 5 seconds and never longer than 10 seconds."
    assert "about 30 seconds" in ctx["story_size"]
    assert ctx["episode_length"] == "Episodes are about 30 seconds each."


def test_auto_lets_the_writer_decide():
    ctx = planner._ctx({"length_mode": "auto", "target_length_s": 30, "max_shot_length_s": 10})
    assert "whatever the story needs" in ctx["length_rule"] and "30" not in ctx["length_rule"]
    assert "up to 10 seconds" in ctx["length_rule"]
    assert "30" not in ctx["story_size"]
    capped = planner._ctx({"length_mode": "auto", "max_film_length_s": 45})
    assert "under 45 seconds" in capped["length_rule"] and "under 45 seconds" in capped["story_size"]


def test_new_projects_default_to_auto_and_prompts_fill():
    assert config.default_render()["length_mode"] == "auto"
    ctx = planner._ctx(config.default_render())
    for name in ("planner", "hint", "series"):
        text = planner._fill(config.prompt_text(name), task="t", guide="g", **ctx)
        assert "{{length_rule}}" not in text and "{{story_size}}" not in text and "{{episode_length}}" not in text
