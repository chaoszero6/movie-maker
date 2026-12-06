from pathlib import Path

from moviemaker.project import film_filename, unique_path
from moviemaker.schema import frames_for


def test_frame_grid():
    for s in (0.1, 1, 2, 3.3, 5, 7.5, 10, 20):
        f = frames_for(s)
        assert (f - 5) % 17 == 0 and f >= 22
    assert frames_for(5) == 124
    assert abs(frames_for(5) / 24 - 5) < 17 / 24


def test_film_filename_keeps_unicode_and_strips_bad_chars():
    assert film_filename('Kite: The Robot?') == "Kite The Robot"
    assert film_filename("a/b\\c*d\"e<f>g|h") == "abcdefgh"
    assert film_filename("பட்டம் பறக்குது") == "பட்டம் பறக்குது"
    assert film_filename("   ") == "Untitled film"
    assert len(film_filename("x" * 400)) <= 120


def test_unique_path_never_overwrites(tmp_path: Path):
    a = unique_path(tmp_path, "My Film", ".mp4")
    assert a.name == "My Film.mp4"
    a.write_bytes(b"x")
    b = unique_path(tmp_path, "My Film", ".mp4")
    assert b.name == "My Film (2).mp4"
    b.write_bytes(b"x")
    assert unique_path(tmp_path, "My Film", ".mp4").name == "My Film (3).mp4"
    assert unique_path(tmp_path, "My Film", ".mp4", keep=a) == a
