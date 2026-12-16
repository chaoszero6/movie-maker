"""Clips -> '<Film Title>.mp4' with ffmpeg.

1. every clip is normalised (size, 24 fps, yuv420p, 48 kHz stereo; a clip without sound gets silence). A clip
   that ends on the next shot's keyframe (fl2va) loses its last frame, which the next clip opens with.
2. clips are joined: plain cuts, or a crossfade at scene changes.
3. audio: keep H3's sound, mute it, mix a music track under it, or use only the music.
4. the final encode (codec/CRF), optional title card, optional resize to 1080p / 4K.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Callable

FPS = 24
FONT_CANDIDATES = ("/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
                   "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def _run(cmd: list[str], timeout: float = 3600) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd[:6])} …\n{r.stderr[-1500:]}")


def probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames:"
                        "format=duration", "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout or "{}")
    streams = d.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {"duration": float(d.get("format", {}).get("duration", 0) or 0), "width": v.get("width"),
            "height": v.get("height"), "frames": int(v.get("nb_frames") or 0),
            "audio": any(s.get("codec_type") == "audio" for s in streams)}


def _enc(codec: str, crf: int) -> list[str]:
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    if codec == "libx265":
        return ["-c:v", "libx265", "-crf", str(crf), "-preset", "medium", "-tag:v", "hvc1"]
    return ["-c:v", "libx264", "-crf", str(crf), "-preset", "medium"]


def keep_ranges(frames: int, trim_last: bool, trim_first: int, cuts: list) -> list[tuple[int, int]]:
    """The frames of a clip that stay in the film: [(first, last)] after the trims at both ends and the cuts
    (clip frame numbers, inclusive)."""
    end = frames - 1 - (1 if trim_last and frames > 1 else 0)
    keep, s = [], max(0, trim_first if frames > trim_first else 0)
    for a, b in sorted((int(a), int(b)) for a, b in cuts):
        a, b = max(a, s), min(b, end)
        if b < a:
            continue
        if a > s:
            keep.append((s, a - 1))
        s = b + 1
    if s <= end:
        keep.append((s, end))
    return keep


def normalise(src: Path, dst: Path, size: tuple[int, int], trim_last: bool, trim_first: int = 0,
              cuts: list | None = None) -> Path:
    info = probe(src)
    w, h = size
    vf = (f"scale={w}:{h}:flags=lanczos:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p")
    if cuts:                          # stretches cut out in the review: keep the rest, picture and sound together
        keep = keep_ranges(info["frames"], trim_last, trim_first, cuts)
        if not keep:
            raise ValueError(f"nothing is left of {src.name} after the cuts")
        ain = "0:a" if info["audio"] else "1:a"
        parts = [f"[0:v]trim=start_frame={a}:end_frame={b + 1},setpts=PTS-STARTPTS[v{i}];"
                 f"[{ain}]atrim=start={a / FPS:.4f}:end={(b + 1) / FPS:.4f},asetpts=PTS-STARTPTS[a{i}]"
                 for i, (a, b) in enumerate(keep)]
        fc = (";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(keep))) +
              f"concat=n={len(keep)}:v=1:a=1[vc][ac];[vc]{vf}[v];[ac]aresample=48000,aformat=channel_layouts=stereo[a]")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src)]
        if not info["audio"]:
            cmd += ["-f", "lavfi", "-t", f"{info['duration'] + 1:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        _run(cmd + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "12",
                    "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(dst)])
        return dst
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src)]
    if not info["audio"]:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    frames = info["frames"] - 1 if trim_last and info["frames"] > 1 else info["frames"]
    frames = max(1, frames - trim_first) if trim_first and frames > trim_first else frames
    dur = frames / FPS if frames else info["duration"]
    if trim_first and info["frames"] > trim_first:      # output-side seek: frame accurate, picture and sound together
        cmd += ["-ss", f"{trim_first / FPS:.4f}"]
    cmd += ["-vf", vf, "-af", "aresample=48000,aformat=channel_layouts=stereo", "-t", f"{dur:.4f}",
            "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k",
            "-ar", "48000", "-ac", "2"]
    if not info["audio"]:
        cmd += ["-map", "0:v", "-map", "1:a", "-shortest"]
    _run(cmd + [str(dst)])
    return dst


JOIN_S = 1.5          # how much quiet sound a join needs on each side before its seam is smoothed
QUIET_DB = -32.0      # louder than this near the join (speech, a hit, music, footsteps): leave the join alone


def _quiet(path: Path, start: float, length: float) -> bool:
    """Only ambience in that stretch: at least 95 % of it under QUIET_DB."""
    from . import sound
    if length <= 0.2:
        return False
    sil = sound.silences(path, QUIET_DB, 0.1, start, length)
    return sum(b - a for a, b in sil) >= 0.95 * length


def smooth_joins(clips: list[tuple], norm: list[tuple[Path, str]], work: Path, log: Callable[[str], None]) -> list[str]:
    """At a chained join (the next clip starts by repeating this one's last frames), when both sides hold only
    ambience, fade the end of this clip's sound into the next clip's own sound of those same frames, which runs on
    into the next shot without a seam (idea from Filmworkbench, MIT). The picture and every frame count stay as they
    are. Joins with speech, music or a loud sound near them are left alone. Returns the joins smoothed."""
    done, skipped = [], []
    for i in range(len(clips) - 1):
        src_b, _, scene_b, shot_b = clips[i + 1][:4]
        tf = int(clips[i + 1][4]) if len(clips[i + 1]) > 4 else 0
        if tf < 2 or clips[i][2] != scene_b:
            continue
        if any(len(c) > 5 and c[5] for c in (clips[i], clips[i + 1])) or (len(clips[i + 1]) > 6 and not clips[i + 1][6]):
            continue                  # stretches cut from either clip, or the shot between them left out of the film
        a_path = norm[i][0]
        ia, ib = probe(a_path), probe(src_b)
        if not ia["audio"] or not ib["audio"]:
            continue
        da, fade = ia["duration"], min(0.5, tf / FPS)
        name = f"{clips[i][3]}→{shot_b}"
        if not (_quiet(a_path, max(0.0, da - JOIN_S), min(JOIN_S, da))
                and _quiet(src_b, tf / FPS, min(JOIN_S, ib["duration"] - tf / FPS))):
            skipped.append(name)
            continue
        out = work / f"{a_path.stem}-smooth.mp4"
        start_b = tf / FPS - fade
        fc = (f"[0:a]atrim=0:{da - fade:.4f},asetpts=PTS-STARTPTS[h];"
              f"[0:a]atrim={da - fade:.4f}:{da:.4f},asetpts=PTS-STARTPTS,afade=t=out:d={fade:.4f}[t];"
              f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim={start_b:.4f}:{tf / FPS:.4f},"
              f"asetpts=PTS-STARTPTS,afade=t=in:d={fade:.4f}[b];"
              f"[t][b]amix=inputs=2:normalize=0:duration=first[x];[h][x]concat=n=2:v=0:a=1[a]")
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(a_path), "-i", str(src_b), "-filter_complex", fc,
              "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
              "-ac", "2", str(out)])
        norm[i] = (out, norm[i][1])
        done.append(name)
    if done or skipped:
        log(f"smoothed the sound at {len(done)} quiet join{'s' if len(done) != 1 else ''}"
            + (f" ({', '.join(done)})" if done else "")
            + (f"; left {len(skipped)} alone (speech or a loud sound near the join)" if skipped else ""))
    return done


def title_card(title: str, size: tuple[int, int], seconds: float, dst: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    w, h = size
    img = Image.new("RGB", (w, h), "black")
    d = ImageDraw.Draw(img)
    font_path = next((f for f in FONT_CANDIDATES if Path(f).is_file()), None)
    fs = max(24, int(min(w, h) * 0.07))
    font = ImageFont.truetype(font_path, fs) if font_path else ImageFont.load_default()
    words, lines, line = title.split(), [], ""
    for word in words:
        test = (line + " " + word).strip()
        if d.textlength(test, font=font) > w * 0.85 and line:
            lines.append(line)
            line = word
        else:
            line = test
    lines.append(line)
    total = len(lines) * fs * 1.3
    y = (h - total) / 2
    for ln in lines:
        tw = d.textlength(ln, font=font)
        d.text(((w - tw) / 2, y), ln, font=font, fill="white")
        y += fs * 1.3
    png = dst.with_suffix(".png")
    img.save(png)
    _run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-f", "lavfi", "-i",
          "anullsrc=r=48000:cl=stereo", "-t", f"{seconds:.3f}", "-vf",
          f"fade=t=in:st=0:d=0.5,fade=t=out:st={max(0.0, seconds - 0.5):.3f}:d=0.5,fps={FPS},format=yuv420p",
          "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-shortest",
          str(dst)])
    return dst


def _concat(parts: list[Path], dst: Path) -> Path:
    lst = dst.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    _run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(dst)])
    return dst


def _crossfade(parts: list[Path], dst: Path, fade: float) -> Path:
    if len(parts) == 1:
        shutil.copyfile(parts[0], dst)
        return dst
    durs = [probe(p)["duration"] for p in parts]
    fade = max(0.1, min(fade, min(durs) / 2))
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for p in parts:
        cmd += ["-i", str(p)]
    fv, fa = [], []
    v, a, offset = "[0:v]", "[0:a]", 0.0
    for i in range(1, len(parts)):
        offset += durs[i - 1] - fade
        vo, ao = f"[v{i}]", f"[a{i}]"
        fv.append(f"{v}[{i}:v]xfade=transition=fade:duration={fade:.3f}:offset={offset:.3f}{vo}")
        fa.append(f"{a}[{i}:a]acrossfade=d={fade:.3f}{ao}")
        v, a = vo, ao
    cmd += ["-filter_complex", ";".join(fv + fa), "-map", v, "-map", a, "-c:v", "libx264", "-crf", "12",
            "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", str(dst)]
    _run(cmd)
    return dst


def assemble(*, clips: list[tuple[Path, bool, str, str]], render: dict, size: tuple[int, int], title: str,
             work: Path, out: Path, music: Path | None, log: Callable[[str], None]) -> tuple[Path, list[dict]]:
    """clips: [(clip, trim_last_frame, scene_id, shot_id)] in film order.
    Returns the film and its timeline: where every shot sits in the film, in seconds, and how many of its
    clip's frames it shows (for the review editor)."""
    work.mkdir(parents=True, exist_ok=True)
    log(f"assembling {len(clips)} clips at {size[0]}x{size[1]}")
    norm = []
    timeline = []
    for i, clip in enumerate(clips):
        src, trim, scene, shot = clip[:4]
        trim_first = int(clip[4]) if len(clip) > 4 else 0
        cuts = [[int(a), int(b)] for a, b in (clip[5] if len(clip) > 5 else [])]
        n = normalise(src, work / f"n{i:03d}.mp4", size, trim, trim_first, cuts)
        norm.append((n, scene))
        frames = probe(n)["frames"]
        seg = {"shot": shot, "scene": scene, "frames": frames, "duration": frames / FPS,
               "clip_frames": probe(src)["frames"], "trimmed_last": bool(trim), "trimmed_first": trim_first}
        if cuts:
            seg["cuts"] = sorted(cuts)
        timeline.append(seg)
    if render.get("smooth_joins"):
        smooth_joins(clips, norm, work, log)
    crossfade = render.get("transition") == "crossfade"
    fade = float(render.get("crossfade_s", 0.5)) if crossfade else 0.0
    t = float(render.get("title_card_s", 2.5)) if render.get("title_card") else 0.0
    last_scene = None
    for k, seg in enumerate(timeline):
        if crossfade and last_scene is not None and seg["scene"] != last_scene:
            t -= fade
        seg["start"] = round(t, 4)
        seg["end"] = round(t + seg["duration"], 4)
        t = seg["end"]
        last_scene = seg["scene"]
    if crossfade:
        groups: list[list[Path]] = []
        last_scene = None
        for p, scene in norm:
            if scene != last_scene:
                groups.append([])
                last_scene = scene
            groups[-1].append(p)
        scene_files = [_concat(g, work / f"scene{i:03d}.mp4") for i, g in enumerate(groups)]
        joined = _crossfade(scene_files, work / "joined.mp4", float(render.get("crossfade_s", 0.5)))
    else:
        joined = _concat([p for p, _ in norm], work / "joined.mp4")
    if render.get("title_card"):
        card = title_card(title, size, float(render.get("title_card_s", 2.5)), work / "title.mp4")
        joined = _concat([card, joined], work / "with_title.mp4")

    audio = render.get("audio", "keep")
    dur = probe(joined)["duration"]
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(joined)]
    maps = ["-map", "0:v"]
    afilter = None
    if audio in ("music", "music_only") and music and music.is_file():
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        vol = float(render.get("music_volume", 0.35))
        fade_out = max(0.0, dur - 2)
        if audio == "music":
            afilter = (f"[1:a]volume={vol:.3f},afade=t=out:st={fade_out:.2f}:d=2[m];"
                       f"[0:a][m]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            afilter = f"[1:a]afade=t=out:st={fade_out:.2f}:d=2,atrim=0:{dur:.3f}[aout]"
        maps += ["-map", "[aout]"]
    elif audio == "mute":
        maps += []
    else:
        maps += ["-map", "0:a?"]
    vf = []
    target = {"1080p": 1080, "4k": 2160}.get(render.get("output_resize", "none"))
    if target:
        w, h = size
        scale = target / min(w, h)
        vf = ["-vf", f"scale={int(round(w * scale / 2) * 2)}:{int(round(h * scale / 2) * 2)}:flags=lanczos"]
    if afilter:
        cmd += ["-filter_complex", afilter]
    cmd += maps + vf + _enc(render.get("codec", "libx264"), int(render.get("crf", 18)))
    cmd += (["-an"] if audio == "mute" else ["-c:a", "aac", "-b:a", "192k"])
    cmd += ["-t", f"{dur:.3f}", "-movflags", "+faststart", "-pix_fmt", "yuv420p"]
    tmp = out.with_name(out.stem + ".part.mp4")
    _run(cmd + [str(tmp)], timeout=7200)
    tmp.replace(out)
    log(f"film written: {out.name} ({dur:.1f} s)")
    return out, timeline


def extract_frame(video: Path, index: int, out: Path) -> Path:
    """Frame number `index` (0-based) as a PNG."""
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"select=eq(n\\,{int(index)})", "-vsync", "0",
          "-frames:v", "1", str(out)])
    if not out.is_file():
        raise RuntimeError(f"could not read frame {index} of {video.name}")
    return out


