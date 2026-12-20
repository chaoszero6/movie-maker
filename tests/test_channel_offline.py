"""Offline operation (channel/offline.py): the local models answer every LLM role when there is no internet."""
import copy

import pytest

from channel import llm, offline, settings
from tests._chan import patch_paths


@pytest.fixture
def env(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.delenv("CHANNEL_OFFLINE", raising=False)
    monkeypatch.setattr(offline, "_cache", None)
    return monkeypatch


def _set_mode(monkeypatch, mode):
    s = copy.deepcopy(settings.DEFAULTS)
    s["offline"]["mode"] = mode
    monkeypatch.setattr(settings, "load", lambda: s)
    monkeypatch.setattr(settings, "get", lambda k, d=None: _dig(s, k, d))


def _dig(s, dotted, default):
    cur = s
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def test_defaults_auto_and_shared(env):
    assert settings.DEFAULTS["offline"]["mode"] == "auto"
    assert "offline" in settings.SHARED          # other channels inherit it until they save their own


def test_mode_on_and_off_ignore_the_network(env, monkeypatch):
    _set_mode(monkeypatch, "on")
    assert offline.active() is True
    _set_mode(monkeypatch, "off")
    assert offline.active() is False


def test_auto_follows_the_internet(env, monkeypatch):
    _set_mode(monkeypatch, "auto")
    monkeypatch.setattr(offline, "internet_up", lambda timeout=8: False)
    assert offline.active() is True
    monkeypatch.setattr(offline, "_cache", None)
    monkeypatch.setattr(offline, "internet_up", lambda timeout=8: True)
    assert offline.active() is False


def test_gate_sets_the_answer_for_the_run(env, monkeypatch):
    _set_mode(monkeypatch, "auto")
    monkeypatch.setenv("CHANNEL_OFFLINE", "1")
    assert offline.active() is True
    monkeypatch.setenv("CHANNEL_OFFLINE", "0")
    assert offline.active() is False


def test_gate_modes(env, monkeypatch):
    monkeypatch.setattr(offline, "lan_up", lambda: True)
    monkeypatch.setattr(offline, "internet_up", lambda timeout=8: False)
    monkeypatch.setattr(offline.time, "sleep", lambda s: None)
    _set_mode(monkeypatch, "on")
    assert offline.gate(1, 0) == "offline"
    _set_mode(monkeypatch, "auto")
    assert offline.gate(2, 0) == "offline"           # no internet, LAN up: the film is made locally
    _set_mode(monkeypatch, "off")
    with pytest.raises(offline.NetworkDown):
        offline.gate(2, 0)
    monkeypatch.setattr(offline, "lan_up", lambda: False)
    _set_mode(monkeypatch, "auto")
    with pytest.raises(offline.NetworkDown):
        offline.gate(2, 0)                            # no LAN: the films cannot be copied, so no job


def test_offline_roles_use_the_local_model(env, monkeypatch):
    _set_mode(monkeypatch, "on")
    monkeypatch.setattr(llm, "role_cfg", lambda role: {"backend": "claude", "model": "claude-opus-5-5", "effort": "high"})
    assert llm.cfg_for("writer") == {"backend": "llm-manager", "model": "qwen4-ou-basalt-500k", "effort": "high"}
    assert llm.cfg_for("reviewer", images=["f.png"])["model"] == "lfm3-vl-q8_0"


def test_online_roles_are_unchanged(env, monkeypatch):
    _set_mode(monkeypatch, "off")
    cfg = {"backend": "claude", "model": "claude-opus-5-5", "effort": "high"}
    monkeypatch.setattr(llm, "role_cfg", lambda role: cfg)
    assert llm.cfg_for("writer") is cfg


def test_agent_calls_are_refused_offline(env, monkeypatch):
    _set_mode(monkeypatch, "on")
    monkeypatch.setattr(llm, "role_cfg", lambda role: {"backend": "claude", "model": "claude-opus-5-5", "effort": "high"})
    with pytest.raises(llm.NeedsJsonPath):
        llm.agent("writer", "p.md", ".", "out.jsonl")


def test_validate_offline_settings(env):
    s = copy.deepcopy(settings.DEFAULTS)
    s["offline"]["mode"] = "sometimes"
    s["offline"]["model"] = "bad model!"
    problems = settings.validate(s)
    assert any("offline.mode" in p for p in problems)
    assert any("offline.model" in p for p in problems)


def test_status_endpoint(env, monkeypatch):
    from fastapi.testclient import TestClient

    import server.app as appmod
    monkeypatch.setattr(offline, "internet_up", lambda timeout=8: False)
    monkeypatch.setattr(offline, "lan_up", lambda: True)
    r = TestClient(appmod.app).get("/api/channel/offline-status")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["internet"] is False and j["lan"] is True and j["mode"] == "auto"
    assert j["active_now"] is True and j["model"] == "qwen4-ou-basalt-500k"
