"""Subtitles (.srt) next to the film: the planned lines (the exact words H3 was asked to say, re-voiced text where a
shot was re-voiced) placed where speech is heard in each shot, plus narration lines at their place on the timeline.
No transcription is needed, so it works for every language the film speaks."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from . import sound
from .dialogue import lines

MAX_CHARS = 84          # two lines of about 42 characters
MIN_CUE_S = 1.0


def _chunks(text: str) -> list[str]:
    """A long line in pieces of at most MAX_CHARS, split at sentence ends, then at spaces."""
    text = " ".join(text.split())
    if len(text) <= MAX_CHARS:
        return [text]
    out, cur = [], ""
    for part in re.split(r"(?<=[.!?…।])\s+", text):
        for word in part.split(" "):
            if cur and len(cur) + 1 + len(word) > MAX_CHARS:
                out.append(cur)
                cur = word
            else:
                cur = f"{cur} {word}".strip()
        if len(cur) > MAX_CHARS * 0.6:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


def _wrap(text: str) -> str:
    """At most two lines, broken at the space nearest the middle."""
    if len(text) <= 42:
        return text
    mid = len(text) // 2
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    if not spaces:
        return text
    i = min(spaces, key=lambda x: abs(x - mid))
    return text[:i] + "\n" + text[i + 1:]


def cues(data: dict, plan, pdir: Path, film: Path, timeline: list[dict]) -> list[tuple[float, float, str]]:
    """[(start, end, text)] on the film's timeline."""
    out: list[tuple[float, float, str]] = []
    assets = data.get("sound_assets") or {}
    spec = sound.effective(data)
    revoiced = {r["shot"]: r.get("text") or "" for r in spec.get("revoice") or []}
    shown = spec["video"]["mode"] in ("full", "dialogue")
    with tempfile.TemporaryDirectory() as tmp:
        for seg in timeline:
            try:
                _, shot = plan.shot(seg["shot"])
            except KeyError:
                continue
            said = [w for _, w in lines(plan, shot)]
            if revoiced.get(shot.id):
                said = [revoiced[shot.id]]
            if not said or not shown:
                continue
            stem = (assets.get(f"stem:{shot.id}") or {}).get("file")
            if stem and (pdir / stem).is_file() and not seg.get("cuts"):     # a cut shot: time it on the film
                src, off = pdir / stem, int(seg.get("trimmed_first") or 0) / 24
                a, b = sound.speech_span(sound.extract_audio(src, Path(tmp) / f"{shot.id}.wav", off,
                                                             float(seg["duration"])))
            else:
                a, b = sound.speech_span(sound.extract_audio(film, Path(tmp) / f"{shot.id}.wav", float(seg["start"]),
                                                             float(seg["duration"])))
            a, b = seg["start"] + a, seg["start"] + max(b, a + MIN_CUE_S)
            pieces = [c for w in said for c in _chunks(w)]
            weights = [max(1, len(c)) for c in pieces]
            total, t = sum(weights), a
            for c, wt in zip(pieces, weights):
                d = max(MIN_CUE_S, (b - a) * wt / total)
                out.append((round(t, 3), round(min(t + d, seg["end"]), 3), c))
                t += d
    for n in spec.get("narration") or []:
        text = (n.get("text") or "").strip()
        start = sound.start_of(n, timeline)
        if not text or start is None:
            continue
        f = (assets.get(f"narration:{n.get('id')}") or {}).get("file") or n.get("file")
        length = sound.duration(pdir / f) if f and (pdir / f).is_file() else 0.4 * len(text.split())
        pieces = _chunks(text)
        for i, c in enumerate(pieces):
            out.append((round(start + length * i / len(pieces), 3), round(start + length * (i + 1) / len(pieces), 3), c))
    return sorted(out)


def _ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(items: list[tuple[float, float, str]]) -> str:
    blocks = []
    for i, (a, b, text) in enumerate(items, 1):
        blocks.append(f"{i}\n{_ts(a)} --> {_ts(max(b, a + 0.3))}\n{_wrap(text)}\n")
    return "\n".join(blocks)


def write(data: dict, plan, pdir: Path, film: Path, timeline: list[dict]) -> Path | None:
    """`<film>.srt` next to the film; None when nobody speaks."""
    items = cues(data, plan, pdir, film, timeline)
    if not items:
        return None
    out = film.with_suffix(".srt")
    out.write_text(srt(items), encoding="utf-8")
    return out
