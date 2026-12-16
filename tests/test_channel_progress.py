from datetime import datetime

from channel import progress, status
from tests.test_channel_status import chan  # noqa: F401  (fixture)

# the 9 Dec evening log, after a retry on 12 Dec: an old failed run, then a new START
RETRY = """2026-12-09 19:32:57 today's film: stories/vidukathai-aamai
2026-12-09 19:35:30 extension not connected yet (try 2 of 6)
2026-12-09 21:00:00 FAILED: not posted: youtube pinterest
2026-12-12 07:07:16 START (boot 2026-12-11 13:26:13, HA boot: no)
2026-12-12 07:07:16 seo: Claude is checking the kit's SEO keywords
2026-12-12 07:08:44 seo: விடுகதை / tamil moral story (18 keywords)
2026-12-12 07:09:12 extension connected to the container's Chrome
2026-12-12 07:09:12 preflight: checking the accounts in the browser
2026-12-12 07:09:12 preflight: all accounts ready
2026-12-12 07:09:24 instagram: already posted https://www.instagram.com/reel/Dg/
2026-12-12 07:10:12 youtube: no link from the upload (x FAILED (file chooser did not open)); Claude is looking for the draft in Studio
2026-12-12 07:10:48 youtube: upload FAILED (x FAILED; the draft was not found in Studio either)
2026-12-12 07:11:19 heal youtube (attempt 1): HEAL retry
2026-12-12 07:15:34 youtube: uploaded sCi as Private; Claude is filling in the details
"""
NOW = datetime(2026, 12, 12, 7, 24, 0)


def steps(r):
    return {s["key"]: s["state"] for s in r["steps"]}


def test_a_retry_after_a_failure_is_running_and_shows_each_step():
    r = progress.parse(RETRY, "post", NOW)
    assert r["state"] == "running" and r["started"] == "2026-12-12 07:07:16"
    assert steps(r) == {"start": "done", "seo": "done", "browser": "done", "preflight": "done", "instagram": "done",
                        "youtube": "running", "pinterest": "pending", "finish": "pending"}
    assert "YouTube" in r["headline"] and "filling in" in r["headline"]
    assert r["last_update_s"] == 506 and "No new log line" in r["headline"]  # silent for > 5 min: said plainly, not an error


def test_finished_run_shows_result_and_closes_running_steps():
    r = progress.parse(RETRY + "2026-12-12 07:18:25 youtube: published https://youtube.com/shorts/sCi\n"
                       "2026-12-12 07:18:27 pinterest: Claude is creating the Pin\n"
                       "2026-12-12 07:21:40 pinterest: pinned https://in.pinterest.com/pin/1/\n"
                       "2026-12-12 07:21:40 DONE vidukathai-aamai: instagram x, youtube y, pinterest z\n", "post", NOW)
    assert r["state"] == "done" and all(s["state"] == "done" for s in r["steps"])
    assert r["headline"].startswith("Finished")


def test_failed_run_marks_the_rest_skipped():
    r = progress.parse("2026-12-12 19:30:00 START (boot x)\n2026-12-12 19:31:00 extension connected to the container's Chrome\n"
                       "2026-12-12 19:40:00 instagram: FAILED (see evening/ig.log)\n2026-12-12 19:41:00 FAILED: not posted: instagram\n", "post", NOW)
    assert r["state"] == "failed" and steps(r)["instagram"] == "failed" and steps(r)["youtube"] == "skipped"


def test_between_steps_says_what_comes_next_and_dry_runs_are_ignored():
    r = progress.parse("2026-12-12 19:30:00 START\n2026-12-12 19:30:01 (dry run) would post\n2026-12-12 19:31:00 seo: already present\n", "post", datetime(2026, 12, 12, 19, 31, 30))
    assert r["headline"] == "SEO keywords done. Next: Browser"


def test_film_log_and_render_progress(chan):
    day = chan / "daily" / "2026-12-11"
    (day / "status.log").write_text("2026-12-11 04:00:00 DAY START 2026-12-11 (boot x)\n2026-12-11 04:00:01 story queue: taking 13-man-kuthirai-mani (stories/man-kuthirai-mani, 10 s)\n"
                                   "2026-12-11 04:00:02 hook check: hook: first cut 1.00 s\n2026-12-11 04:00:03 rendering (2-pass, 1080x1920): progress in x\n")
    r = progress.live("2026-12-11", "film")
    assert r["state"] == "running" and r["slug"] == "man-kuthirai-mani"
    assert "clip 2 of 2" in r["headline"] and r["render"]["clips_done"] == 1


def test_state_of_a_retried_run_is_running_not_failed(chan):
    day = chan / "daily" / "2026-12-11" / "evening"
    (day / "started").write_text("x")
    (day / "status.log").write_text("2026-12-11 19:30:00 START\n2026-12-11 19:36:51 FAILED: not posted: youtube\n2026-12-12 07:07:16 START (retry)\n")
    assert status.day("2026-12-11")["evening"]["state"] == "running"


def test_a_stopped_film_is_stopped_not_running_and_says_what_is_kept(chan):
    day = chan / "daily" / "2026-12-11"
    (day / "status.log").write_text("2026-12-11 04:00:00 DAY START 2026-12-11 (boot x)\n2026-12-11 04:00:03 rendering (2-pass, 1080x1920): progress in x\n")
    assert status.day("2026-12-11")["film"]["state"] == "running"
    status.mark_stopped("2026-12-11", "film")
    assert status.day("2026-12-11")["film"]["state"] == "stopped"
    r = progress.live("2026-12-11", "film")
    assert r["state"] == "stopped" and r["running"] is False and steps(r)["render"] == "skipped" and "running" not in steps(r).values()
    assert r["headline"].startswith("Stopped") and "1 of 2 clips" in r["headline"]
    with open(day / "status.log", "a") as f:                     # run again after the stop
        f.write("2099-12-11 09:00:00 DAY START 2026-12-11 (boot x)\n")
    assert status.day("2026-12-11")["film"]["state"] == "running" and progress.live("2026-12-11", "film")["state"] == "running"


def test_a_stopped_post_and_a_finished_run_stops_counting(chan):
    (chan / "daily" / "2026-12-11" / "evening" / "started").write_text("x")
    log = chan / "daily" / "2026-12-11" / "evening" / "status.log"
    log.write_text("2026-12-11 19:30:00 START\n2026-12-11 19:31:00 instagram: posting the Reel\n2026-12-11 19:33:00 STOPPED: from the dashboard\n")
    assert status.day("2026-12-11")["evening"]["state"] == "stopped"
    r = progress.parse(log.read_text(), "post", NOW)
    assert r["state"] == "stopped" and r["elapsed_s"] == 180 and steps(r)["instagram"] == "skipped"
