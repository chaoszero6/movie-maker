"""Several channels sharing one browser: texts, account check and switching, the lock, the posting script, films and the API."""
import fcntl
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from channel import analytics, browser, films, ha, heal, making, paths, preflight, registry, review, settings, status, tasks, timers
from server import channel_api
from tests._chan import patch_paths

REPO = Path(__file__).resolve().parent.parent
GOLD = json.loads((REPO / "tests" / "fixtures" / "channel_golden.json").read_text(encoding="utf-8"))
UC = "UC" + "x" * 22
TAMIL = lambda s: any("஀" <= c <= "௿" for c in s)


@pytest.fixture
def chan(tmp_path, monkeypatch):
    d = patch_paths(monkeypatch, tmp_path / "data")
    for n in ("WORKSPACE", "REPO"):
        (tmp_path / n).mkdir()
        monkeypatch.setattr(paths, n, tmp_path / n)
    monkeypatch.setattr(paths, "HANDOFF", tmp_path / "HANDOFF.md")
    monkeypatch.delenv(browser.HELD, raising=False)
    return d


@pytest.fixture
def pen(chan):
    """A second channel with both links set."""
    f = registry.folder(registry.create("Small Penguin Problems", "small-penguin")["id"])
    with paths.use(f):
        settings.save({"accounts": {"instagram": {"link": "https://www.instagram.com/smallpenguin/"}, "youtube": {"link": "https://www.youtube.com/@smallpenguin"}},
                       "series": "small-penguin-series"})
    return f


def project(root: Path, pid: str, status_="done", series=None):
    d = root / "projects" / pid
    d.mkdir(parents=True)
    (d / "Film.mp4").write_bytes(b"film " + pid.encode())
    (d / "project.json").write_text(json.dumps({"title": pid.title(), "state": {"status": status_}, "series": {"id": series} if series else None,
                                                "film": {"file": "Film.mp4", "t": 1, "timeline": [{"duration": 40.0}]}}))


KIT = {"title": "We have all been betrayed by this tin", "description": "One tin. Three plans.", "tags": "animation, short film", "caption": "Midnight snack.\n\n#animation #shorts"}


# ---- the main channel's texts stay what they were ---------------------------------------------------------------------
def _without_account_part(t: str) -> str:
    """Everything after the paragraph about which account must be open (that part changed on purpose)."""
    for mark in ("One Short was just uploaded", "Open https://studio", "1. Open https://studio"):
        if mark in t:
            return t[t.index(mark):]
    raise AssertionError("no known body")


def test_main_channel_posting_texts_are_unchanged(chan):
    assert tasks.ig_caption(GOLD["kit"]) == GOLD["ig_caption"]
    assert _without_account_part(tasks.yt_find("my-film")) == _without_account_part(GOLD["yt_find"])
    assert _without_account_part(tasks.yt_details("my-film", "AbCdEfGhIjK")) == _without_account_part(GOLD["yt_details"])
    assert _without_account_part(tasks.dsh_upload("my-film")) == _without_account_part(GOLD["dsh_upload"])
    assert preflight._head() == GOLD["preflight_head"] and tasks.kit_path("a") == "/home/agent/stories/a/youtube.md"
    for backup, key in ((False, "ig_task"), (True, "ig_task_backup")):
        new = tasks.ig_task("my-film", "9.3", "48", "/home/agent/workspace/yt/my-film_thumb.jpg", "61", backup, GOLD["ig_caption"].split("\n")[0])
        gone = [ln for ln in GOLD[key].splitlines() if ln not in new.splitlines()]
        assert gone == ["   link / avatar menu). If not logged in, or logged in as another account, STOP and report.",
                        "5. Click Share. Wait until Instagram says the reel has been shared."]
        assert "{{" not in new
    assert "made for kids = Yes" in tasks.hand_note() and "Tamil Moral Stories for Kids" in tasks.hand_note()


