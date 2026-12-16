import json
import time

import pytest

from channel import analytics, cleanup, llm, paths, preflight, settings
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "HANDOFF", tmp_path / "HANDOFF.md")
    monkeypatch.setattr(paths, "WORKSPACE", tmp_path / "ws"); (tmp_path / "ws").mkdir()
    return d


# ---- cleanup
def snapshot(files):
    return {"films": [{"slug": "film-a", "eligible": True, "files": len(files), "bytes": 3, "reason": "", "paths": [{"path": str(f), "bytes": 1} for f in files]}],
            "extras": [], "eligible_bytes": 3, "extra_bytes": 0, "free_gb": 1}


def test_delete_needs_the_typed_confirmation_and_only_scanned_paths(chan, tmp_path, monkeypatch):
    a, b, other = tmp_path / "a.mp4", tmp_path / "b.mp4", tmp_path / "keep.mp4"
    for f in (a, b, other):
        f.write_bytes(b"x")
    monkeypatch.setattr(cleanup, "scan", lambda: snapshot([a, b]))
    with pytest.raises(ValueError, match="DELETE 1 files"):
        cleanup.delete([str(a)], "yes")
    with pytest.raises(ValueError, match="no longer eligible"):
        cleanup.delete([str(other)], "DELETE 1 files")
    with pytest.raises(ValueError, match="globs"):
        cleanup.delete([str(tmp_path / "*.mp4")], "DELETE 1 files")
    assert a.exists() and other.exists()
    r = cleanup.delete([str(a), str(b)], "DELETE 2 files")
    assert r["deleted"] == 2 and not a.exists() and not b.exists() and other.exists()
    assert "dashboard cleanup" in paths.HANDOFF.read_text() and "film-a" in paths.HANDOFF.read_text()


def test_files_that_are_already_gone_are_skipped_not_an_error(chan, tmp_path, monkeypatch):
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    a.write_bytes(b"x")                                       # b was removed by someone else after the screen was drawn
    monkeypatch.setattr(cleanup, "scan", lambda: snapshot([a]))
    r = cleanup.delete([str(a), str(b)], "DELETE 2 files")
    assert r["deleted"] == 1 and r["already_gone"] == 1 and not a.exists()
    assert not any(x["path"] == str(a) for f in cleanup.last_scan()["films"] for x in f["paths"])   # the saved scan is kept in step


def test_ineligible_after_a_fresh_scan_is_refused(chan, tmp_path, monkeypatch):
    a = tmp_path / "a.mp4"; a.write_bytes(b"x")
    snap = snapshot([a]); snap["films"][0]["eligible"] = False
    monkeypatch.setattr(cleanup, "scan", lambda: snap)
    with pytest.raises(ValueError):
        cleanup.delete([str(a)], "DELETE 1 files")
    assert a.exists()


# ---- analytics
def test_metric_lines_are_parsed_from_a_messy_report(chan):
    rows = analytics.parse('Here:\n**METRIC** {"slug":"a","platform":"ig","views":2100,"saves":4}\n`METRIC {"slug":"a","platform":"yt","views":9}`\nMETRIC {broken')
    assert [(r["platform"], r["views"]) for r in rows] == [("ig", 2100), ("yt", 9)]


def test_sync_keeps_only_asked_for_posts(chan, monkeypatch):
    (paths.STORIES / "film-a").mkdir(parents=True)
    d = paths.DAILY / "2026-12-11"; d.mkdir(parents=True); (d / "slug").write_text("film-a"); (d / "status.log").write_text("2026-12-11 08:00:00 DAY DONE film-a\n")
    paths.INSTAGRAM.mkdir(parents=True); (paths.INSTAGRAM / "posted.log").write_text("2026-12-11 19:35:25 film-a https://www.instagram.com/reel/AAA/ (x)\n")
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: 'METRIC {"slug":"film-a","platform":"ig","views":5000,"saves":30}\nMETRIC {"slug":"nobody","platform":"ig","views":1}')
    r = analytics.sync()
    assert r["ok"] and r["rows"] == 1
    assert analytics.latest()["film-a"]["ig"]["views"] == 5000 and len(analytics.history("film-a")) == 1


def test_an_experiment_is_judged_only_when_due_and_the_verdict_is_logged(chan, monkeypatch):
    paths.INSTAGRAM.mkdir(parents=True)
    old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 4 * 86400))
    (paths.INSTAGRAM / "posted.log").write_text(f"{old} amma-inge-vaa https://www.instagram.com/reel/X/ (x)\n")
    assert analytics.due() == []                                           # no numbers yet
    paths.ANALYTICS.mkdir(parents=True); (paths.ANALYTICS / "latest.json").write_text(json.dumps({"amma-inge-vaa": {"ig": {"views": 9000, "saves": 40}}}))
    assert [e["id"] for e in analytics.due()] == ["amma-inge-vaa"]
    monkeypatch.setattr(llm, "ask", lambda *a, **k: {"verdict": "supports", "summary": "9000 views, 40 saves.", "recommendation": "Write more."})
    monkeypatch.setattr(analytics, "notify", lambda t: None)
    analytics.judge(analytics.due()[0])
    assert analytics.due() == [] and "supports" in paths.HANDOFF.read_text()


def test_ideas_are_saved_as_new_and_can_be_dismissed(chan, monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: [{"title": "T", "hint": "H", "why_from_data": "W", "is_experiment": True, "hypothesis": "X", "metric": "saves", "engine": "legacy"}])
    (paths.REPO / "docs" / "channel").mkdir(parents=True, exist_ok=True) if False else None
    monkeypatch.setattr(analytics.paths, "REPO", chan.parent / "repo")
    (chan.parent / "repo" / "docs" / "channel").mkdir(parents=True); (chan.parent / "repo" / "docs" / "channel" / "RULES.md").write_text("rules")
    out = analytics.propose(1)
    assert out[0]["status"] == "new" and out[0]["title"] == "T"
    assert analytics.set_idea(out[0]["id"], status="dismissed")["status"] == "dismissed"


# ---- preflight
def report(**kw):
    base = {"platform": "youtube", "signed_in": True, "account_seen": "Haha Kids Tamil", "matches": True, "can_post": True, "detail": ""}
    base.update(kw)
    return "PREFLIGHT " + json.dumps(base)


def test_one_failing_platform_is_skipped_and_the_others_go_ahead(chan, monkeypatch):
    out = report() + "\n" + report(platform="instagram", matches=False, detail="profile is @other") + "\n" + report(platform="pinterest")
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: out)
    ok, res = preflight.gate()
    assert ok == ["youtube", "pinterest"] and res["instagram"]["detail"] == "profile is @other"


def test_a_missing_or_garbled_report_counts_as_failed(chan, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: "PREFLIGHT {not json")
    ok, res = preflight.gate(("youtube",))
    assert ok == [] and not res["youtube"]["ok"]


def test_a_fresh_passing_result_is_reused_and_force_asks_again(chan, monkeypatch):
    calls = []
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: calls.append(1) or report())
    preflight.check(("youtube",)); preflight.check(("youtube",))
    assert len(calls) == 1
    preflight.check(("youtube",), force=True)
    assert len(calls) == 2


def test_disabled_platforms_are_not_checked_and_preflight_can_be_switched_off(chan, monkeypatch):
    settings.save({"platforms": {"pinterest": False}})
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report())
    assert list(preflight.check()) == ["instagram", "youtube"] or "pinterest" not in preflight.check(force=True)
    settings.save({"accounts": {"preflight": {"enabled": False}}})
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run")))
    assert preflight.gate(("youtube",))[0] == ["youtube"]
