"""Pauses without speech, subtitles, the story check, and smoothed quiet joins (ffmpeg on tiny generated media)."""
import subprocess

import pytest

from moviemaker import assemble as asm, config, sound, storycheck, subtitles
from moviemaker.schema import Plan


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, timeout=60)


def tone_gap_tone(path, a=1.0, gap=3.0, b=1.0):
    """A loud tone, silence, a loud tone: speech, a pause, speech."""
    ff("-f", "lavfi", "-i", f"sine=f=440:d={a}", "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono:d={gap}",
       "-f", "lavfi", "-i", f"sine=f=440:d={b}", "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]",
       "-map", "[a]", str(path))
    return path


def plan():
    shots = [{"id": "a", "duration_s": 5, "characters": ["maya"], "keyframe_prompt": "k",
              "video_prompt": 'Maya says: "Where were you?"'},
             {"id": "b", "duration_s": 5, "characters": ["maya"], "keyframe_prompt": "k",
              "video_prompt": 'Maya, softly: "Never mind. Come in, the tea is getting cold and the rain will not stop."'}]
    return Plan.model_validate({"title": "T", "style": "s",
        "characters": [{"id": "maya", "name": "Maya", "age": 30, "description": "d"}],
        "locations": [{"id": "yard", "name": "Yard", "description": "r"}],
        "scenes": [{"id": "s1", "location_id": "yard", "shots": shots}]})


def timeline():
    return [{"shot": "a", "scene": "s1", "start": 0.0, "end": 5.0, "duration": 5.0, "frames": 120, "clip_frames": 120},
            {"shot": "b", "scene": "s1", "start": 5.0, "end": 10.0, "duration": 5.0, "frames": 120, "clip_frames": 120}]


def test_silences_and_pauses(tmp_path):
    a = tone_gap_tone(tmp_path / "a.wav", 1.0, 3.0, 1.0)
    quiet = sound.silences(a, -40, 0.3)
    assert len(quiet) == 1 and abs(quiet[0][0] - 1.0) < 0.15 and abs(quiet[0][1] - 4.0) < 0.15
    tone_gap_tone(tmp_path / "b.wav", 0.5, 0.5, 4.0)
    data = {"film": {"timeline": timeline()}, "shots": {"a": {"clip": {"file": "a.wav"}}, "b": {"clip": {"file": "b.wav"}}},
            "sound_assets": {}}
    out = sound.pauses(data, plan(), tmp_path, 2.0)
    assert not out["exact"]                                          # no separated voices
    p = out["pauses"]
    assert len(p) == 1 and p[0]["shot"] == "a" and 2.5 < p[0]["length"] < 3.5 and p[0]["talk"]
    assert p[0]["lines"] == ["Maya: “Where were you?”"] and "Never mind" in p[0]["after"]
    # a.wav ends at 5 s with a tone, b.wav starts with 0.5 s tone: the pause at 1–4 s does not run on into b
    data["sound_assets"] = {"stem:a": {"file": "a.wav"}, "stem:b": {"file": "b.wav"}}
    assert sound.pauses(data, plan(), tmp_path, 2.0)["exact"]


def test_srt_and_chunks():
    long = "Never mind. " + " ".join(["word"] * 40)
    parts = subtitles._chunks(long)
    assert all(len(x) <= subtitles.MAX_CHARS for x in parts) and " ".join(parts).split() == long.split()
    text = subtitles.srt([(0.5, 2.0, "Where were you?"), (61.25, 63.0, "A much longer line that has to wrap onto two lines")])
    assert text.startswith("1\n00:00:00,500 --> 00:00:02,000\nWhere were you?\n")
    assert "00:01:01,250 --> 00:01:03,000" in text and text.count("\n") >= 8


def test_subtitles_from_planned_lines(tmp_path):
    tone_gap_tone(tmp_path / "a.wav", 0.4, 1.0, 2.0)          # speech from 1.4 s to 3.4 s of shot a
    tone_gap_tone(tmp_path / "b.wav", 3.0, 2.0, 0.01)
    data = {"film": {"timeline": timeline()}, "shots": {},
            "sound_assets": {"stem:a": {"file": "a.wav"}, "stem:b": {"file": "b.wav"}}, "sound": {}}
    film = tmp_path / "Film.mp4"
    ff("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=10", str(film.with_suffix(".m4a")))
    film.write_bytes(film.with_suffix(".m4a").read_bytes())
    out = subtitles.write(data, plan(), tmp_path, film, timeline())
    assert out == tmp_path / "Film.srt"
    srt = out.read_text()
    assert "Where were you?" in srt and "Never mind." in srt and "rain will not stop." in srt
    items = subtitles.cues(data, plan(), tmp_path, film, timeline())
    assert items[0][0] < 1.0 and items[0][1] <= 5.0 and all(5.0 <= a for a, _, t in items[1:])