def test_main_channel_units_are_unchanged(chan):
    assert timers.render() == GOLD["timers"]
    assert {k: v.replace(str(chan), "{DATA}") for k, v in timers.repost_units("2026-12-13", "evening", "2026-12-14 10:00").items()} == GOLD["repost"]


# ---- nothing of the kids' channel reaches another one ------------------------------------------------------------------
def test_the_new_channel_has_its_own_texts(chan, pen):
    with paths.use(pen):
        with pytest.raises(ValueError, match="channel id is not known"):
            tasks.yt_details("cookie-tin", "AbCdEfGhIjK")
        settings.save({"accounts": {"youtube": {"channel_id": UC, "channel_name": "Small Penguin Problems"}}})
        det = tasks.yt_details("cookie-tin", "AbCdEfGhIjK")
        cap = tasks.ig_caption(films.kit_text(films.clean_kit(KIT)))
        ig = tasks.ig_task("cookie-tin", "9", "40", "none", "50", False, cap.split("\n")[0])
        everything = "\n".join([det, cap, ig, tasks.yt_find("cookie-tin"), tasks.dsh_upload("cookie-tin"), preflight.task_text(("instagram", "youtube")), tasks.hand_note(),
                                timers.repost_units("2026-12-14", "evening", "2026-12-14 10:00")["mmchan-small-penguin-repost-2026-12-14-evening.service"]])
        low = everything.lower().replace("not made for kids", "").replace("to made for kids itself", "").replace("made for kids = no", "")
        assert "\"No, it's not made for kids\"" in det and "Video language English" in det and "AUDIENCE_OVERRIDDEN" in det
        for w in ("haha", "tamil", "baby", "yonivex", "ucn0njnn", "kids"):
            assert w not in low, w
        assert not TAMIL(everything) and UC in det and "@smallpenguin" in ig
        assert cap == "Midnight snack.\n\n#animation #shorts\n"
        assert tasks.kit_path("cookie-tin") == "/home/agent/workspace/kits/cookie-tin.md"


def test_healer_and_analyst_speak_about_the_right_channel(chan, pen, monkeypatch):
    seen = []
    monkeypatch.setattr(analytics.llm, "ask", lambda role, sys_, user, **k: seen.append(sys_ + user) or [])
    with paths.use(pen):
        settings.save({"about": {"channel": "a wordless 3D comedy channel for adults worldwide", "text": "A small penguin with everyday problems."}})
        analytics.propose(5)
        assert analytics.experiments() == []
    assert "wordless 3D comedy" in seen[0] and "everyday problems" in seen[0] and "kid" not in seen[0].lower() and not TAMIL(seen[0]) and "tamil" not in seen[0].lower()


# ---- the account check -------------------------------------------------------------------------------------------------
def report(**yt):
    ig = {"platform": "instagram", "signed_in": True, "account_seen": "smallpenguin", "handle": "@smallpenguin", "matches": True, "can_post": True}
    y = {"platform": "youtube", "signed_in": True, "account_seen": "Small Penguin Problems", "handle": "@smallpenguin", "channel_id": UC, "matches": True, "can_post": True, **yt}
    return f"PREFLIGHT {json.dumps(ig)}\nPREFLIGHT {json.dumps(y)}\n"


def test_a_good_check_passes_and_finds_the_channel_id(chan, pen, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(switched=True))
    with paths.use(pen):
        r = preflight.check()
        assert list(r) == ["instagram", "youtube"] and all(x["ok"] and not x["block"] for x in r.values()) and r["youtube"]["switched"]
        assert settings.get("accounts.youtube.channel_id") == UC
        assert preflight.lines(r)[1].startswith("OK youtube switched to")
    assert settings.get("accounts.youtube.channel_id") == "UCN0njnnMnQq1dzaCwpz2Axg"


