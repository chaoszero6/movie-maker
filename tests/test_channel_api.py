import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from channel import paths, settings, status
from channel import ha
from channel import timers
from server import channel_api
from tests._chan import patch_paths


@pytest.fixture
def env(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "HANDOFF", tmp_path / "HANDOFF.md")
    monkeypatch.setattr(channel_api, "RUN_UNIT_DIR", tmp_path / "run")
    import server.app as appmod
    for n in ("25-old", "26-new"):
        e = d / "queue" / n
        e.mkdir(parents=True)
        (e / "film.py").write_text("x"); (e / "ready").write_text("r")
        (d / "stories" / n.split("-", 1)[1]).mkdir(parents=True); (d / "stories" / n.split("-", 1)[1] / "movie.json").write_text("{}")
    return TestClient(appmod.app), d, monkeypatch


def test_settings_roundtrip_masks_secrets_and_rejects_bad_values(env):
    c, d, _ = env
    assert c.get("/api/channel/settings").json()["problems"] == []
    assert c.put("/api/channel/settings", json={"schedule": {"evening_time": "20:00"}}).json()["settings"]["schedule"]["evening_time"] == "20:00"
    r = c.put("/api/channel/settings", json={"schedule": {"evening_time": "8pm"}})
    assert r.status_code == 400 and "evening_time" in r.text
    assert c.put("/api/channel/secrets", json={"llm_key:cloud1": "SECRET"}).json() == {"llm_key:cloud1": "set"}
    assert "SECRET" not in c.get("/api/channel/settings").text
    assert c.put("/api/channel/secrets", json={"bad name": "x"}).status_code == 400


def test_pause_and_schedule_edits(env):
    c, d, _ = env
    assert c.post("/api/channel/pause", json={"job": "evening", "paused": True}).json()["paused"]["evening"] is True
    assert c.post("/api/channel/pause", json={"job": "nope", "paused": True}).status_code == 400
    assert c.put("/api/channel/schedule/pin", json={"date": "2026-12-19", "slot": 1, "entry": "26-new"}).json()["pins"] == {"2026-12-19": {"1": "26-new"}}
    assert c.put("/api/channel/schedule/pin", json={"date": "bad", "slot": 1, "entry": "26-new"}).status_code == 400
    assert c.post("/api/channel/schedule/hold", json={"entry": "25-old", "held": True}).json()["hold"] == ["25-old"]
    assert c.post("/api/channel/schedule/hold", json={"entry": "99-none", "held": True}).status_code == 404
    pred = c.get("/api/channel/schedule").json()
    assert pred["predict"] and any(e["state"] == "held" for e in pred["queue"])


def test_reject_needs_a_reason_and_approve_needs_passing_checks(env):
    c, d, mp = env
    assert c.post("/api/channel/queue/25-old/reject", json={"reason": " "}).status_code == 400
    mp.setattr(channel_api.writer, "check_entry", lambda e: (False, "plan is 90 s"))
    r = c.post("/api/channel/queue/26-new/approve")
    assert r.status_code == 409 and "90 s" in r.text
    (d / "queue" / "26-new" / "ready").unlink()
    mp.setattr(channel_api.writer, "check_entry", lambda e: (True, "[ok]"))
    assert c.post("/api/channel/queue/26-new/approve").json()["ok"] and (d / "queue" / "26-new" / "ready").is_file()
    assert c.post("/api/channel/queue/25-old/reject", json={"reason": "weak idea"}).json()["ok"]
    assert "rejected" in (d / "queue" / "25-old" / "state").read_text()