def test_story_check_writes_suggested_comments(tmp_path, monkeypatch):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    s = config.load()
    s["llm"]["profiles"]["vis"] = {"vision": True}
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local", "reviewer": "vis"},
                     settings=s)
    (pr.dir / "plan.json").write_text(plan().model_dump_json())
    ff("-f", "lavfi", "-i", "testsrc=s=160x90:r=24:d=10", "-f", "lavfi", "-i", "sine=d=10", "-shortest",
       "-c:v", "libx264", "-c:a", "aac", str(pr.dir / "T.mp4"))
    pr.update(lambda d: d.update(film={"file": "T.mp4", "timeline": timeline(), "sig": "x"}))

    def no_whisper(*a, **k):
        raise RuntimeError("no transcriber")
    monkeypatch.setattr(sound, "transcribe", no_whisper)
    seen = []

    class Fake:
        def json(self, model, system, user, images=None, **kw):
            seen.append((user.split("\n")[0], len(images or [])))
            if model is storycheck.StoryRead:
                assert "The plan" not in user and "(planned)" in user
                return storycheck.StoryRead(story="A woman waits.", stumbles=[{"at_s": 5.2, "text": "a cut jumps"}])
            assert "The plan" in user and "A woman waits." in user
            return storycheck.Verdict(summary="One fault.", faults=[{"at_s": 4.8, "end_s": 5.6, "category": "continuity",
                                                                     "text": "Maya jumps to the door at the cut"}])
    monkeypatch.setattr(storycheck, "client", lambda settings, name: Fake())
    res = storycheck.run(pr, s, lambda *a: None)
    assert res["status"] == "done" and res["faults"] == 1
    assert seen[0] == ("STEP 1 — WATCH", 5) and seen[1][0] == "STEP 2 — COMPARE"
    c = pr.load()["review"]["comments"][0]
    assert c["status"] == "suggested" and c["category"] == "continuity"
    assert [m["shot"] for m in c["shots"]] == ["a", "b"]
    assert storycheck.frame_times(10) == [1.0, 3.0, 5.0, 7.0, 9.0] and len(storycheck.frame_times(300)) == 24


def test_story_check_needs_a_vision_reviewer(tmp_path, monkeypatch):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local", "reviewer": "nope"},
                     settings=s)
    (pr.dir / "plan.json").write_text(plan().model_dump_json())
    (pr.dir / "T.mp4").write_bytes(b"x")
    pr.update(lambda d: d.update(film={"file": "T.mp4", "timeline": timeline()}))
    with pytest.raises(RuntimeError, match="vision"):
        storycheck.run(pr, s, lambda *a: None)


def _clip(path, audio_filter, secs=2.0):
    ff("-f", "lavfi", "-i", f"color=c=gray:s=160x90:r=24:d={secs}", "-f", "lavfi", "-i", audio_filter,
       "-t", str(secs), "-c:v", "libx264", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(path))
    return path


def test_smooth_joins_only_where_it_is_quiet(tmp_path):
    hum = "anoisesrc=d=3:c=pink:a=0.003"                        # quiet ambience
    a = _clip(tmp_path / "a.mp4", hum)
    b = _clip(tmp_path / "b.mp4", hum)
    loud = _clip(tmp_path / "c.mp4", "sine=f=300:d=3")            # speech-loud right at the join
    clips = [(a, False, "s1", "a", 0), (b, False, "s1", "b", 22), (loud, False, "s1", "c", 22),
             (a, False, "s2", "d", 22)]
    norm = [(asm.normalise(c[0], tmp_path / f"n{i}.mp4", (160, 90), False, c[4]), c[2]) for i, c in enumerate(clips)]
    before = [asm.probe(n)["frames"] for n, _ in norm]
    logs = []
    done = asm.smooth_joins(clips, norm, tmp_path, logs.append)
    assert done == ["a→b"]                                        # b→c is loud; d starts a new scene
    assert norm[0][0].name.endswith("-smooth.mp4") and norm[1][0].name == "n1.mp4"
    assert [asm.probe(n)["frames"] for n, _ in norm] == before
    assert abs(asm.probe(norm[0][0])["duration"] - asm.probe(tmp_path / "n0.mp4")["duration"]) < 0.06
    assert "left 1 alone" in logs[0]