@pytest.mark.parametrize("bad", [{"handle": "@HahaKidsEntertainmentTamil"}, {"matches": False}, {"signed_in": False}, {"handle": ""}])
def test_a_wrong_or_unproven_account_blocks(chan, pen, monkeypatch, bad):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(**bad))
    with paths.use(pen):
        r = preflight.check()
        assert r["instagram"]["ok"] and r["youtube"]["block"] and not r["youtube"]["ok"] and "BLOCK youtube" in preflight.lines(r)
        assert settings.get("accounts.youtube.channel_id") == ""


def test_a_wrong_channel_id_is_believed_over_the_word_matches(chan, pen, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(channel_id="UC" + "z" * 22))
    with paths.use(pen):
        settings.save({"accounts": {"youtube": {"channel_id": UC}}})
        assert preflight.check()["youtube"]["block"]


def test_a_name_the_page_shortened_still_counts(chan, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(handle="@HahaKidsEntertainmentTa…", channel_id=""))
    assert preflight.check(("youtube",), force=True)["youtube"]["matches"]
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(handle="@HahaKidsOther…", channel_id=""))
    assert not preflight.check(("youtube",), force=True)["youtube"]["matches"]


def test_no_report_and_missing_login_block(chan, pen, monkeypatch):
    with paths.use(pen):
        monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: "")
        assert all(r["block"] for r in preflight.check().values())
        monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(matches=False, needs_login=True, detail="not in the switcher"))
        r = preflight.check()["youtube"]
        assert r["needs_login"] and "log in once at http" in r["detail"]


def test_the_main_channel_blocks_only_while_the_browser_is_shared(chan, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: "")
    assert not any(r["block"] for r in preflight.check(force=True).values())          # one channel: a warning, as before
    registry.create("Penguin")
    assert all(r["block"] for r in preflight.check(force=True).values())


def test_a_saved_ok_is_dropped_after_another_channel_used_the_browser(chan, pen, monkeypatch):
    ran = []
    monkeypatch.setattr(preflight, "_run_task", lambda name, *a, **k: ran.append(registry.current()["id"]) or report())
    with paths.use(pen):
        preflight.check(); preflight.check()
        assert ran == ["small-penguin"]                       # the second one used the saved result
    preflight.check()
    with paths.use(pen):
        preflight.check()
    assert ran == ["small-penguin", "hahakidstamil", "small-penguin"]


def test_platforms_without_a_link_are_skipped(chan, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: pytest.fail("the browser was used"))
    with paths.use(registry.folder(registry.create("Empty")["id"])):
        assert preflight.check() == {}


def test_healer_gives_up_at_once_when_a_login_is_missing(chan, pen, monkeypatch):
    monkeypatch.setattr(preflight, "_run_task", lambda *a, **k: report(matches=False, needs_login=True))
    monkeypatch.setattr(heal.llm, "ask", lambda *a, **k: pytest.fail("the LLM was asked"))
    with paths.use(pen):
        preflight.check()
        r = heal.step("2026-12-14", "evening", "youtube", "cookie-tin", 1)
        assert r["directive"] == "give_up" and "not signed in" in r["why"]


# ---- one channel at a time in the browser -------------------------------------------------------------------------------
def test_a_second_user_of_the_browser_waits(chan, monkeypatch):
    order = []

    def second():
        with browser.hold(poll_s=0.02):
            order.append("second")
    with browser.hold():
        with browser.hold():                                  # our own nested use does not block itself
            t = threading.Thread(target=second); t.start(); time.sleep(0.15)
            order.append("first done")
    t.join(5)
    assert order == ["first done", "second"]
    with browser.hold():
        with pytest.raises(TimeoutError):
            threading_result = []
            def late():
                try:
                    with browser.hold(wait_s=0.05, poll_s=0.02):
                        pass
                except TimeoutError as e:
                    threading_result.append(e)
            t = threading.Thread(target=late); t.start(); t.join(5)
            raise threading_result[0]


