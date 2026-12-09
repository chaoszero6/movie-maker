"""'Must include': the list reaches the story and plan steps, and the bible is checked for every item."""
from moviemaker import agent, config, planner
from moviemaker.llm import Client
from moviemaker.planner import BibleOut, clean_required, required_block

ITEMS = ["a long slow kiss, about 10 s", "she sits astride him, facing him"]


def test_clean_and_block():
    assert clean_required(["  a  b ", "", "c"]) == ["a b", "c"]
    assert len(clean_required(["x"] * 50)) == 20
    t = required_block(ITEMS)
    assert "1. a long slow kiss, about 10 s" in t and "2. she sits astride him" in t and "in this order" in t
    assert required_block([]) == ""


def test_notes_for_the_llm_include_required():
    d = {"notes": "warm light", "must_include": ITEMS}
    n = agent.Runner._notes(d)
    assert n.startswith("warm light") and "REQUIRED" in n
    assert agent.Runner._notes({"notes": "x"}) == "x"


def bible(covers_per_scene):
    return {"title": "T", "logline": "", "style": "s", "characters": [],
            "locations": [{"id": "r", "name": "R", "description": "d"}],
            "scenes": [{"id": f"s{i}", "title": "t", "summary": "s", "location_id": "r", "target_seconds": 5,
                        "covers": c} for i, c in enumerate(covers_per_scene, 1)]}


def run_bible(covers, required, monkeypatch):
    seen = {}

    def fake_json(self, model, system, user, images=None, extra_check=None, on_wait=None):
        out = model.model_validate(bible(covers))
        seen["probs"] = extra_check(out)
        return out
    monkeypatch.setattr(Client, "json", fake_json)
    llm = Client({"provider": "openai", "base_url": "http://x/v1", "model": "m", "api_key": "k"}, "t")
    planner.write_bible(llm, "story", "", "notes", config.default_render(), lambda m: None, required=required)
    return seen["probs"]


def test_bible_must_cover_every_required_item(monkeypatch):
    probs = run_bible([[1]], ITEMS, monkeypatch)
    assert any("REQUIRED item 2" in p for p in probs) and not any("REQUIRED item 1" in p for p in probs)
    assert not [p for p in run_bible([[1], [2]], ITEMS, monkeypatch) if "REQUIRED" in p]
    assert not [p for p in run_bible([[]], [], monkeypatch) if "REQUIRED" in p]


def test_required_word_is_stripped_from_summaries(monkeypatch):
    import re
    assert re.sub(r"^\s*REQUIRED\s*[-—:]*\s*", "", "REQUIRED — the long kiss, its own scene") == "the long kiss, its own scene"
