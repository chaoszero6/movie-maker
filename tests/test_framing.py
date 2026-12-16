from moviemaker import keyframes as kf
from tests.test_attire import plan


def first(text, **kw):
    p = plan()
    sc = p.scenes[0]
    sh = sc.shots[0]
    for k, v in kw.items():
        setattr(sh, k, v)
    return kf.keyframe_prompt(p, sc, sh, text, "", 2).splitlines()[0]


def test_shot_size_comes_first():
    assert first("Close-up, right side view. Meera and Vikram.").startswith("Close-up framing")
    assert first("Extreme close-up of her eyes.").startswith("Extreme close-up")
    assert first("Eye-level medium shot, closer in.").startswith("Medium shot framing")
    assert first("Wide shot of the haveli.").startswith("Wide framing")


def test_first_named_size_wins_and_none_is_quiet():
    assert first("Medium shot, then close-up later").startswith("Medium shot framing")
    assert not first("Meera sits on the bed.").startswith(("Close", "Medium", "Wide"))


def test_cut_camera_distance_is_used():
    from moviemaker.schema import CameraAngle
    t = first("Right side view of them.", start="cut", camera=CameraAngle(distance="close-up"))
    assert t.startswith("Close-up framing")
