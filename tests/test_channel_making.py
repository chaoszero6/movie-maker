"""Films made by a channel other than the main one: settings, units, the after-the-04:00-job start, clash notes and the job itself."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from channel import engines, films, making, paths, registry, schedule, settings, status, timers
from tests._chan import patch_paths

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    for n in ("WORKSPACE", "REPO"):
        (tmp_path / n).mkdir()
        monkeypatch.setattr(paths, n, tmp_path / n)
    return d


@pytest.fixture
def corp(chan):
    return registry.folder(registry.create("Mrs. Corporate Girl", "corp")["id"])


def test_making_settings_are_checked(corp):
    with paths.use(corp):
        assert settings.get("making.when") == "off"
        for bad in ({"when": "sometimes"}, {"time": "25:00"}, {"days": ["mon", "xyz"]}, {"min_s": 20, "length_s": 15}, {"single_shot": "yes"}):
            with pytest.raises(ValueError):
                settings.save({"making": bad})
        settings.save({"making": {"when": "after_main", "min_s": 8, "length_s": 15, "single_shot": True}})
        assert settings.get("making.length_s") == 15


def test_units_follow_the_making_mode(corp):
    with paths.use(corp):
        assert timers.render() == {}
        settings.save({"making": {"when": "after_main"}})
        u = timers.render()
        assert set(u) == {"mmchan-corp-film.service"}                  # no timer: run_daily.sh starts it
        assert "ExecStart=/usr/bin/python3 -m channel make-film" in u["mmchan-corp-film.service"] and f"CHANNEL_DATA={corp}" in u["mmchan-corp-film.service"]
        settings.save({"making": {"when": "time", "time": "02:30", "days": ["sat", "sun"]}, "schedule": {"post_days": ["fri"]}})
        u = timers.render()
        assert set(u) == {"mmchan-corp-film.service", "mmchan-corp-film.timer", "mmchan-corp-post.service", "mmchan-corp-post.timer"}
        assert "OnCalendar=Sat,Sun *-*-* 02:30:00" in u["mmchan-corp-film.timer"]


def test_followers_and_clash_notes(chan, corp):
    pen = registry.folder(registry.create("Penguin", "pen")["id"])
    with paths.use(corp):
        settings.save({"making": {"when": "after_main", "days": ["mon"]}, "schedule": {"post_days": ["mon"], "evening_time": "19:30"}})
    with paths.use(pen):
        settings.save({"making": {"when": "after_main"}})
    assert making.followers("2026-12-14") == ["corp", "pen"]          # a Monday
    assert making.followers("2026-12-15") == ["pen"]
    rows = {r["id"]: r for r in making.overview_all()}
    assert any("19:30, the same time as hahakidstamil" in n for n in rows["corp"]["notes"])
    assert any("after Mrs. Corporate Girl" in n for n in rows["pen"]["notes"])


class FakeAPI:
    def __init__(self, final="done"):
        self.calls, self.final, self.polls = [], final, 0

    def __call__(self, method, path, body=None, timeout=60):
        self.calls.append((method, path, body))
        if path == "/api/defaults":
            return {"quality_presets": {"final": {"pass1_steps": 25}}}
        if method == "POST":
            return {"id": "corp-film"}
        self.polls += 1
        return {"state": {"status": self.final, "stage": "film"}, "title": "Drawbridge Jump", "film": {"file": "Film.mp4"}}


def _project(root: Path, pid: str):
    d = root / "projects" / pid
    d.mkdir(parents=True)
    (d / "Film.mp4").write_bytes(b"film")
    (d / "project.json").write_text(json.dumps({"title": "Drawbridge Jump", "state": {"status": "done"}, "film": {"file": "Film.mp4", "t": 1, "timeline": []}}))


def test_the_job_makes_a_film_and_puts_it_on_hold(corp, monkeypatch):
    fake = FakeAPI()
    monkeypatch.setattr(engines, "_api", fake)
    _project(paths.REPO, "corp-film")
    with paths.use(corp):
        settings.save({"making": {"when": "after_main", "ideas": ["A biker jumps the drawbridge", "Second idea"], "single_shot": True, "min_s": 8, "length_s": 15},
                       "moviemaker": {"poll_s": 0}})
        assert making.run() == 0
        post = next(b for m, p, b in fake.calls if m == "POST")
        assert post["text"] == "A biker jumps the drawbridge" and post["run_mode"] == "autonomous"
        assert post["render"]["max_shot_length_s"] == 15 and post["render"]["max_film_length_s"] == 15 and post["render"]["pass1_steps"] == 25
        assert "Exactly ONE continuous shot" in post["notes"] and "8-15 seconds" in post["notes"]
        day = time.strftime("%Y-%m-%d")
        log = (making.job_dir(day) / "status.log").read_text()
        assert "START" in log and "DONE drawbridge-jump" in log
        assert settings.get("making.ideas") == ["Second idea"]
        row = films.films()[0]
        assert row["state"] == "held" and row["title"] == "Drawbridge Jump"
        assert status.day(day)["make"]["state"] == "done"
        assert making.run() == 0 and log == (making.job_dir(day) / "status.log").read_text()      # once a day


def test_a_failed_project_is_reported_and_an_empty_list_can_skip(corp, monkeypatch):
    fake = FakeAPI(final="error")
    monkeypatch.setattr(engines, "_api", fake)
    with paths.use(corp):
        settings.save({"making": {"when": "time", "ideas": ["x"]}, "moviemaker": {"poll_s": 0}})
        assert making.run() == 1
        day = time.strftime("%Y-%m-%d")
        assert status.day(day)["make"]["state"] == "failed"
        assert making.run(force=True) == 1                  # a second run of the day resumes that project, no new one
        assert ("POST", "/api/projects/corp-film/resume", {}) in fake.calls
        assert sum(1 for m, p, b in fake.calls if m == "POST" and p == "/api/projects") == 1
        (making.job_dir(day) / "project_id").unlink()
        settings.save({"making": {"ideas": [], "when_empty": "skip"}})
        assert making.run(force=True) == 0
        assert status.day(day)["make"]["state"] == "skipped"


def test_the_job_waits_for_the_film_lock(corp, monkeypatch):
    import fcntl
    monkeypatch.setattr(making, "LOCK_WAIT_H", 0)
    paths.CHANNELS.mkdir(parents=True, exist_ok=True)
    with open(making.lock_file(), "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with paths.use(corp):
            settings.save({"making": {"when": "after_main", "ideas": ["x"]}})
            assert making.run() == 1
            log = (making.job_dir(time.strftime("%Y-%m-%d")) / "status.log").read_text()
            assert "waiting: another channel is making a film" in log and "kept the GPU" in log


def test_run_daily_starts_the_followers_in_a_dry_run(chan, corp):
    with paths.use(corp):
        settings.save({"making": {"when": "after_main"}})
    subprocess.run(["bash", str(REPO / "channel" / "jobs" / "daily" / "run_daily.sh")], timeout=120, capture_output=True,
                   env={**os.environ, "CHANNEL_DATA": str(chan), "CHANNELS_DIR": str(paths.CHANNELS), "DRY_RUN": "1", "FORCE_HA_BOOT": "0"})
    log = (chan / "daily" / "status.log").read_text()
    assert "other channels: corp:" in log or "other channels: (dry run) would start mmchan-corp-film.service" in log


def test_the_engine_finds_the_dashboard(chan, monkeypatch):
    (paths.REPO / "data").mkdir()
    (paths.REPO / "data" / "settings.json").write_text(json.dumps({"dashboard": {"host": "192.168.0.9", "port": 8700, "token": "t0k"}}))
    assert engines.target() == ("http://192.168.0.9:8700", "t0k")
    settings.save({"moviemaker": {"url": "http://other:9000"}})
    assert engines.target()[0] == "http://other:9000"


def test_the_kit_leads_with_the_teaser_then_the_channel_lines_and_hashtags(corp, monkeypatch):
    monkeypatch.setattr(making, "series_hashtags", lambda sid: ["#GTA6", "#ViceCity"])
    s = {"series": "x", "posting": {"yt_lines": "Subscribe for more.\nFan-made."}}
    k = making.kit_for(s, "Gator Heist", {"text": "A robber loses his bag to a gator.", "hook": "Never leave loot near a gator 🐊 What would you do?"})
    assert k["description"] == "Never leave loot near a gator 🐊 What would you do?\n\nSubscribe for more.\nFan-made.\n\n#GTA6 #ViceCity"
    assert making.kit_for({"series": "x"}, "T", {"text": "The idea."})["description"] == "The idea.\n\n#GTA6 #ViceCity"
    settings.save({"posting": {"yt_lines": "Subscribe."}})
    assert settings.load()["posting"]["yt_lines"] == "Subscribe."
    with pytest.raises(ValueError):
        settings.save({"posting": {"yt_lines": "x" * 1600}})
