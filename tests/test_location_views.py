"""A place's second picture, from the opposite side (render.location_views 2), for reverse shots."""
from moviemaker import agent, config, series as SR
from moviemaker.schema import Plan


def plan(reverse=False):
    shot = {"id": "a", "duration_s": 4, "characters": ["maya"], "keyframe_prompt": "Maya at the counter.",
            "video_prompt": "She waits.", "reverse_view": reverse}
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "d"}],
        "locations": [{"id": "shop", "name": "the tea shop", "description": "a narrow tea shop"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "shop", "shots": [shot]}]})


def _specs(tmp_path, p, refs=None, **render):
    s = config.load()
    r = config.default_render() | {"keyframe_mode": "shot", "clip_mode": "auto"} | render
    d = {"models": s["models"], "refs": refs or {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
         "rating": "adult", "render": r}
    return agent.specs(d, p, s, tmp_path)


def test_second_picture_and_reverse_shots(tmp_path):
    sp = _specs(tmp_path, plan(), location_views=2)
    rev = sp["refs"]["location:shop~rev"]
    assert rev["from_ref"] == "location:shop" and rev["prompt"].startswith("<qma> back view")
    assert any("qma" in l["name"] for l in rev["models"]["loras"])
    assert list(sp["refs"]).index("location:shop~rev") == list(sp["refs"]).index("location:shop") + 1
    assert ("location:shop", "the tea shop") in sp["keyframes"]["a"]["refs"]
    sp2 = _specs(tmp_path, plan(reverse=True), location_views=2)
    assert ("location:shop~rev", "the tea shop, seen from the other side") in sp2["keyframes"]["a"]["refs"]
    assert "the tea shop, seen from the other side" in sp2["keyframes"]["a"]["prompt"]
    # one picture per place: no second picture, and a reverse shot falls back to the first
    sp1 = _specs(tmp_path, plan(reverse=True), location_views=1)
    assert "location:shop~rev" not in sp1["refs"]
    assert ("location:shop", "the tea shop") in sp1["keyframes"]["a"]["refs"]
    old = config.default_render() | {"keyframe_mode": "shot"}
    old.pop("location_views")
    s = config.load()
    d = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
         "rating": "adult", "render": old}
    assert "location:shop~rev" not in agent.specs(d, plan(), s, tmp_path)["refs"]


def test_second_picture_follows_the_first(tmp_path):
    a = _specs(tmp_path, plan(), location_views=2)["refs"]
    (tmp_path / "refs").mkdir()
    (tmp_path / "refs" / "shop.png").write_bytes(b"made")
    made = {"location:shop": {"file": "refs/shop.png", "sig": a["location:shop"]["sig"], "hard": "", "pinned": False}}
    b = _specs(tmp_path, plan(), made, location_views=2)["refs"]
    assert b["location:shop"]["current"] and b["location:shop~rev"]["sig"] == a["location:shop~rev"]["sig"]
    (tmp_path / "refs" / "mine.png").write_bytes(b"uploaded")
    up = {"location:shop": {"file": "refs/mine.png", "sig": "user:mine.png", "hard": a["location:shop"]["hard"],
                            "user": True, "pinned": True}}
    c = _specs(tmp_path, plan(), up, location_views=2)["refs"]
    assert c["location:shop~rev"]["sig"] != a["location:shop~rev"]["sig"]          # a new first picture: redo it


def test_series_shares_the_second_picture():
    p = plan()
    assert "location:shop~rev" in SR._keys(p)


def test_planner_is_told_about_reverse_shots():
    from moviemaker import planner
    assert "reverse_view" in planner._ctx({"location_views": 2})["reverse"]
    assert planner._ctx({})["reverse"] == ""
