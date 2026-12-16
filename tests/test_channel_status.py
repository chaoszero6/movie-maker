import json

import pytest

from channel import settings, status
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    (d / "stories" / "man-kuthirai-mani" / "clips").mkdir(parents=True)
    (d / "stories" / "man-kuthirai-mani" / "clips" / "clip_001.mp4").write_bytes(b"x")
    (d / "stories" / "man-kuthirai-mani" / "movie.json").write_text(json.dumps({"clips": [{"duration_frames": 240}, {"duration_frames": 240}]}))
    day = d / "daily" / "2026-12-11"
    (day / "evening").mkdir(parents=True)
    (day / "slug").write_text("man-kuthirai-mani\n")
    (day / "started").write_text("x")
    (day / "status.log").write_text("2026-12-11 04:00:00 DAY START\n2026-12-11 08:00:00 listening check: 14 of 14 lines heard clearly\n2026-12-11 08:56:05 DAY DONE man-kuthirai-mani\n")
    (day / "evening" / "status.log").write_text("2026-12-11 19:30:00 START\n2026-12-11 19:36:51 FAILED: not posted: youtube pinterest\n")
    (d / "instagram").mkdir()
    (d / "instagram" / "posted.log").write_text("2026-12-11 19:35:25 man-kuthirai-mani https://www.instagram.com/reel/Dgz5oGEOVH7/ (full-quality upload)\n")
    (d / "youtube").mkdir()
    (d / "youtube" / "uploads_ok.txt").write_text("2026-12-07 other-film https://youtube.com/shorts/abc (public)\n")
    return d


def test_posted_links_come_from_the_three_logs(chan):
    assert status.posted() == {"man-kuthirai-mani": {"ig": "https://www.instagram.com/reel/Dgz5oGEOVH7/"}}


def test_a_failed_evening_and_a_done_morning(chan):
    d = status.day("2026-12-11")
    assert d["film"]["state"] == "done" and d["film"]["slug"] == "man-kuthirai-mani"
    assert d["evening"]["state"] == "failed" and "youtube pinterest" in d["evening"]["detail"]


def test_pending_and_paused_chips(chan, monkeypatch):
    (chan / "daily" / "2026-12-12").mkdir()
    assert status.day("2026-12-12")["evening"]["state"] == "pending"
    settings.save({"paused": {"evening": True}})
    assert status.day("2026-12-12")["evening"]["state"] == "paused"
    (chan / "daily" / "2026-12-12" / "evening").mkdir()
    (chan / "daily" / "2026-12-12" / "evening" / "status.log").write_text("2026-12-12 19:30:00 paused from the dashboard; skipped\n")
    assert status.day("2026-12-12")["evening"]["state"] == "skipped"


def test_story_rows_carry_progress_summary_and_links(chan):
    row = status.stories()[0]
    assert row["slug"] == "man-kuthirai-mani" and row["clips"] == 2 and row["clips_done"] == 1 and row["planned_s"] == 20
    assert row["listen"].startswith("14 of 14") and row["posted"]["ig"].endswith("Dgz5oGEOVH7/")


def test_tail_returns_only_new_bytes_and_rejects_bad_jobs(chan):
    t = status.tail("2026-12-11/evening", 0)
    assert "FAILED" in t["text"]
    t2 = status.tail("2026-12-11/evening", t["offset"])
    assert t2["text"] == "" and t2["offset"] == t["offset"]
    with pytest.raises(ValueError):
        status.tail("../../etc/passwd", 0)


def test_dry_runs_never_count_and_running_needs_the_started_marker(chan):
    day = chan / "daily" / "2026-12-12"
    day.mkdir()
    (day / "status.log").write_text("2026-12-12 02:30:39 (dry run) story source: queue\n2026-12-12 02:30:40 DAY DONE dry-run\n")
    assert status.day("2026-12-12")["film"]["state"] == "pending"
    (day / "started").write_text("x")
    (day / "status.log").write_text("2026-12-12 04:00:01 DAY START\n2026-12-12 04:00:02 story queue: taking 13-x\n")
    assert status.day("2026-12-12")["film"]["state"] == "running"
    (day / "evening").mkdir()
    (day / "evening" / "status.log").write_text("2026-12-12 19:30:00 paused from the dashboard; skipped\n")
    d = status.day("2026-12-12")["evening"]
    assert d["state"] == "skipped" and d["detail"].startswith("paused from the dashboard")
