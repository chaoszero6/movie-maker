import pytest

from channel import schedule, settings, timers
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    return patch_paths(monkeypatch, tmp_path / "data")


S = lambda **kw: {"pins": {}, "order": [], "hold": [], "engine": {}, **kw}
W = ["10-a", "11-b", "12-c", "13-d"]


def test_without_a_schedule_it_is_name_order():
    assert schedule.pick(W, "2026-12-14", 1, S()) == "10-a"


def test_pin_wins_for_its_day_and_slot_only():
    s = S(pins={"2026-12-14": {"1": "12-c"}})
    assert schedule.pick(W, "2026-12-14", 1, s) == "12-c"
    assert schedule.pick(W, "2026-12-14", 2, s) == "10-a"


def test_an_entry_pinned_to_a_later_date_is_not_taken_early():
    s = S(pins={"2026-12-20": {"1": "10-a"}})
    assert schedule.pick(W, "2026-12-14", 1, s) == "11-b"
    assert schedule.pick(W, "2026-12-20", 1, s) == "10-a"
    assert schedule.pick(W, "2026-12-21", 1, S(pins={"2026-12-20": {"1": "10-a"}})) == "10-a"   # a past pin that never ran is free again


def test_hold_and_order():
    assert schedule.pick(W, "2026-12-14", 1, S(hold=["10-a"])) == "11-b"
    assert schedule.pick(W, "2026-12-14", 1, S(order=["13-d", "12-c"])) == "13-d"
    assert schedule.pick([], "2026-12-14", 1, S()) is None


def test_predict_over_a_weekend_uses_two_films(chan):
    out = schedule.predict(W, days=3, start="2026-12-12", sched=S())          # Sat, Sun, Mon
    assert [len(d["slots"]) for d in out] == [2, 2, 1]
    assert [s["entry"] for d in out for s in d["slots"]] == ["10-a", "11-b", "12-c", "13-d", None]
    assert out[2]["slots"][0]["reason"]


def test_predict_flags_a_pin_that_is_not_waiting(chan):
    out = schedule.predict(W, days=1, start="2026-12-14", sched=S(pins={"2026-12-14": {"1": "99-gone"}}))
    assert out[0]["slots"][0]["entry"] is None and "not waiting" in out[0]["slots"][0]["reason"]


def test_edits_round_trip_and_a_pin_moves(chan):
    schedule.set_pin("2026-12-19", 1, "10-a")
    schedule.set_pin("2026-12-20", 2, "10-a")                                   # pinning again moves it
    assert schedule.load()["pins"] == {"2026-12-20": {"2": "10-a"}}
    schedule.set_pin("2026-12-20", 2, None)
    assert schedule.load()["pins"] == {}
    schedule.set_hold("11-b", True); schedule.set_order(["12-c", "12-c", "10-a"]); schedule.set_engine("10-a", "moviemaker")
    d = schedule.load()
    assert d["hold"] == ["11-b"] and d["order"] == ["12-c", "10-a"] and d["engine"] == {"10-a": "moviemaker"}
    with pytest.raises(ValueError):
        schedule.set_pin("2026-12-19", 3, "x")
    with pytest.raises(ValueError):
        schedule.set_pin("not-a-date", 1, "x")


def test_timers_default_to_the_live_units_and_follow_settings(chan):
    t = timers.render()
    assert "OnCalendar=*-*-* 04:00:00" in t["hahakids-daily-film.timer"]
    assert "OnCalendar=Sat,Sun *-*-* 12:35:00" in t["hahakids-noon-post.timer"]
    assert timers.window("evening") == {"time": "19:30", "run_from": "00:00", "run_until": "20:30", "boot_from": "19:15", "boot_to": "19:35"}
    assert timers.window("film")["boot_to"] == "04:30" and timers.window("noon")["boot_from"] == "12:10"
    settings.save({"schedule": {"evening_time": "20:15", "films_per_day": {"fri": 2, "sat": 1}}})
    t = timers.render()
    assert "OnCalendar=*-*-* 20:15:00" in t["hahakids-evening-post.timer"]
    assert "Fri,Sun" in t["hahakids-noon-post.timer"]
    assert timers.window("evening")["boot_to"] == "20:20"
    assert timers.films_today("2026-12-11") == 2 and timers.films_today("2026-12-12") == 1


def test_no_two_film_days_means_a_timer_that_never_fires(chan):
    settings.save({"schedule": {"films_per_day": {"sat": 1, "sun": 1}}})
    assert "2099" in timers.render()["hahakids-noon-post.timer"]


def test_repost_units(chan):
    u = timers.repost_units("2026-12-11", "evening", "2026-12-12 21:00")
    svc, tim = u["hahakids-repost-2026-12-11-evening.service"], u["hahakids-repost-2026-12-11-evening.timer"]
    for need in ("POST_SLOT=evening", "REPOST_DAY=2026-12-11", "FORCE_RUN=1", "REPOST_AT=2026-12-12T21:00", "post_evening.sh"):
        assert need in svc
    assert "OnCalendar=2026-12-12 21:00:00" in tim and "Persistent=false" in tim
    with pytest.raises(ValueError):
        timers.repost_units("2026-12-11", "morning", "2026-12-12 21:00")
    with pytest.raises(ValueError):
        timers.schedule_repost("2026-12-11", "evening", "2020-01-01 10:00")
