"""Assembly timeline, frame splicing and the comment → clip-frame mapping, on synthetic clips (ffmpeg only)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from moviemaker import assemble as asm
from moviemaker.config import default_render

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def clip(path: Path, frames: int, colour: str, tone: int) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=320x176:r=24",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=48000:duration={frames / 24:.4f}",
                    "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    return [clip(d / "a.mp4", 39, "red", 440), clip(d / "b.mp4", 56, "green", 660), clip(d / "c.mp4", 39, "blue", 880)]


def test_timeline_cut(clips, tmp_path):
    r = dict(default_render(), transition="cut", title_card=False, output_resize="none", audio="keep")
    out, tl = asm.assemble(clips=[(clips[0], True, "s1", "s1_01"), (clips[1], False, "s1", "s1_02"),
                                  (clips[2], False, "s2", "s2_01")], render=r, size=(320, 176), title="T",
                           work=tmp_path / "w", out=tmp_path / "T.mp4", music=None, log=lambda m: None)
    assert [s["shot"] for s in tl] == ["s1_01", "s1_02", "s2_01"]
    assert tl[0]["frames"] == 38 and tl[0]["clip_frames"] == 39       # fl2va join drops the duplicate frame
    assert tl[1]["start"] == pytest.approx(38 / 24, abs=1e-3)
    assert tl[-1]["end"] == pytest.approx((38 + 56 + 39) / 24, abs=1e-3)
    assert asm.probe(out)["frames"] == 38 + 56 + 39


def test_timeline_crossfade_and_title(clips, tmp_path):
    r = dict(default_render(), transition="crossfade", crossfade_s=0.5, title_card=True, title_card_s=2.0,
             output_resize="none", audio="keep")
    out, tl = asm.assemble(clips=[(clips[0], False, "s1", "a"), (clips[2], False, "s2", "b")], render=r,
                           size=(320, 176), title="T", work=tmp_path / "w", out=tmp_path / "T.mp4", music=None,
                           log=lambda m: None)
    assert tl[0]["start"] == pytest.approx(2.0, abs=1e-3)
    assert tl[1]["start"] == pytest.approx(2.0 + 39 / 24 - 0.5, abs=1e-3)
    assert asm.probe(out)["frames"] == pytest.approx(tl[1]["end"] * 24, abs=1)


def test_splice_trim_and_patch(clips, tmp_path):
    src = clips[1]                                  # 56 frames
    trimmed = asm.splice(src, 10, 19, tmp_path / "trim.mp4", segment=None)
    assert asm.probe(trimmed)["frames"] == 46
    seg = clip(tmp_path / "seg.mp4", 22, "white", 300)
    for keep in ("both", "video", "audio"):
        out = asm.splice(src, 20, 41, tmp_path / f"patch-{keep}.mp4", segment=seg, keep=keep)
        info = asm.probe(out)
        assert info["frames"] == 56 and info["audio"]
        # frame 30 is white only when the picture was taken from the segment
        px = tmp_path / f"f-{keep}.png"
        asm.extract_frame(out, 30, px)
        from PIL import Image
        r, g, b = Image.open(px).convert("RGB").getpixel((10, 10))
        assert (r > 200 and g > 200 and b > 200) == (keep != "audio")
        asm.extract_frame(out, 5, px)
        assert Image.open(px).convert("RGB").getpixel((10, 10))[1] > 100   # untouched frames stay green


def test_peaks_and_thumbs(clips, tmp_path):
    p = asm.peaks(clips[0], 50)
    assert 70 <= len(p) <= 90 and max(p) > 0.1
    th = asm.thumbnails(clips[1], tmp_path / "t", 1.0, 40)
    assert len(th) >= 2


def test_comment_range_maps_to_clip_frames():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from server.app import _map_range
    tl = [{"shot": "a", "scene": "s1", "start": 0.0, "end": 38 / 24, "frames": 38, "clip_frames": 39},
          {"shot": "b", "scene": "s1", "start": 38 / 24, "end": 94 / 24, "frames": 56, "clip_frames": 56}]
    m = _map_range(tl, 1.0, 2.0)
    assert [x["shot"] for x in m] == ["a", "b"]
    assert m[0]["start_frame"] == 24 and m[0]["end_frame"] == 37
    assert m[1]["start_frame"] == 0 and m[1]["end_frame"] == 9
    single = _map_range(tl, 2.0, 2.0)
    assert len(single) == 1 and single[0]["shot"] == "b"
