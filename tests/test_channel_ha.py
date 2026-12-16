import datetime as dt

import pytest

from channel import ha, settings
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    calls = []
    monkeypatch.setattr(ha, "_call", lambda m, p, b=None: calls.append((m, p, b)) or {"message": "API running."})
    return calls


def test_off_by_default(chan):
    assert ha.sync()["skipped"] and ha.oneoff(dt.datetime(2026, 12, 12, 21, 0))["skipped"] and chan == []


def test_sync_sets_every_job_time_minus_the_lead(chan):
    settings.save({"ha": {"enabled": True}, "schedule": {"evening_time": "19:30", "ha_lead_min": 5}})
    r = ha.sync()
    assert r["ok"] and r["sent"]["input_datetime.hahakids_evening_on"] == "19:25:00" and r["sent"]["input_datetime.hahakids_film_on"] == "03:55:00"
    assert chan[0] == ("POST", "/api/services/input_datetime/set_datetime", {"entity_id": "input_datetime.hahakids_film_on", "time": "03:55:00"})
    assert len(chan) == 3


def test_oneoff_and_test(chan):
    settings.save({"ha": {"enabled": True}})
    ha.oneoff(dt.datetime(2026, 12, 12, 21, 0))
    assert chan[-1][2] == {"entity_id": "input_datetime.hahakids_oneoff_on", "date": "2026-12-12", "time": "20:55:00"}
    assert ha.test()["ok"]


def test_missing_token_is_a_clear_error(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    with pytest.raises(ha.HAError):
        ha._call("GET", "/api/")