def extract_tail(clip: Path, n: int, out: Path) -> Path:
    """The last n frames of a clip, with their sound, as an mp4 (n=1: the last frame as a PNG, `out` gets .png).
    The next shot of a scene continues from this."""
    info = probe(clip)
    if n <= 1:
        out = out.with_suffix(".png")
        return extract_frame(clip, info["frames"] - 1, out)
    start = max(0, info["frames"] - n) / FPS
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-ss", f"{start:.4f}", "-frames:v", str(n),
           "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "aac", "-b:a", "192k"] if info["audio"] else ["-an"]
    _run(cmd + [str(out.with_suffix(".mp4"))])
    return out.with_suffix(".mp4")


def tail_hash(clip: Path, n: int) -> str:
    """A hash of the last n frames (and their sound) as decoded: the same pictures give the same hash however the
    clip was encoded, so a patch that leaves them alone does not redo the shots that continue from them."""
    info = probe(clip)
    start = max(0, info["frames"] - max(1, n)) / FPS
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.4f}", "-i", str(clip), "-map", "0:v:0"]
    cmd += ["-map", "0:a:0", "-c:a", "pcm_s16le"] if info["audio"] else []
    cmd += ["-c:v", "rawvideo", "-pix_fmt", "rgb24", "-f", "md5", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return r.stdout.strip().split("=")[-1][:16] or "none"


def clip_frame(seg: dict, f: int) -> int:
    """A frame of a shot as shown in the film → the same frame in its clip (skipping the trimmed start and the
    stretches cut out in the review)."""
    c = f + int(seg.get("trimmed_first", 0))
    for a, b in sorted(seg.get("cuts") or []):
        if a <= c:
            c += b - a + 1
    return c


def map_range(timeline: list[dict], start: float, end: float) -> list[dict]:
    """The shots and clip frames a stretch of the film covers (for review comments)."""
    import math
    out = []
    for seg in timeline:
        s, e = max(start, seg["start"]), min(end, seg["end"])
        if e > s or (start == end and seg["start"] <= start < seg["end"]):
            a = int(math.floor((s - seg["start"]) * 24 + 0.01))
            b = max(a, min(seg["frames"] - 1, int(math.ceil((max(e, s + 1 / 24) - seg["start"]) * 24 - 0.01)) - 1))
            a, b = clip_frame(seg, a), min(seg["clip_frames"] - 1, clip_frame(seg, b))
            out.append({"shot": seg["shot"], "scene": seg["scene"], "start_frame": a, "end_frame": b,
                        "clip_frames": seg["clip_frames"]})
    return out


def frame_at(video: Path, seconds: float, out: Path, width: int = 768) -> Path:
    _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, seconds):.3f}", "-i", str(video), "-frames:v", "1",
          "-vf", f"scale='min({width},iw)':-2", str(out)])
    return out


