import pytest

from moviemaker import comfy, resources


def settings(disk=30, ram=8):
    return {"agent": {"min_free_disk_gb": disk, "min_free_ram_gb": ram}, "connections": {"comfy_dir": ""}}


def test_ok_when_limits_are_tiny():
    assert resources.problems(settings(0, 0)) == []
    resources.require(settings(0, 0))


def test_low_disk_pauses(monkeypatch):
    monkeypatch.setattr(resources, "disk_free", lambda p: 3.0)
    with pytest.raises(resources.ResourceLow, match="3.0 GB free"):
        resources.require(settings(30, 0))


def test_low_ram_pauses(monkeypatch):
    monkeypatch.setattr(resources, "ram", lambda: {"available": 2.0, "total": 64.0, "swap_used": 0})
    assert any("RAM" in p for p in resources.problems(settings(0, 8)))


def test_running_limits_are_halved(monkeypatch):
    monkeypatch.setattr(resources, "disk_free", lambda p: 20.0)
    assert resources.problems(settings(30, 0)) and not resources.problems(settings(30, 0), running=True)


def test_guard_interrupts_comfy_job(monkeypatch):
    c = comfy.Comfy("http://127.0.0.1:9")
    posted = []
    monkeypatch.setattr(c.http, "post", lambda url, **k: posted.append(url))
    c.guard = lambda: "only 1 GB free"
    with pytest.raises(resources.ResourceLow, match="keep the computer responsive"):
        c._check_guard("shot 3")
    assert posted == ["/interrupt"]


def test_snapshot_shape():
    s = resources.snapshot(settings(0, 0))
    assert s["disks"] and "available" in s["ram"] and s["low"] == []


def test_partial_profile_update_keeps_the_rest():
    from moviemaker import config
    cur = config.default_settings({"LLM_CLOUD_BASE_URL": "https://x/v1", "LLM_CLOUD_API_KEY": "k"})
    new = config.apply_update(cur, {"llm": {"profiles": {"local": {"model": "m-1m", "vision": True}}, "reviewer": "local"}})
    assert set(new["llm"]["profiles"]) == {"claude", "local", "cloud"}
    loc = new["llm"]["profiles"]["local"]
    assert loc["model"] == "m-1m" and loc["vision"] and loc["base_url"] and loc["provider"] == "openai"
    assert new["llm"]["profiles"]["cloud"]["api_key"] == "k" and new["llm"]["reviewer"] == "local"
    # the Settings page sends every profile: one it leaves out is deleted
    full = config.apply_update(cur, {"llm": {"profiles_complete": True, "profiles": {"local": {"model": "m"}}}})
    assert set(full["llm"]["profiles"]) == {"local"} and "profiles_complete" not in full["llm"]


def test_runner_errors_end_the_run_cleanly(tmp_path, monkeypatch):
    """A failing ComfyUI job or a low-resource stop must end the run with a status, never kill the worker."""
    from moviemaker import agent, config
    from moviemaker.comfy import ComfyError
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    for exc, status in ((ComfyError("boom"), "error"), (resources.ResourceLow("low disk"), "paused"),
                        (KeyError("bug"), "error")):
        r = agent.Runner(agent.Task(project=p.id), s, lambda *a: None)
        monkeypatch.setattr(r, "_run", lambda exc=exc: (_ for _ in ()).throw(exc))
        r.run()
        assert p.load()["state"]["status"] == status
