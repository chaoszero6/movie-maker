"""Who speaks in a shot, voice samples given to H3 (voice_refs), and talking shots sized from their words."""
import wave

from moviemaker import agent, config, dialogue
from moviemaker import workflows as wf
from moviemaker.schema import Plan, plan_problems


def plan(*prompts, durations=None):
    shots = [{"id": f"a{i}", "duration_s": (durations or [5] * len(prompts))[i], "characters": ["maya", "ravi"],
              "keyframe_prompt": "Maya and Ravi at the gate.", "video_prompt": vp} for i, vp in enumerate(prompts)]
    return Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "maya", "name": "Maya Pillai", "age": 30, "description": "d"},
                       {"id": "ravi", "name": 'Ravi "Rocket" Nair', "age": 32, "description": "d"}],
        "locations": [{"id": "yard", "name": "Yard", "description": "r"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "yard", "shots": shots}]})


SOLO = 'Maya turns to Ravi and says warmly: "You came back."'
DUET = 'Ravi, grinning: "Of course." Maya laughs: "Took you long enough."'


def test_lines_and_speakers():
    p = plan(SOLO, DUET, 'Maya hugs Ravi. Then she whispers: "Stay."',
             'Maya and Ravi, all together, loud: "Home!"', 'The "Rocket" roars past.')
    sh = [s for _, s in p.shots()]
    assert dialogue.lines(p, sh[0]) == [("maya", "You came back.")]            # the sentence's subject, not Ravi
    assert dialogue.speakers(p, sh[1]) == ["ravi", "maya"]
    assert dialogue.sole_speaker(p, sh[1]) is None
    assert dialogue.sole_speaker(p, sh[2]) == "maya"                         # a pronoun: the earlier subject
    assert dialogue.lines(p, sh[3])[0][0] == dialogue.GROUP and dialogue.sole_speaker(p, sh[3]) is None
    assert dialogue.lines(p, sh[4]) == []                                    # a nickname in quotes is not a line


def test_speech_seconds_and_problems():
    p = plan(SOLO, DUET, durations=[2, 12])
    a0, a1 = [s for _, s in p.shots()]
    assert dialogue.speech_seconds(p, a0) == round(0.5 + 3 * 0.28 + 1.0, 2)
    assert dialogue.speech_seconds(p, a1) == round(0.5 + 6 * 0.28 + 1.2 + 1.0, 2)
    assert dialogue.speech_problems(p, {}) == ([], [])                        # older projects: no check
    probs, warns = dialogue.speech_problems(p, {"speech_rate_s_per_word": 0.28})
    assert any("a0" in x and "lines need" in x for x in probs) is False      # 2.34 s fits in 2 s + 0.5 s slack
    assert any("a1" in x and "without speech" in x for x in warns)
    long = plan('Maya says: "' + " ".join(["word"] * 30) + '"', durations=[5])
    probs, _ = dialogue.speech_problems(long, {"speech_rate_s_per_word": 0.28})
    assert probs and "a0" in probs[0]
    assert any("a0" in x for x in plan_problems(long, {"max_shot_length_s": 10, "speech_rate_s_per_word": 0.28}))
    assert not any("lines need" in x for x in plan_problems(long, {"max_shot_length_s": 10}))


def _wav(path, secs=3.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"\x00\x01" * int(8000 * secs))
    return path


def _specs(tmp_path, p, voices=None, **render):
    s = config.load()
    data = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
            "rating": "adult", "voices": voices or {},
            "render": config.default_render() | {"keyframe_mode": "shot", "clip_mode": "auto"} | render}
    return agent.specs(data, p, s, tmp_path)


def test_voice_samples_go_to_later_clips_only(tmp_path):
    p = plan(SOLO, DUET, SOLO)
    f = _wav(tmp_path / "sound" / "voice" / "maya-a0.wav")
    voices = {"maya": {"file": "sound/voice/maya-a0.wav", "shot": "a0", "auto": True}}
    c = _specs(tmp_path, p, voices)["clips"]
    assert c["a0"]["voices"] == []                                         # the clip it was cut from: unchanged
    assert c["a1"]["voices"] == [("maya", "sound/voice/maya-a0.wav")]      # Ravi has no sample, Maya does
    assert c["a1"]["prompt"].startswith("<Audio 1> is the voice of Maya Pillai")
    plain = _specs(tmp_path, p)["clips"]
    assert plain["a0"]["sig"] == c["a0"]["sig"] and plain["a1"]["sig"] != c["a1"]["sig"]
    off = _specs(tmp_path, p, voices, voice_refs="off")["clips"]
    assert off["a1"]["voices"] == [] and off["a1"]["sig"] == plain["a1"]["sig"]
    old = config.default_render() | {"keyframe_mode": "shot", "clip_mode": "auto"}
    old.pop("voice_refs")                                                  # a project made before the setting
    assert _specs(tmp_path, p, voices, **{})["clips"]["a2"]["voices"]
    s = config.load()
    d = {"models": s["models"], "refs": {}, "shots": {}, "title": "T", "previews": {}, "seed_offsets": {},
         "rating": "adult", "voices": voices, "render": old}
    assert agent.specs(d, p, s, tmp_path)["clips"]["a2"]["voices"] == []
    # an uploaded (or series) sample has no source shot: every talking clip uses it, and a new file re-renders them
    up = {"maya": {"file": "sound/voice/maya-a0.wav", "user": True}}
    c2 = _specs(tmp_path, p, up)["clips"]
    assert c2["a0"]["voices"] and c2["a2"]["voices"]
    f.write_bytes(f.read_bytes() + b"\x00\x00")
    assert _specs(tmp_path, p, up)["clips"]["a0"]["sig"] != c2["a0"]["sig"]
    missing = {"maya": {"file": "sound/voice/gone.wav", "user": True}}
    assert _specs(tmp_path, p, missing)["clips"]["a0"]["voices"] == []


