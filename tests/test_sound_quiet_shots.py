from moviemaker import config, sound


def spec(**v):
    s = config.default_sound()
    s["video"].update(v)
    return s


def test_quiet_shots_make_the_sound_non_default_and_are_cleaned(tmp_path):
    assert sound.is_default(spec())
    assert not sound.is_default(spec(no_voice_shots=["s05_02"]))
    out = sound.clean({"video": {"mode": "full", "no_voice_shots": ["s05_02", "s05_02", "zzz", 7]}}, tmp_path, {"s05_02", "s06_02"})
    assert out["video"]["no_voice_shots"] == ["s05_02"]
    assert sound.silenced(out) == {"s05_02"}
