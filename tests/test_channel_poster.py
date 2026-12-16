import os
import stat

import pytest

from channel import paths, poster, settings
from tests._chan import patch_paths


@pytest.fixture
def env(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    ws = tmp_path / "ws"; ws.mkdir()
    monkeypatch.setattr(paths, "WORKSPACE", ws)
    ov = tmp_path / "overlay.yml"; ov.write_text("x")
    monkeypatch.setattr(poster, "OVERLAY", ov)
    monkeypatch.setattr(poster, "_container_busy", lambda: False)
    fake = tmp_path / "fake_dsh.sh"
    # records its arguments and the key variable, then answers like a model would
    fake.write_text("#!/bin/sh\necho \"$@\" > %s/argv.txt\nenv | grep '^LLM_MANAGER_API_KEY=' > %s/env.txt\ncat > %s/stdin.txt\n"
                    "echo 'POSTER_TEST {\"signed_in\": true, \"channel\": \"Haha Kids Tamil\", \"title\": \"Studio\"}'\n" % (tmp_path, tmp_path, tmp_path))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(poster, "command", lambda profile, model="current", effort="medium", browser=True: [str(fake), "--profile", profile])
    return d, ws, tmp_path


def test_dsh_run_writes_the_report_and_passes_the_key_only_in_the_environment(env):
    d, ws, tmp = env
    settings.set_secret("dsh_api_key", "SECRETKEY42")
    (ws / "t1.md").write_text("Do the thing.")
    assert poster.run("t1", 30) == 0
    out = (ws / "t1.out").read_text()
    assert "POSTER_TEST" in out and "SECRETKEY42" not in out
    assert (tmp / "env.txt").read_text().strip() == "LLM_MANAGER_API_KEY=SECRETKEY42"
    assert "SECRETKEY42" not in (tmp / "argv.txt").read_text()
    sent = (tmp / "stdin.txt").read_text()
    assert "Never type, ask for or store a password" in sent and "Do the thing." in sent and "SECRETKEY42" not in sent
    assert "SECRETKEY42" not in (ws / "t1.dsh.md").read_text()


def test_dsh_run_without_a_key_leaves_the_variable_alone(env):
    d, ws, tmp = env
    (ws / "t2.md").write_text("x")
    poster.run("t2", 30)
    assert (tmp / "env.txt").read_text().strip() == "" or "SECRETKEY" not in (tmp / "env.txt").read_text()


def test_poster_test_reports_the_channel(env):
    r = poster.test("dsh")
    assert r["ok"] and "Haha Kids Tamil" in r["detail"] and r["mode"] == "dsh"


def test_bad_task_names_and_settings_are_refused(env):
    with pytest.raises(ValueError):
        poster.run("../x", 5)
    settings.save({"llm": {"poster": {"backend": "dsh"}}})
    assert poster.backend() == "dsh"
    with pytest.raises(ValueError):
        settings.save({"llm": {"poster": {"backend": "openai"}}})
    with pytest.raises(ValueError):
        settings.save({"llm": {"reviewer": {"backend": "openai"}}})
    settings.save({"llm": {"reviewer": {"backend": "dsh"}}})        # the reviewer is an agent: Claude or dsh
    settings.save({"llm": {"reviewer": {"backend": "claude"}}})
    with pytest.raises(ValueError):
        settings.save({"llm": {"poster": {"dsh": {"key_env": "bad name; rm"}}}})


def test_overlay_points_dsh_at_the_llm_manager(env, monkeypatch):
    f = poster.model_overlay("current", "medium")
    t = f.read_text()
    assert "provider: llm-manager" in t and "model: current" in t and "reasoningEffort: high" in t   # medium is mapped to high
    monkeypatch.undo()                                       # the fixture's fake `command`; check the real one
    cmd = poster.command("headless", "qwen4-ou-basalt", "high")
    assert cmd[:3] == ["dsh", "--profile", "headless"] and cmd.count("--patch") == 2 and cmd[-1] == "-"
    with pytest.raises(ValueError):
        poster.model_overlay("bad model; x", "medium")


def test_container_paths_in_a_task_become_host_paths_for_dsh(env):
    d, ws, tmp = env
    (ws / "t3.md").write_text("Read /home/agent/workspace/ytmeta/a_title.txt and upload /home/agent/workspace/yt_dsh/a.mp4")
    poster.run("t3", 30)
    sent = (tmp / "stdin.txt").read_text()
    assert f"{ws}/ytmeta/a_title.txt" in sent and "/home/agent/workspace" not in sent