def test_h3_graph_carries_the_voice_samples(models, render):
    p1 = dict(models["video_pass1"])
    p2 = dict(models["video_pass2"], enabled=False, scale=1, steps=4, denoise=0.35, inherit_loras=True)
    g, _, _ = wf.h3(mode="i2va", prompt="x", frames=22, width=864, height=480, first="a.png", last=None, refs=[],
                    p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t",
                    audios=["v1.wav", "v2.wav", "v3.wav", "v4.wav"])
    loads = [n for n in g.values() if n["class_type"] == "LoadAudio"]
    assert [n["inputs"]["audio"] for n in loads] == ["v1.wav", "v2.wav", "v3.wav"]      # H3 takes at most 3
    enc = [n for n in g.values() if n["class_type"] == "MiniMaxH3ReferenceToVideo"]
    assert enc and all(sorted(k for k in n["inputs"] if k.startswith("ref_audios.")) ==
                       ["ref_audios.ref_audio_0", "ref_audios.ref_audio_1", "ref_audios.ref_audio_2"] for n in enc)
    g0, _, _ = wf.h3(mode="i2va", prompt="x", frames=22, width=864, height=480, first="a.png", last=None, refs=[],
                     p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t")
    assert not any(n["class_type"] == "LoadAudio" for n in g0.values())


def test_voice_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    import server.app as appmod
    monkeypatch.setattr(appmod.worker, "submit", lambda task: None)
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    _wav(pr.dir / "sound" / "voice" / "v.wav")
    c = TestClient(appmod.app)
    r = c.put(f"/api/projects/{pr.id}/voices/maya", json={"file": "sound/voice/v.wav"})
    assert r.status_code == 200 and r.json()["voices"]["maya"]["user"] is True
    assert c.put(f"/api/projects/{pr.id}/voices/maya", json={"file": "../x.wav"}).status_code in (400, 403)
    _wav(pr.dir / "sound" / "voice" / "short.wav", 0.4)
    assert c.put(f"/api/projects/{pr.id}/voices/maya", json={"file": "sound/voice/short.wav"}).status_code == 400
    r = c.put(f"/api/projects/{pr.id}/voices/maya", json={"file": ""})
    assert "maya" not in r.json()["voices"] and (pr.dir / "sound" / "voice" / "v.wav").is_file()


def test_talk_and_acting_rules_reach_the_planner():
    from moviemaker import planner
    from moviemaker.config import prompt_text
    guide = prompt_text("shot_prompt_guide")
    assert "{{talk}}Acting:" in guide and "eyes first" in guide.replace("the eyes first", "eyes first")
    ctx = planner._ctx({"speech_rate_s_per_word": 0.3})
    assert "0.3 s a word" in ctx["talk"] and "question and its answer" in ctx["talk"]
    assert planner._ctx({})["talk"] == ""                                   # older projects: unchanged
    p = plan(SOLO)
    p2 = Plan.model_validate(p.model_dump() | {"scenes": [dict(p.model_dump()["scenes"][0], shots=[
        dict(p.model_dump()["scenes"][0]["shots"][0], emotional=True)])]})
    assert [s for _, s in p2.shots()][0].emotional is True


def test_clip_whose_inputs_changed_during_its_render_is_made_again(monkeypatch, tmp_path):
    """A keyframe picked in the dashboard while its clip renders: render again (a new signature), not 'a loop'."""
    from moviemaker import agent as A
    sigs = iter(["s1", "s2"])
    made = []

    class R:
        settings = {"connections": {}}
        task = type("T", (), {"once": {}})()
        p = type("P", (), {"dir": tmp_path})()
        def check_stop(self): pass
        def data(self): return {}
        def state(self, **k): pass
        def log(self, *a, **k): made.append(("log", a[0]))
        def _make_clip(self, s, d, t): made.append(s["sig"])

    state = {"n": 0}

    def fake_specs(*a, **k):
        state["n"] += 1
        if state["n"] > 2:
            return {"reangles": {}, "clips": {"a0": {"current": True}}}
        return {"reangles": {}, "clips": {"a0": {"key": "clip:a0", "current": False, "sig": next(sigs)}}}
    monkeypatch.setattr(A, "specs", fake_specs)
    p = plan(SOLO)
    A.Runner._make_clips(R(), p, 1)
    assert [m for m in made if not isinstance(m, tuple)] == ["s1", "s2"]
    assert any("changed while it rendered" in m[1] for m in made if isinstance(m, tuple))