def test_run_is_refused_when_busy_or_already_started_and_cleans_its_dropin(env, tmp_path):
    c, d, mp = env
    calls = []
    mp.setattr(channel_api.subprocess, "run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    mp.setattr(channel_api, "_unit_active", lambda u: bool(len([x for x in calls if "start" in x])))
    mp.setattr(channel_api, "_gpu_lock_held", lambda: False)
    mp.setattr(status, "running", lambda own=False: ["bash run_daily.sh"])
    assert c.post("/api/channel/run", json={"job": "film"}).status_code == 409
    mp.setattr(status, "running", lambda own=False: [])
    day = d / "daily" / time.strftime("%Y-%m-%d"); day.mkdir(parents=True); (day / "started").write_text("x")
    assert "already started" in c.post("/api/channel/run", json={"job": "film"}).text
    (day / "started").rename(day / "started.skipped")
    assert c.post("/api/channel/run", json={"job": "film"}).json() == {"started": "hahakids-daily-film", "day": time.strftime("%Y-%m-%d"), "slot": "film"}
    assert ["systemctl", "start", "--no-block", "hahakids-daily-film.service"] in calls
    assert not (tmp_path / "run" / "hahakids-daily-film.service.d" / "force.conf").exists()      # never left behind to force later runs


def test_cleanup_delete_confirms_first(env):
    c, d, _ = env
    assert c.post("/api/channel/cleanup/delete", json={"paths": [], "confirm": ""}).status_code == 400
    assert c.post("/api/channel/cleanup/delete", json={"paths": ["/x/a.mp4"], "confirm": "no"}).status_code == 400


def test_background_job_is_reported_and_not_duplicated(env):
    c, d, mp = env
    import threading
    gate = threading.Event()
    mp.setattr(channel_api.preflight, "check", lambda plats, force: (gate.wait(5), {"youtube": {"ok": True}})[1])
    a = c.post("/api/channel/preflight", json={"platforms": ["youtube"]}).json()
    b = c.post("/api/channel/preflight", json={}).json()
    assert a["id"] == b["id"] and a["state"] == "running"
    gate.set()
    for _ in range(50):
        j = c.get(f"/api/channel/jobs/{a['id']}").json()
        if j["state"] != "running":
            break
        time.sleep(0.05)
    assert j["state"] == "done" and j["result"]["youtube"]["ok"] is True
    assert c.get("/api/channel/jobs/none").status_code == 404


def test_timer_apply_updates_home_assistant_and_never_fails_on_it(env, monkeypatch):
    c = env[0]
    monkeypatch.setattr(timers, "apply", lambda: {"changed": ["x"]})
    monkeypatch.setattr(ha, "sync_quietly", lambda: {"ok": False, "error": "unreachable"})
    assert c.post("/api/channel/timers/apply", json={}).json() == {"timers": {"changed": ["x"]}, "ha": {"ok": False, "error": "unreachable"}}


def test_branding_preview_needs_a_rendered_film_and_serves_only_preview_files(env):
    c, d, mp = env
    from channel import branding
    with pytest.raises(ValueError):
        branding.preview("no-such-film", {})
    with pytest.raises(ValueError):
        branding.preview("../etc", {})
    assert c.get("/api/channel/preview/..%2F..%2Fsettings.json").status_code == 404
    (paths.PREVIEW).mkdir(parents=True); (paths.PREVIEW / "a.png").write_bytes(b"png")
    assert c.get("/api/channel/preview/a.png").content == b"png"
    assert c.get("/api/channel/heal-shot?path=settings.json").status_code == 404


def test_video_endpoint_serves_film_with_ranges_and_refuses_odd_names(env):
    c, d, _ = env
    clips = d / "stories" / "new" / "clips"
    clips.mkdir(parents=True)
    (clips / "film.mp4").write_bytes(b"0123456789" * 10)
    (clips / "clip_002.mp4").write_bytes(b"clip")
    r = c.get("/api/channel/video/new")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) == 100
    r = c.get("/api/channel/video/new", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.content == b"0123456789"
    assert c.get("/api/channel/video/new?clip=2").content == b"clip"
    assert c.get("/api/channel/video/nothing").status_code == 404
    assert c.get("/api/channel/video/..%2Fnew").status_code == 404
    assert c.get("/api/channel/video/.hidden").status_code == 404


def test_frame_endpoint_and_progress_fields(env):
    c, d, _ = env
    st = d / "stories" / "new"
    (st / "frames").mkdir(parents=True); (st / "clips").mkdir()
    (st / "frames" / "clip_002_last.png").write_bytes(b"png")
    (st / "clips" / "clip_001.mp4").write_bytes(b"a"); (st / "clips" / "clip_002.mp4").write_bytes(b"b")
    assert c.get("/api/channel/frame/new?n=2").content == b"png"  # not an image: falls back to the raw file
    assert c.get("/api/channel/frame/new?n=3").status_code == 404
    assert c.get("/api/channel/frame/..%2Fnew?n=1").status_code == 404
    info = status.film_info("new")
    assert info["latest_clip"] == 2 and info["latest_frame"] == 2 and info["clips_done"] == 2
    assert not next(e for e in status.queue() if e["slug"] == "new")["film"]
    (st / "clips" / "film.mp4").write_bytes(b"f")
    assert next(e for e in status.queue() if e["slug"] == "new")["film"]


def test_live_endpoints_follow_a_run_and_refuse_bad_names(env):
    c, d, _ = env
    day = d / "daily" / "2026-12-11" / "evening"
    day.mkdir(parents=True)
    (day / "started").write_text("x")
    (day / "status.log").write_text("2026-12-11 19:30:00 START (boot x)\n2026-12-11 19:31:00 extension connected to the container's Chrome\n")
    r = c.get("/api/channel/live/2026-12-11/evening").json()
    assert r["state"] == "running" and r["steps"][2]["state"] == "done" and "Next" in r["headline"] or "Account" in r["headline"]
    assert c.get("/api/channel/live/2026-12-11/other").status_code == 404
    assert c.get("/api/channel/live/not-a-date/evening").status_code == 404
    assert isinstance(c.get("/api/channel/live").json(), list)


def test_cleanup_delete_runs_as_a_background_job_and_reports_errors(env):
    c, d, mp = env
    import time as _t
    f = d / "x.mp4"; f.write_bytes(b"x")
    mp.setattr(channel_api.cleanup, "scan", lambda: {"films": [{"slug": "s", "eligible": True, "paths": [{"path": str(f), "bytes": 1}]}], "extras": []})
    j = c.post("/api/channel/cleanup/delete", json={"paths": [str(f)], "confirm": "DELETE 1 files"}).json()
    for _ in range(50):
        j = c.get(f"/api/channel/jobs/{j['id']}").json()
        if j["state"] != "running":
            break
        _t.sleep(0.1)
    assert j["state"] == "done" and j["result"]["deleted"] == 1 and not f.exists()
    other = d / "y.mp4"; other.write_bytes(b"y")
    j = c.post("/api/channel/cleanup/delete", json={"paths": [str(other)], "confirm": "DELETE 1 files"}).json()
    for _ in range(50):
        j = c.get(f"/api/channel/jobs/{j['id']}").json()
        if j["state"] != "running":
            break
        _t.sleep(0.1)
    assert j["state"] == "failed" and "no longer eligible" in j["error"] and other.exists()


def test_a_job_reports_its_steps_and_browser_phase(env):
    c, d, mp = env
    import threading
    import time as _t
    from channel import jobprog, paths as _p, screen
    ws = d.parent / "ws"; ws.mkdir(exist_ok=True)
    mp.setattr(_p, "WORKSPACE", ws)
    mp.setattr(screen, "_container_ps", lambda: "123 sh xcontrol_run.sh other_task 1800 claude-haiku-5-5\n")
    gate = threading.Event()

    def work():
        jobprog.step("plan", "Choose the posts", "done", "3 posts: 2 Instagram, 1 YouTube")
        (ws / "metrics_x.md").write_text("t")
        jobprog.task("metrics_x", "x")
        jobprog.step("browser", "Browser task", "running", "handed over")
        gate.wait(5)
        return {"ok": True, "rows": 3, "asked": 3}
    j = channel_api._bg("analytics", work)
    _t.sleep(0.3)
    v = c.get(f"/api/channel/jobs/{j['id']}").json()
    assert v["state"] == "running" and [s["key"] for s in v["steps"]] == ["plan", "browser"] and v["steps"][1]["state"] == "running"
    assert v["browser"]["phase"] == "queued" and "other_task" in v["browser"]["detail"]
    mp.setattr(screen, "_container_ps", lambda: "123 sh xcontrol_run.sh metrics_x 1800 claude-haiku-5-5\n")
    assert c.get(f"/api/channel/jobs/{j['id']}").json()["browser"]["phase"] == "running"
    gate.set()
    for _ in range(30):
        v = c.get(f"/api/channel/jobs/{j['id']}").json()
        if v["state"] != "running":
            break
        _t.sleep(0.1)
    assert v["state"] == "done" and "browser" not in v and v["elapsed_s"] >= 0


@pytest.mark.parametrize("unit_state,want", [("activating", "stopped"), ("inactive", "running")])
def test_stop_closes_the_run_only_when_its_unit_was_running(env, unit_state, want):
    c, d, mp = env
    day = d / "daily" / time.strftime("%Y-%m-%d")
    day.mkdir(parents=True)
    (day / "started").write_text("x")
    (day / "status.log").write_text(time.strftime("%F %T") + " DAY START\n")
    mp.setattr(channel_api.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 0, unit_state + "\n" if "show" in a else "", ""))
    assert c.post("/api/channel/stop", json={"job": "film"}).json()["stopped"] is True
    assert status.day(day.name)["film"]["state"] == want