def test_the_posting_script_uses_the_same_lock_file(chan):
    sh = (REPO / "channel" / "jobs" / "daily" / "post_evening.sh").read_text(encoding="utf-8")
    assert '"$CHROOT/browser-account.lock"' in sh and browser.lock_file().name == "browser-account.lock"
    assert sh.index("flock -n 8") < sh.index("channel preflight 2>>") and "flock -u 8" in sh[:sh.index("# 1. Today's film")]
    for w in ("UCN0njnn", "Haha Kids Tamil\"", "Moral Stories"):
        assert w not in sh


# ---- films ------------------------------------------------------------------------------------------------------------
def test_films_come_from_finished_projects(chan, pen):
    project(paths.REPO, "other-film"); project(paths.REPO, "small-penguin-series-e01", series="small-penguin-series"); project(paths.REPO, "unfinished", "running")
    with pytest.raises(ValueError):
        films.available()
    with paths.use(pen):
        av = films.available()
        assert [a["project"] for a in av] == ["small-penguin-series-e01", "other-film"] and av[0]["own_series"] and av[0]["seconds"] == 40
        with pytest.raises(ValueError):
            films.add("unfinished", KIT)
        with pytest.raises(ValueError):
            films.add("../../etc", KIT)
        with pytest.raises(ValueError, match="title"):
            films.add("other-film", {**KIT, "title": ""})
        a = films.add("small-penguin-series-e01", KIT)
        assert a["entry"] == "01-we-have-all-been-betrayed-by-this-tin" and (pen / "stories" / a["slug"] / "clips" / "film.mp4").read_bytes() == b"film small-penguin-series-e01"
        assert films.read_kit(a["slug"]) == {**KIT}
        with pytest.raises(ValueError, match="already"):
            films.add("small-penguin-series-e01", KIT)
        assert films.films()[0]["state"] == "waiting" and films.available()[0]["added"]
        films.save_kit(a["slug"], {**KIT, "title": "Betrayed by a tin"})
        assert films.read_kit(a["slug"])["title"] == "Betrayed by a tin"
        r = subprocess.run([sys.executable, str(REPO / "channel/jobs/youtube/kit_meta.py"), "x"], capture_output=True)      # unknown slug: an error, not another channel's kit
        assert r.returncode != 0
    assert not (chan / "queue").exists()


def test_film_names_are_unique_across_channels(chan, pen):
    project(paths.REPO, "a-film")
    (chan / "stories" / "cookie-tin").mkdir(parents=True)
    with paths.use(pen):
        assert films.add("a-film", {**KIT, "title": "Cookie Tin"})["slug"] == "cookie-tin-2"


def test_a_day_gets_one_film(chan, pen):
    project(paths.REPO, "a"); project(paths.REPO, "b")
    with paths.use(pen):
        e1, e2 = films.add("a", {**KIT, "title": "First one"}), films.add("b", {**KIT, "title": "Second one"})
        assert films.take_next("2026-12-14") == "first-one" == films.take_next("2026-12-14")
        with pytest.raises(ValueError, match="one post a day"):
            films.assign("2026-12-14", e2["entry"])
        assert status.day("2026-12-14")["film"]["state"] == "done" and status.day("2026-12-14")["evening"]["state"] == "pending"
        assert {f["slug"]: f["state"] for f in films.films()} == {"first-one": "done", "second-one": "waiting"}
        assert films.take_next("2026-12-15") == "second-one" and films.take_next("2026-12-16") == ""


# ---- units --------------------------------------------------------------------------------------------------------------
def test_units_of_another_channel(chan, pen):
    with paths.use(pen):
        assert timers.render() == {} and timers.post_unit() == "mmchan-small-penguin-post"
        settings.save({"schedule": {"post_days": ["mon", "fri"], "evening_time": "21:15"}})
        u = timers.render()
        assert set(u) == {"mmchan-small-penguin-post.timer", "mmchan-small-penguin-post.service"}
        assert "OnCalendar=Mon,Fri *-*-* 21:15:00" in u["mmchan-small-penguin-post.timer"]
        assert f"Environment=CHANNEL_DATA={pen}\n" in u["mmchan-small-penguin-post.service"]
        assert all(f"Environment=CHANNEL_DATA={pen}\n" in t for n, t in timers.repost_units("2026-12-14", "evening", "2026-12-14 10:00").items() if n.endswith("service"))


