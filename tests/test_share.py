"""Share: a finished film goes on the public review page, and nothing else is reachable there (no ffmpeg here)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker import config, share  # noqa: E402
from moviemaker.project import Project  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(share, "_convert", lambda src, stem: {"kind": "film", "src": f"media/{stem}.mp4", "poster": f"media/{stem}.jpg"})
    from fastapi.testclient import TestClient
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    return TestClient(appmod.app)


def _film(c, pid, name="Film.mp4"):
    p = Project(pid)
    (p.dir / name).write_bytes(name.encode())
    p.save({**p.load(), "film": {"file": name}})


def test_film_is_public_until_taken_off(env):
    pid = env.post("/api/projects", json={"text": "A cat.", "title": "Cat", "start": False}).json()["id"]
    assert env.post(f"/api/projects/{pid}/share").status_code == 409          # no film yet
    _film(env, pid)
    r = env.post(f"/api/projects/{pid}/share").json()
    assert r["items"][0]["project"] == pid and r["items"][0]["file"] == "Film.mp4"
    env.post(f"/api/projects/{pid}/share")                                     # same film again: no new version
    assert share.items()[0]["v"] == 1
    _film(env, pid, "Film (2).mp4")
    r = env.post(f"/api/projects/{pid}/share").json()
    assert len(r["items"]) == 1 and r["items"][0]["v"] == 2
    env.delete(f"/api/share/{r['items'][0]['id']}")
    assert share.items() == [] and share.files() == set()


def test_public_site_serves_only_the_page_and_listed_files(env):
    from fastapi.testclient import TestClient
    from server.share_site import site
    pub = TestClient(site)
    root = share.folder()
    (root / "media").mkdir(parents=True)
    (root / "media/a-v1.mp4").write_bytes(b"0123456789")
    (root / "media/old.mp4").write_bytes(b"old")
    share._write("items.json", [{"id": "a", "src": "media/a-v1.mp4"}])
    share._write("state.json", {"a": {"file": "/root/x"}})
    assert "Shared for review" in pub.get("/").text and pub.get("/items.json").json()[0]["id"] == "a"
    r = pub.get("/media/a-v1.mp4", headers={"range": "bytes=2-4"})
    assert r.status_code == 206 and r.content == b"234"
    for bad in ("/media/old.mp4", "/state.json", "/page.json", "/media/..%2fstate.json", "/api/projects", "/api/settings", "/docs"):
        assert pub.get(bad).status_code == 404, bad
    assert env.put("/api/share", json={"url": "https://films.example/"}).json()["url"] == "https://films.example/"
    assert env.put("/api/share", json={"url": "javascript:1"}).status_code == 400
    assert pub.post("/items.json").status_code == 405
    assert env.get("/share/items.json").json()[0]["id"] == "a"                 # the same page inside the dashboard


def test_series_shares_the_chosen_finished_episodes(env):
    sid = env.post("/api/projects", json={"kind": "series", "text": "Cats.", "title": "Cats", "start": False}).json()["id"]
    from moviemaker.schema import SeriesBible
    Project(sid).write_bible(SeriesBible(title="Cats", logline="l", style="s", characters=[], locations=[]))
    ids = [env.post(f"/api/projects/{sid}/episodes", json={"text": f"story {n}", "title": f"Ep {n}", "start": False}).json()["id"]
           for n in (1, 2)]
    _film(env, ids[0]); _film(env, ids[1])
    r = env.post(f"/api/projects/{sid}/share", json={"episodes": [ids[1]]}).json()
    assert [(x["title"], x["group"]) for x in r["items"]] == [("2. Ep 2", "Cats")]
    assert len(env.post(f"/api/projects/{sid}/share").json()["items"]) == 2
