"""Project deletion: confirm by id, never while running, series with episodes, only under projects/."""
import pytest
from fastapi.testclient import TestClient

from moviemaker import config
from moviemaker.project import new_project


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    s = config.load()

    def make(**kw):
        return new_project(title=kw.pop("title", "T"), input_kind="story", text="x", notes="", run_mode="autonomous",
                           render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s, **kw)
    return TestClient(appmod.app), make, appmod


def test_needs_the_id(env):
    c, make, _ = env
    p = make()
    assert c.post(f"/api/projects/{p.id}/delete", json={}).status_code == 400
    assert c.post(f"/api/projects/{p.id}/delete", json={"confirm": "other"}).status_code == 400
    assert p.dir.is_dir()


def test_deletes_the_folder(env):
    c, make, _ = env
    p = make()
    (p.dir / "clips" / "a.mp4").write_bytes(b"x" * 2000)
    r = c.post(f"/api/projects/{p.id}/delete", json={"confirm": p.id}).json()
    assert r["deleted"] == [p.id] and not p.dir.exists()
    assert c.get(f"/api/projects/{p.id}").status_code == 404
    assert p.id in (config.DATA / "deleted_projects.jsonl").read_text()


def test_not_while_running(env, monkeypatch):
    c, make, appmod = env
    p = make()
    monkeypatch.setattr(appmod.worker, "queue_list", lambda: [p.id])
    assert c.post(f"/api/projects/{p.id}/delete", json={"confirm": p.id}).status_code == 409
    assert p.dir.is_dir()


def test_series_needs_with_episodes(env):
    c, make, _ = env
    s = make(kind="series", title="Show")
    e = make(title="Ep", series={"id": s.id, "number": 1}, pid=f"{s.id}-e01")
    assert c.post(f"/api/projects/{s.id}/delete", json={"confirm": s.id}).status_code == 409
    assert s.dir.is_dir() and e.dir.is_dir()
    r = c.post(f"/api/projects/{s.id}/delete", json={"confirm": s.id, "with_episodes": True}).json()
    assert set(r["deleted"]) == {s.id, e.id} and not s.dir.exists() and not e.dir.exists()


def test_an_episode_alone(env):
    c, make, _ = env
    s = make(kind="series", title="Show")
    e = make(title="Ep", series={"id": s.id, "number": 1}, pid=f"{s.id}-e01")
    assert c.post(f"/api/projects/{e.id}/delete", json={"confirm": e.id}).status_code == 200
    assert s.dir.is_dir() and not e.dir.exists()