# ---- the posting script, dry ------------------------------------------------------------------------------------------
def dry(folder: Path, root: Path, **env) -> str:
    subprocess.run(["bash", str(REPO / "channel" / "jobs" / "daily" / "post_evening.sh")], check=True, timeout=60, capture_output=True,
                   env={**os.environ, "CHANNEL_DATA": str(folder), "CHANNELS_DIR": str(root), "DRY_RUN": "1", "DAY_OVERRIDE": "2026-12-14", "FORCE_HA_BOOT": "1", **env})
    return (folder / "daily" / "2026-12-14" / "evening" / "status.log").read_text(encoding="utf-8")


def test_dry_run_of_another_channel_never_switches_the_pc_off(chan, pen):
    project(paths.REPO, "a")
    with paths.use(pen):
        films.add("a", {**KIT, "title": "Cookie Tin"}); films.take_next("2026-12-14")
    log = dry(pen, pen.parent)
    assert "stories/cookie-tin" in log and "DONE cookie-tin" in log and "no power-off" in log and "webhook" not in log


def test_dry_run_stops_without_links(chan):
    f = registry.folder(registry.create("Empty")["id"])
    assert "FAILED: no Instagram or YouTube link is set" in dry(f, f.parent)


def test_dry_run_of_the_main_channel_still_ends_the_old_way(chan):
    d = chan / "daily" / "2026-12-14"
    d.mkdir(parents=True); (d / "slug").write_text("my-film\n"); (d / "status.log").write_text("2026-12-14 05:00:00 DAY DONE my-film\n")
    (chan / "stories" / "my-film" / "clips").mkdir(parents=True); (chan / "stories" / "my-film" / "clips" / "film.mp4").write_bytes(b"x")
    log = dry(chan, paths.CHANNELS)
    assert "DONE my-film: dry run" in log and "HA boot: yes" in log


# ---- the API ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(chan, monkeypatch):
    monkeypatch.setattr(timers, "_sh", lambda *a: "")
    monkeypatch.setattr(timers, "_enabled", lambda *a: False)
    app = FastAPI(); app.include_router(channel_api.router); app.include_router(channel_api.list_router)
    channel_api._jobs.clear()
    return TestClient(app)


def test_api_add_list_and_pick_a_channel(api):
    assert [c["id"] for c in api.get("/api/channels").json()] == ["hahakidstamil"]
    assert api.post("/api/channels", json={"name": "Penguin", "instagram": "https://x.com/no"}).status_code == 400
    assert len(api.get("/api/channels").json()) == 1                     # a bad link makes nothing
    c = api.post("/api/channels", json={"name": "Penguin"}).json()
    row = api.get("/api/channels").json()[1]
    assert c["id"] == "penguin" and row["platforms"] == {"instagram": "unset", "youtube": "unset", "pinterest": "off"}
    assert api.get("/api/channel/settings?channel=nope").status_code == 404
    api.put("/api/channel/settings?channel=penguin", json={"heal": {"max_attempts": 1}})
    assert api.get("/api/channel/settings?channel=penguin").json()["settings"]["heal"]["max_attempts"] == 1
    assert api.get("/api/channel/settings").json()["settings"]["heal"]["max_attempts"] == 3
    assert api.patch("/api/channels/penguin", json={"name": "Small Penguin"}).json()["name"] == "Small Penguin"
    assert api.patch("/api/channels/penguin", json={"archived": True}).json()["archived"]
    assert api.patch("/api/channels/hahakidstamil", json={"archived": True}).status_code == 400