def test_review_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    (pr.dir / "plan.json").write_text(plan().model_dump_json())
    tone_gap_tone(pr.dir / "a.wav", 1.0, 3.0, 1.0)
    tone_gap_tone(pr.dir / "b.wav", 4.0, 0.5, 0.5)
    ff("-f", "lavfi", "-i", "testsrc=s=160x90:r=24:d=10", "-i", str(pr.dir / "a.wav"), "-i", str(pr.dir / "b.wav"),
       "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1[a]", "-map", "0:v", "-map", "[a]", "-c:v", "libx264",
       "-c:a", "aac", str(pr.dir / "T.mp4"))
    pr.update(lambda d: d.update(film={"file": "T.mp4", "timeline": timeline(), "sig": "x"},
                                 shots={"a": {"clip": {"file": "a.wav"}}, "b": {"clip": {"file": "b.wav"}}}))
    c = TestClient(appmod.app)
    r = c.get(f"/api/projects/{pr.id}/review/pauses").json()
    assert [x["shot"] for x in r["pauses"]] == ["a"]
    assert c.get(f"/api/projects/{pr.id}/review/pauses").json() == r          # cached
    r = c.post(f"/api/projects/{pr.id}/film/subtitles")
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["file"] == "T.srt" and "Where were you?" in (pr.dir / "T.srt").read_text()
    assert pr.load()["film"]["subtitles"] == "T.srt"
    started = []
    monkeypatch.setattr(storycheck, "run", lambda *a, **k: started.append(1))
    assert c.post(f"/api/projects/{pr.id}/review/story_check").json() == {"status": "running"}
    assert c.post(f"/api/projects/{pr.id}/review/story_check").status_code in (200, 409)


def test_keep_ranges_and_clip_frame():
    assert asm.keep_ranges(120, False, 0, []) == [(0, 119)]
    assert asm.keep_ranges(120, True, 22, [[40, 59]]) == [(22, 39), (60, 118)]
    assert asm.keep_ranges(120, False, 0, [[0, 9], [100, 140]]) == [(10, 99)]
    assert asm.keep_ranges(120, False, 0, [[0, 119]]) == []
    seg = {"trimmed_first": 22, "cuts": [[40, 59]]}
    assert asm.clip_frame(seg, 0) == 22 and asm.clip_frame(seg, 17) == 39 and asm.clip_frame(seg, 18) == 60


def test_normalise_with_cuts_keeps_picture_and_sound_together(tmp_path):
    clip = _clip(tmp_path / "a.mp4", "sine=f=300:d=3")
    n = asm.normalise(clip, tmp_path / "n.mp4", (160, 90), False, 0, [[24, 47]])
    info = asm.probe(n)
    assert info["frames"] == asm.probe(clip)["frames"] - 24
    assert abs(info["duration"] - info["frames"] / 24) < 0.08


def test_film_cuts_and_the_film_signature():
    from moviemaker.agent import film_cuts, specs
    p = plan()
    d = {"cuts": {"shots": ["a", "zz"], "ranges": [{"shot": "a", "a": 1, "b": 2}, {"shot": "b", "a": 10, "b": 30}]}}
    assert film_cuts(d, p) == (["a"], {"b": [[10, 30]]})
    assert film_cuts({"cuts": {"shots": ["a", "b"]}}, p)[0] == ["a"]          # one shot always stays


def test_cut_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    import server.app as appmod
    queued = []
    monkeypatch.setattr(appmod.worker, "submit", lambda task: queued.append(task))
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    (pr.dir / "plan.json").write_text(plan().model_dump_json())
    (pr.dir / "T.mp4").write_bytes(b"x")
    pr.update(lambda d: d.update(film={"file": "T.mp4", "timeline": timeline(), "sig": "x"},
                                 shots={"a": {"clip": {"file": "a.mp4"}},
                                        "b": {"clip": {"file": "b.mp4"}}}))
    c = TestClient(appmod.app)
    r = c.post(f"/api/projects/{pr.id}/review/cut", json={"start": 6.0, "end": 7.0})
    assert r.status_code == 200, r.text
    assert pr.load()["cuts"]["ranges"][0] | {"id": ""} == {"id": "", "shot": "b", "a": 24, "b": 47} and queued
    r = c.post(f"/api/projects/{pr.id}/review/cut", json={"start": 0.0, "end": 5.0}).json()
    assert r["cuts"]["shots"] == ["a"] and len(r["cuts"]["ranges"]) == 1
    assert c.put(f"/api/projects/{pr.id}/cuts", json={"shots": ["a", "b"]}).status_code == 400
    assert c.put(f"/api/projects/{pr.id}/cuts", json={"ranges": [{"shot": "b", "a": 5, "b": 500}]}).status_code == 400
    r = c.put(f"/api/projects/{pr.id}/cuts", json={"shots": [], "ranges": []}).json()
    assert r["cuts"] == {"shots": [], "ranges": []}
