import datetime as dt

import pytest

from channel import ha, paths, power, registry, settings, timers
from tests._chan import patch_paths

OLD = """- id: tv_on
  alias: TV
  triggers: []
- id: pc_plug_on_now
  alias: PC plug - switch on now
- id: pc_plug_daily_on_1310
  alias: an old time
"""


@pytest.fixture
def chan(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "CHANNELS", tmp_path / "channels")
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    units = tmp_path / "units"
    units.mkdir()
    monkeypatch.setattr(timers, "WEBHOOK_DIR", hooks)
    monkeypatch.setattr(timers, "UNIT_DIR", units)
    doc = hooks / "doc.md"
    doc.write_text("POST http://ha:8123/api/webhook/pc_job_done_abc\n")
    monkeypatch.setattr(ha, "FILM_DOC", doc)
    remote = {"yaml": OLD, "cmds": []}

    def ssh(cfg, cmd, stdin=None):
        remote["cmds"].append(cmd)
        if stdin is not None:
            remote["yaml"] = stdin
        return remote["yaml"] if cmd.startswith("cat ") else ""

    monkeypatch.setattr(ha, "_ssh", ssh)
    return remote


def _channel(name, **s):
    cid = registry.create(name)["id"]
    with paths.use(registry.folder(cid)):
        settings.save(s)
    return cid


def test_off_by_default(chan):
    assert ha.sync()["skipped"] and chan["cmds"] == []


def test_only_the_current_schedules_are_kept_and_a_change_replaces_the_old_time(chan):
    settings.save({"ha": {"enabled": True}})
    cid = _channel("Mrs Girl", schedule={"post_days": list(timers.WD), "evening_time": "13:30"})
    r = ha.sync()
    y = chan["yaml"]
    assert r["changed"] and "13:25:00" in y and "1310" not in y and "tv_on" in y and "pc_plug_on_now" in y
    assert any("docker restart" in c for c in chan["cmds"])
    url = next(j["webhook"] for j in r["jobs"] if j["key"] == cid)
    with paths.use(registry.folder(cid)):
        settings.save({"schedule": {"evening_time": "12:30"}})
    r = ha.sync()
    assert "12:25:00" in chan["yaml"] and "13:25:00" not in chan["yaml"]
    assert next(j["webhook"] for j in r["jobs"] if j["key"] == cid) == url          # the job's URL stays
    chan["cmds"].clear()
    assert ha.sync()["changed"] is False and len(chan["cmds"]) == 1


def test_jobs_days_and_reposts(chan):
    (timers.UNIT_DIR / "hahakids-repost-2030-01-05-evening.timer").write_text("[Timer]\nOnCalendar=2030-01-05 21:00:00\n")
    rows = {(j["label"], j["on"], j["date"]) for j in ha.jobs(dt.datetime(2030, 1, 1))}
    assert ("hahakidstamil: film", "03:55", "") in rows and ("hahakidstamil: rescheduled post", "20:55", "2030-01-05") in rows
    second = next(j for j in ha.jobs() if j["label"].endswith("second post"))
    assert second["days"] == ["sat", "sun"]


def test_a_rejected_config_is_put_back(chan, monkeypatch):
    settings.save({"ha": {"enabled": True}})
    real = ha._ssh

    def ssh(cfg, cmd, stdin=None):
        if "check_config" in cmd:
            raise ha.HAError("bad")
        return real(cfg, cmd, stdin)

    monkeypatch.setattr(ha, "_ssh", ssh)
    assert "back in place" in ha.sync_quietly()["error"]
    assert chan["cmds"][-1].startswith("cp -p ") and "bak-sync" in chan["cmds"][-1]


def test_power_wait_ignores_jobs_that_are_waiting_too(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CHANNELS", tmp_path)
    units = "mmchan-a-post.service loaded activating\nhahakids-noon-post.service loaded activating\n"
    monkeypatch.setattr(power, "_run", lambda *c: units if "list-units" in c else "[]")
    assert power.busy("hahakids-noon-post") == ["mmchan-a-post"]
    power._marker("mmchan-a-post").parent.mkdir()
    power._marker("mmchan-a-post").touch()
    assert power.busy("hahakids-noon-post") == []
