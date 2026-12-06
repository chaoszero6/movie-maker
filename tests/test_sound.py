"""Sound layers: spec cleaning, old options folded in, content rules, engines, and the ffmpeg mix."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from moviemaker import assemble as asm, config, sound, workflows
from tests.test_assemble_review import clip


def tone(path: Path, seconds: float, hz: int) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={seconds}",
                    str(path)], check=True)
    return path


def rms(path: Path, start: float, length: float) -> float:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(length), "-i", str(path), "-af",
                        "astats=metadata=1:reset=0,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
                        "-f", "null", "-"], capture_output=True, text=True)
    vals = [float(l.split("=")[1]) for l in r.stdout.splitlines() if "RMS_level=" in l and "inf" not in l]
    return vals[-1] if vals else -200.0


def test_old_music_option_becomes_a_layer():
    d = {"render": dict(config.default_render(), audio="music_only", music_file="uploads/m.mp3", music_volume=0.5)}
    s = sound.effective(d)
    assert s["video"]["mode"] == "off" and s["music"][0]["file"] == "uploads/m.mp3" and s["music"][0]["volume"] == 0.5
    assert sound.is_default(sound.effective({"render": config.default_render()}))


def test_clean(tmp_path):
    (tmp_path / "sound").mkdir()
    (tmp_path / "sound" / "m.mp3").write_bytes(b"x")
    spec = {"video": {"mode": "weird", "volume": 9}, "music": [{"file": "sound/m.mp3", "shot": "a"},
                                                               {"file": "../../etc/passwd"}],
            "narration": [{"id": "n1", "text": "Once upon a time", "shot": "zzz", "voice": {"kind": "design", "age": "child"}},
                          {"id": "n1", "text": "again"}, {"text": "   "}],
            "sfx": [{"prompt": "door creaks", "duration": 99}]}
    c = sound.clean(spec, tmp_path, {"a", "b"})
    assert c["video"] == {"mode": "full", "volume": 3.0}
    assert len(c["music"]) == 1 and c["music"][0]["shot"] == "a"
    assert [n["text"] for n in c["narration"]] == ["Once upon a time", "again"]
    assert c["narration"][0]["shot"] is None and c["narration"][0]["voice"]["age"] == "child"
    assert len({n["id"] for n in c["narration"]}) == 2
    assert c["sfx"][0]["duration"] == 30


def test_content_rules():
    child = {"narration": [{"id": "n", "text": "hello there", "voice": {"age": "child"}}], "sfx": []}
    assert sound.check_content(child, "all_ages") == []
    assert "child" in sound.check_content(child, "adult")[0]
    s = {"models": {"sound": dict(config.default_models({})["sound"], sfx_model="mmaudio_large_44k_ablit.safetensors")}}
    assert sound.check_models(s, "all_ages") and not sound.check_models(s, "adult")


def test_engines_need_files_on_disk(tmp_path):
    s = {"connections": {"comfy_dir": str(tmp_path / "ComfyUI")}, "models": config.default_models({})}
    assert not any(e["ok"] for e in sound.engines(s).values())
    om = tmp_path / "ComfyUI" / "models" / "TTS" / "omnivoice" / "OmniVoice"
    om.mkdir(parents=True)
    (om / "model.safetensors").write_bytes(b"x")
    assert sound.engines(s)["narration"]["ok"] and not sound.engines(s)["sfx"]["ok"]
    with pytest.raises(RuntimeError, match="download"):
        sound.require_engine(s, "sfx")


def test_tts_graph_child_design_and_clone(object_info_full):
    g, save = workflows.tts(text="Hello", seed=3, prefix="p", voice={"kind": "design", "age": "child", "gender": "female"})
    kinds = {n["class_type"] for n in g.values()}
    assert {"OmniVoiceEngineNode", "OmniVoiceInstructionBuilderNode", "UnifiedVoiceDesignerNode", "SaveAudio"} <= kinds
    assert "UnifiedTTSTextNode" not in kinds          # OmniVoice design is refused by the plain TTS node
    eng = next(n for n in g.values() if n["class_type"] == "OmniVoiceEngineNode")
    assert eng["inputs"]["mode"] == "Voice Design"
    g2, _ = workflows.tts(text="Hello", seed=3, prefix="p", voice={"kind": "clone", "ref_text": "hi"}, reference="a.wav")
    cv = next(n for n in g2.values() if n["class_type"] == "CharacterVoicesNode")
    assert cv["inputs"]["reference_text"] == "hi"
    if object_info_full:
        for graph in (g, g2):
            for n in graph.values():
                assert n["class_type"] in object_info_full, n["class_type"]
                spec = object_info_full[n["class_type"]]["input"]
                for k in spec.get("required", {}):
                    assert k in n["inputs"], (n["class_type"], k)


@pytest.fixture(scope="module")
def object_info_full():
    p = config.DATA / "object_info.json"
    return json.loads(p.read_text()) if p.is_file() else None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_mix_places_layers_and_ducks(tmp_path):
    a, b = clip(tmp_path / "a.mp4", 72, "red", 300), clip(tmp_path / "b.mp4", 72, "blue", 300)
    r = dict(config.default_render(), transition="cut", title_card=False, output_resize="none", audio="keep")
    film, tl = asm.assemble(clips=[(a, False, "s1", "a"), (b, False, "s1", "b")], render=r, size=(320, 176), title="T",
                            work=tmp_path / "w", out=tmp_path / "T.mp4", music=None, log=lambda m: None)
    (tmp_path / "sound").mkdir()
    tone(tmp_path / "sound" / "m.wav", 2.0, 1000)
    tone(tmp_path / "sound" / "fx.wav", 0.5, 2500)
    spec = sound.clean({"video": {"mode": "off"}, "music": [{"file": "sound/m.wav", "loop": True, "fade_out": 0}],
                        "sfx": [{"id": "fx", "file": "sound/fx.wav", "shot": "b", "offset": 1.0}], "loudnorm": False},
                       tmp_path, {"a", "b"})
    logs = []
    sound.mix(film=film, timeline=tl, spec=spec, pdir=tmp_path, assets={}, out=film, log=logs.append)
    assert asm.probe(film)["frames"] == 144 and abs(sound.duration(film) - 6.0) < 0.1
    # the looped music plays to the end; the effect starts 1 s into shot b (film 4.0 s)
    assert rms(film, 5.0, 0.5) > -40
    assert rms(film, 4.05, 0.4) > rms(film, 3.2, 0.4) + 1
    # a layer whose shot is gone is left out, not an error
    spec["sfx"][0]["shot"] = "gone"
    sound.mix(film=film, timeline=tl, spec=spec, pdir=tmp_path, assets={}, out=film, log=logs.append)
    assert any("no longer in the film" in m for m in logs)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_mix_with_narration_and_ducking(tmp_path):
    a = clip(tmp_path / "a.mp4", 96, "red", 300)
    r = dict(config.default_render(), transition="cut", title_card=False, output_resize="none", audio="keep")
    film, tl = asm.assemble(clips=[(a, False, "s1", "a")], render=r, size=(320, 176), title="T",
                            work=tmp_path / "w", out=tmp_path / "T.mp4", music=None, log=lambda m: None)
    (tmp_path / "sound").mkdir()
    tone(tmp_path / "sound" / "m.wav", 4.0, 1000)
    tone(tmp_path / "sound" / "n.wav", 1.0, 600)
    spec = sound.clean({"music": [{"file": "sound/m.wav"}], "narration": [{"id": "n", "text": "x", "shot": "a",
                                                                            "offset": 2.0}]}, tmp_path, {"a"})
    assets = {"narration:n": {"file": "sound/n.wav", "sig": "s"}}
    sound.mix(film=film, timeline=tl, spec=spec, pdir=tmp_path, assets=assets, out=film, log=lambda m: None)
    assert abs(sound.duration(film) - 4.0) < 0.1 and asm.probe(film)["audio"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_clip_with_audio_keeps_length(tmp_path):
    a = clip(tmp_path / "a.mp4", 48, "red", 300)
    t = tone(tmp_path / "t.wav", 0.5, 900)
    out = sound.clip_with_audio(a, t, tmp_path / "o.mp4")
    assert abs(sound.duration(out) - 2.0) < 0.1


def test_clean_transcript():
    assert sound.clean_transcript("[no speech]") == ""
    assert sound.clean_transcript(" (music) Listen, [laughs] the pan ♪ tells you. ") == "Listen, the pan tells you."


def test_review_only_stems_keep_the_film(tmp_path):
    """Separating voices just to see them in the review must not make the film stale."""
    spec = sound.clean({"review_stems": True}, tmp_path, set())
    assert spec["review_stems"] and sound.is_default(spec)
    d = {"sound": spec, "render": config.default_render(), "shots": {}}
    assert sound.film_sig(d, None, {"models": config.default_models({})}, tmp_path) == ""
