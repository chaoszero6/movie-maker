"""Guides: parsing, saving, adult gating, archive, and the dashboard endpoints."""
import io

import pytest

from moviemaker import config, rating
from moviemaker import guides as G


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    return G


STRONG = next(w for w in ("foreplay", "sex", "nude", "naked", "orgasm") if rating.sexual_terms(w))


def test_seeded_examples(lib):
    ids = {g["id"] for g in lib.list_all()}
    assert {"monsoon-atmosphere", "bedtime-story-pacing", "comedy-timing"} <= ids


def test_import_front_matter(lib):
    g = lib.import_text("slow-build.md", "---\ntitle: Slow build\ndescription: tense scenes\nstages: plan, shots\n"
                                         "tags: mood, tension\n---\n\n- hold every shot a beat longer\n")
    assert g["id"] == "slow-build" and g["stages"] == ["plan", "shots"] and g["tags"] == ["mood", "tension"]
    assert g["body"] == "- hold every shot a beat longer" and g["rating"] == "all_ages"


def test_import_without_front_matter_takes_heading(lib):
    g = lib.import_text("x_y.md", "# Night market\n\nlanterns everywhere")
    assert g["title"] == "Night market" and g["stages"] == G.DEFAULT_STAGES


def test_same_title_gets_new_id(lib):
    a = lib.save(None, {"title": "Rain"}, "a")
    b = lib.save(None, {"title": "Rain"}, "b")
    assert a["id"] == "rain" and b["id"] == "rain-2"


def test_sexual_words_lock_adult(lib):
    g = lib.save(None, {"title": "Intimacy", "rating": "all_ages"}, f"- {STRONG} is slow and tender")
    assert g["rating"] == "adult" and g["rating_locked"]


def test_block_and_catalogue_skip_adult_unless_allowed(lib):
    soft = lib.save(None, {"title": "Soft", "stages": ["shots"]}, "soft light")
    hot = lib.save(None, {"title": "Hot", "rating": "adult", "stages": ["shots"]}, "adult text")
    ids = [soft["id"], hot["id"]]
    assert "Soft" in lib.block(ids, "shots", False) and "Hot" not in lib.block(ids, "shots", False)
    assert "Hot" in lib.block(ids, "shots", True)
    assert lib.block(ids, "story", True) == ""          # neither is used while writing the story
    cat = lib.catalogue([lib.get(i) for i in ids], allow_adult=False)
    assert f"- {soft['id']}:" in cat and f"- {hot['id']}:" not in cat


def test_pool_and_any_adult(lib):
    hot = lib.save(None, {"title": "Hot", "rating": "adult"}, "x")
    d = {"guides": {"film": [], "pool": [hot["id"]], "pool_all": False}}
    assert [g["id"] for g in lib.pool(d)] == [hot["id"]]
    assert not lib.any_adult(d) and lib.any_adult(d, include_pool=True)
    d["guides"] = {"film": [], "pool": [], "pool_all": True}
    assert hot["id"] in {g["id"] for g in lib.pool(d)}


def test_archive_moves_not_deletes(lib):
    g = lib.save(None, {"title": "Old"}, "x")
    assert lib.archive(g["id"]) and lib.get(g["id"]) is None
    assert list((config.DATA / "guides" / "archive").glob("old-*.md"))
    assert lib.get("../etc/passwd") is None


def test_api(lib, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    c = TestClient(appmod.app)
    g = c.post("/api/guides", json={"title": "Close-ups", "stages": ["shots"], "body": "tight framing"}).json()
    assert c.get(f"/api/guides/{g['id']}").json()["body"] == "tight framing"
    assert c.put(f"/api/guides/{g['id']}", json={"title": "Close-ups", "body": "tighter"}).json()["body"] == "tighter"
    files = [("files", ("a.md", io.BytesIO(b"# A\n\none"), "text/markdown")),
             ("files", ("b.txt", io.BytesIO(b"# B\n\ntwo"), "text/plain"))]
    out = c.post("/api/guides/import", files=files).json()
    assert [x["title"] for x in out] == ["A", "B"]
    assert c.post("/api/guides/import", files=[("files", ("x.exe", io.BytesIO(b"x"), "application/x"))]).status_code == 400
    dup = c.post(f"/api/guides/{g['id']}/duplicate").json()
    assert dup["title"] == "Close-ups (copy)"
    assert c.post(f"/api/guides/{dup['id']}/archive").json() == {"ok": True}
    assert c.get(f"/api/guides/{dup['id']}").status_code == 404
    # a film keeps only guides that exist
    pid = c.post("/api/projects", json={"input_kind": "hint", "text": "a hint", "start": False,
                                        "guides": {"film": [g["id"], "nope"], "pool": [out[0]["id"]], "pool_all": False}}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["guides"] == {"film": [g["id"]], "pool": [out[0]["id"]], "pool_all": False}