def test_api_keeps_main_only_things_off_other_channels(api):
    api.post("/api/channels", json={"name": "Penguin"})
    for m, u in (("post", "writer/start"), ("post", "run")):
        assert getattr(api, m)(f"/api/channel/{u}?channel=penguin", json={"job": "evening"}).status_code == 400
    assert api.get("/api/channel/films").status_code == 400
    assert api.get("/api/channel/films?channel=penguin").json()["films"] == []
    assert api.post("/api/channel/films/post?channel=penguin", json={"entry": "01-x"}).status_code == 400      # no link yet
    o = api.get("/api/channel/overview?channel=penguin").json()
    assert o["channel"]["id"] == "penguin" and o["films"] == []


def test_background_jobs_stay_with_their_channel(api, monkeypatch):
    api.post("/api/channels", json={"name": "Penguin", "instagram": "@penguin"})
    gate, seen = threading.Event(), []

    def check(plats, force):
        seen.append(registry.current()["id"]); gate.wait(5)
        return {}
    monkeypatch.setattr(channel_api.preflight, "check", check)
    a, b = api.post("/api/channel/preflight").json(), api.post("/api/channel/preflight?channel=penguin").json()
    assert a["id"] != b["id"]
    time.sleep(0.1); gate.set()
    assert sorted(seen) == ["hahakidstamil", "penguin"]
    assert [j["id"] for j in api.get("/api/channel/jobs?channel=penguin").json() if not j.get("orphan")] == [b["id"]]


def test_api_post_now_gives_today_the_film(api, pen, monkeypatch):
    project(paths.REPO, "a")
    started = []
    monkeypatch.setattr(timers, "retry_now", lambda day, slot: started.append((registry.current()["id"], day, slot)) or {"unit": "u"})
    entry = api.post("/api/channel/films?channel=small-penguin", json={"project": "a", "kit": {**KIT, "title": "Cookie Tin"}}).json()["entry"]
    today = time.strftime("%Y-%m-%d")
    assert api.post("/api/channel/films/post?channel=small-penguin", json={"entry": entry}).json()["day"] == today
    assert started == [("small-penguin", today, "evening")] and (pen / "daily" / today / "slug").read_text() == "cookie-tin\n"


def test_holder_names_the_channel_only_while_the_lock_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CHANNELS", tmp_path)
    assert browser.holder("browser") is None
    with browser.hold():
        assert browser.holder("browser")["channel"] == registry.current()["id"]
    assert browser.holder("browser") is None


def test_a_two_post_day_gets_two_timers_two_film_slots_and_a_second_wake(tmp_path, monkeypatch):
    patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "CHANNELS", tmp_path / "channels")
    cid = registry.create("Two A Day")["id"]
    with paths.use(registry.folder(cid)):
        settings.save({"schedule": {"post_days": ["mon", "tue"], "films_per_day": {"mon": 2}, "evening_time": "19:00", "noon_time": "12:00"}})
        units = timers.render()
        assert "*-*-* 12:00:00" in units[f"mmchan-{cid}-noon.timer"] and "OnCalendar=Mon *" in units[f"mmchan-{cid}-noon.timer"]
        assert "POST_SLOT=noon" in units[f"mmchan-{cid}-noon.service"]
        monday, tuesday = "2026-12-21", "2026-12-22"
        assert films.free_slot(monday) == "noon"
        (paths.DAILY / monday / "film2").mkdir(parents=True)
        (paths.DAILY / monday / "film2" / "slug").write_text("a\n")
        assert films.free_slot(monday) == "evening" and films.day_film(monday) == "" and films.day_film(monday, "noon") == "a"
        (paths.DAILY / tuesday).mkdir(parents=True)
        (paths.DAILY / tuesday / "slug").write_text("b\n")
        assert films.free_slot(tuesday) == ""
    second = [j for j in ha.jobs() if j["label"] == "Two A Day: second post"]
    assert second and second[0]["on"] == "11:55" and second[0]["days"] == ["mon"]