def splice(clip: Path, a: int, b: int, out: Path, segment: Path | None = None, keep: str = "both") -> Path:
    """Replace frames a..b (inclusive) of `clip` with `segment` (same length), or cut them out (segment=None).
    keep: 'both' takes the segment's picture and sound; 'video' only its picture (the clip's sound stays);
    'audio' only its sound (the clip's picture stays)."""
    info = probe(clip)
    n = info["frames"]
    w, h = info["width"], info["height"]
    has_audio = info["audio"]
    t0, t1 = a / FPS, (b + 1) / FPS
    parts_v, parts_a, fc = [], [], []
    use_seg_v = segment is not None and keep in ("both", "video")
    use_seg_a = segment is not None and keep in ("both", "audio") and has_audio
    # video
    if segment is not None and not use_seg_v:
        fc.append("[0:v]null[vout]")
    else:
        pieces = []
        if a > 0:
            pieces.append(f"[0:v]trim=start_frame=0:end_frame={a},setpts=PTS-STARTPTS[v0]")
            parts_v.append("[v0]")
        if use_seg_v:
            pieces.append(f"[1:v]scale={w}:{h}:flags=lanczos,setsar=1,trim=start_frame=0:end_frame={b - a + 1},"
                          f"setpts=PTS-STARTPTS[v1]")
            parts_v.append("[v1]")
        if b + 1 < n:
            pieces.append(f"[0:v]trim=start_frame={b + 1},setpts=PTS-STARTPTS[v2]")
            parts_v.append("[v2]")
        fc += pieces
        fc.append(f"{''.join(parts_v)}concat=n={len(parts_v)}:v=1:a=0,format=yuv420p[vout]")
    # audio
    if has_audio:
        if segment is not None and not use_seg_a:
            fc.append("[0:a]anull[aout]")
        else:
            if a > 0:
                fc.append(f"[0:a]atrim=0:{t0:.5f},asetpts=PTS-STARTPTS[a0]")
                parts_a.append("[a0]")
            if use_seg_a:
                fc.append(f"[1:a]aresample=48000,atrim=0:{t1 - t0:.5f},asetpts=PTS-STARTPTS[a1]")
                parts_a.append("[a1]")
            if b + 1 < n:
                fc.append(f"[0:a]atrim=start={t1:.5f},asetpts=PTS-STARTPTS[a2]")
                parts_a.append("[a2]")
            fc.append(f"{''.join(parts_a)}concat=n={len(parts_a)}:v=0:a=1[aout]")
    # an input stream may feed one filter only: split the clip's streams first
    uses_v = sum(1 for f in fc if f.startswith("[0:v]"))
    uses_a = sum(1 for f in fc if f.startswith("[0:a]"))
    if uses_v > 1:
        labels = [f"[s0v{i}]" for i in range(uses_v)]
        fc = [f"[0:v]split={uses_v}{''.join(labels)}"] + _relabel(fc, "[0:v]", labels)
    if uses_a > 1:
        labels = [f"[s0a{i}]" for i in range(uses_a)]
        fc = [f"[0:a]asplit={uses_a}{''.join(labels)}"] + _relabel(fc, "[0:a]", labels)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(clip)]
    if segment is not None:
        cmd += ["-i", str(segment)]
    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]"] + (["-map", "[aout]"] if has_audio else [])
    cmd += ["-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", str(FPS)]
    cmd += (["-c:a", "aac", "-b:a", "192k"] if has_audio else [])
    _run(cmd + [str(out)])
    return out


def _relabel(fc: list[str], src: str, labels: list[str]) -> list[str]:
    out, i = [], 0
    for f in fc:
        if f.startswith(src):
            f = labels[i] + f[len(src):]
            i += 1
        out.append(f)
    return out


def peaks(video: Path, per_second: int = 50) -> list[float]:
    """Audio loudness envelope for the review timeline: peak level (0..1) per 1/per_second s, mono.
    Decoded at 8 kHz so everything up to 4 kHz (voices, most effects) counts."""
    import array
    rate = 8000
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le",
                        "-"], capture_output=True, timeout=600)
    if r.returncode != 0 or not r.stdout:
        return []
    samples = array.array("h")
    samples.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    step = rate // per_second
    return [round(max(max(chunk), -min(chunk)) / 32768, 3) for chunk in
            (samples[i:i + step] for i in range(0, len(samples), step)) if len(chunk)]


def thumbnails(video: Path, folder: Path, every_s: float = 1.0, height: int = 72) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"fps=1/{every_s},scale=-2:{height}", "-q:v", "5",
          str(folder / "t%05d.jpg")])
    return sorted(p.name for p in folder.glob("t*.jpg"))
