import json
import os
import stat

import pytest

from channel import settings
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    return patch_paths(monkeypatch, tmp_path / "data")


def test_defaults_reproduce_the_old_constants(chan):
    s = settings.load()
    assert (s["schedule"]["film_time"], s["schedule"]["evening_time"], s["schedule"]["noon_time"]) == ("04:00", "19:30", "12:35")
    assert [s["schedule"]["films_per_day"][d] for d in settings.DAYS] == [1, 1, 1, 1, 1, 2, 2]
    assert settings.validate(s) == []


def test_save_merges_and_keeps_a_backup(chan):
    settings.save({"schedule": {"evening_time": "20:00"}})
    s = settings.load()
    assert s["schedule"]["evening_time"] == "20:00" and s["schedule"]["film_time"] == "04:00"
    settings.save({"paused": {"film": True}})
    assert settings.get("paused.film") is True and settings.get("schedule.evening_time") == "20:00"
    assert list(chan.glob("settings.json.bak-*"))


def test_validation_lists_every_problem_and_saves_nothing(chan):
    with pytest.raises(ValueError) as e:
        settings.save({"schedule": {"film_time": "4am"}, "llm": {"writer": {"backend": "openai"}}})
    assert "film_time" in str(e.value) and "cloud endpoint" in str(e.value)
    assert not (chan / "settings.json").exists()
    with pytest.raises(ValueError):
        settings.save({"nonsense": 1})
    with pytest.raises(ValueError):
        settings.save({"llm": {"poster": {"backend": "openai", "endpoint": "x"}}, "llm_endpoints": {"x": {"base_url": "http://h/v1"}}})


def test_get_falls_back_when_the_file_is_broken(chan):
    (chan / "settings.json").write_text("{not json", encoding="utf-8")
    assert settings.get("schedule.evening_time") == "19:30"
    assert settings.get("no.such.key", "dflt") == "dflt"


def test_endpoints_are_replaced_as_a_whole(chan):
    settings.save({"llm_endpoints": {"a": {"base_url": "http://h/v1"}, "b": {"base_url": "http://i/v1"}}})
    settings.save({"llm_endpoints": {"a": {"base_url": "http://h/v1"}}})
    assert list(settings.load()["llm_endpoints"]) == ["a"]


def test_secrets_are_masked_and_mode_600(chan):
    settings.set_secret("ha_token", "TOPSECRET")
    assert settings.secret("ha_token") == "TOPSECRET"
    assert settings.secrets_masked() == {"ha_token": "set"}
    assert "TOPSECRET" not in json.dumps(settings.load())
    assert stat.S_IMODE(os.stat(chan / "secrets.json").st_mode) == 0o600
    settings.set_secret("ha_token", "")
    assert settings.secrets_masked() == {}
    with pytest.raises(ValueError):
        settings.set_secret("bad name!", "x")