def test_cleanup_of_another_channel_needs_the_post_and_the_project_copy(tmp_path, monkeypatch):
    import runpy
    patch_paths(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(paths, "CHANNELS", tmp_path / "channels")
    monkeypatch.setattr(paths, "REPO", tmp_path)
    cid = registry.create("Clean Me")["id"]
    mod = runpy.run_path(str(paths.CODE / "jobs" / "cleanup" / "dry_run_mp4.py"))
    with paths.use(registry.folder(cid)):
        entry = paths.QUEUE / "01-film-a"
        entry.mkdir(parents=True)
        (entry / "mm.json").write_text('{"project": "p1", "film": "F.mp4"}')
        assert mod["project_copy"]("film-a") is None
        (tmp_path / "projects" / "p1").mkdir(parents=True)
        (tmp_path / "projects" / "p1" / "F.mp4").write_bytes(b"x")
        assert mod["project_copy"]("film-a").name == "F.mp4"


def test_waiting_films_are_listed_and_a_late_boot_still_posts(chan, pen):
    project(paths.REPO, "a")
    with paths.use(pen):
        slug = films.add("a", {**KIT, "title": "Cookie Tin"})["slug"]
        row = next(r for r in status.overview()["stories"] if r["slug"] == slug)
        assert row["status"] == "waiting" and row["date"]
        assert timers.window("evening")["run_until"] == "23:30"
    assert timers.window("evening")["run_until"] == "20:30"


def test_a_film_that_fails_the_check_is_not_passed(chan, pen, monkeypatch):
    project(paths.REPO, "a")
    with paths.use(pen):
        entry = films.add("a", {**KIT, "title": "Cookie Tin"})["entry"]
        monkeypatch.setattr(review, "judge", lambda *a: review.Verdict(seen="x", faults=[review.Fault(text="two cars")]))
        assert not review.review(entry, lambda t: None) and films.films()[0]["review"]["faults"][0]["text"] == "two cars"
        monkeypatch.setattr(review, "judge", lambda *a: review.Verdict(seen="x", faults=[review.Fault(text="flicker", severity="minor")]))
        assert review.review(entry, lambda t: None)
        def down(*a):
            raise RuntimeError("model is down")
        monkeypatch.setattr(review, "judge", down)
        assert not review.review(entry, lambda t: None)


def test_a_prepared_film_is_taken_first(chan, pen):
    with paths.use(pen):
        settings.save({"making": {"ideas": ["an idea"], "prepared": [{"project": "a", "title": "A"}, {"project": "b"}]}})
        assert making.pick(settings.load(), print)["project"] == "a"
        making._move_prepared("a", again=True)
        assert [x["project"] for x in settings.get("making.prepared")] == ["b", "a"]
        making._move_prepared("b")
        assert [x["project"] for x in settings.get("making.prepared")] == ["a"]


def test_a_browser_started_for_a_task_is_stopped_after_it(chan, monkeypatch):
    calls = []
    monkeypatch.setattr(browser, "stop_container", lambda: calls.append("stop"))
    for started in (True, False):
        monkeypatch.setattr(browser, "start_if_stopped", lambda *a, **k: started)
        with browser.hold():
            assert calls == ([] if started else ["stop"])
    assert calls == ["stop"]


def test_sign_in_dates_warn_before_they_end(chan, monkeypatch):
    from channel import signin
    now = signin.datetime.fromisoformat("2026-12-18T00:00:00+00:00").timestamp()
    assert signin.level(True, "2027-01-14T00:00:00.000Z", now)[0] == "ok"
    assert signin.level(True, "2026-12-22T00:00:00.000Z", now)[0] == "soon"
    assert signin.level(True, "2026-12-17T00:00:00.000Z", now)[0] == "expired" and signin.level(False, "", now)[0] == "expired"
    monkeypatch.setattr(signin, "_ask", lambda cmd: {"logged_in": True, "expires": "2027-01-14T00:00:00Z"})
    assert [r["level"] for r in signin.status(now)] == ["ok", "ok"]
    monkeypatch.setattr(signin, "_ask", lambda cmd: None)                       # container stopped: the last answer stays
    assert [r["key"] for r in signin.status(now + 3600)] == ["host", "browser"]
