"""Spoken lines in a shot's video_prompt: who says what, and how long it takes.

The planner writes dialogue as the speaker's name, how they say it, then the words in double quotes
(prompts/shot_prompt_guide.md). A line belongs to the last character named before it; a line with no name before
it belongs to whoever spoke or was named last. Quoted nicknames that are part of a character's name
(Marco "Brakes" Delgado) are not lines.

H3 speaks at a fixed pace and does not stretch a line to fill its clip (idea from Filmworkbench, MIT): a shot needs
about lead + words × rate + a beat per change of speaker + a tail, and much more than that is dead air.
"""
from __future__ import annotations

import re

from .schema import Plan, Shot

QUOTE_RE = re.compile(r'"([^"\n]{1,600})"|“([^”\n]{1,600})”')
DEFAULT_RATE = 0.28          # seconds per spoken word (Filmworkbench measured ~0.28 s in German; English is close)
LEAD_S = 0.5                 # before the first line of a shot
TURN_S = 1.2                 # each change of speaker
TAIL_S = 1.0                 # after the last line
DEAD_AIR_S = 4.0             # a talking shot this much longer than its speech stands still
GROUP = "*"                  # a line said by several people at once
CHORUS_RE = re.compile(r"\b(together|in unison|in chorus|all at once|everyone|all four|all three|both of them)\b", re.I)


def _names(plan: Plan) -> list[tuple[str, re.Pattern]]:
    """(character id, pattern) for every way a character is named: full name, first name, nickname, id."""
    out = []
    for c in plan.characters:
        forms = {c.name.strip(), c.id.replace("_", " ")}
        plain = re.sub(r'["“”]', "", c.name)
        forms.add(" ".join(plain.split()))
        words = [w for w in re.split(r"[\s\"“”]+", c.name) if len(w) >= 3]
        forms.update(words)
        forms = {f for f in forms if f and len(f) >= 2}
        alt = "|".join(sorted((re.escape(f) for f in forms), key=len, reverse=True))
        out.append((c.id, re.compile(rf"(?<![\w])(?:{alt})(?![\w])", re.I)))
    return out


def _nicknames(plan: Plan) -> set[str]:
    return {m.group(1).strip().lower() for c in plan.characters for m in re.finditer(r'["“]([^"”]+)["”]', c.name)}


def _subject(before: str, names: list[tuple[str, re.Pattern]]) -> str | None:
    """Who says the line that follows `before`: the first character named in the last sentence that names anyone
    ('Minnu hugs Chittu and whispers: "…"' is Minnu's line; 'Lakshmi hugs Arjun. Then she says: "…"' is Lakshmi's)."""
    for sentence in reversed([s for s in re.split(r"(?<=[.!?;])\s+", before) if s.strip()]):
        best, at = None, len(sentence) + 1
        for cid, pat in names:
            hit = pat.search(sentence)
            if hit and hit.start() < at:
                best, at = cid, hit.start()
        if best:
            named = sum(1 for _, pat in names if pat.search(sentence))
            return GROUP if named > 1 and CHORUS_RE.search(sentence) else best
    return None


def lines(plan: Plan, shot: Shot) -> list[tuple[str | None, str]]:
    """[(character id, GROUP for several at once, or None, words)] in the order they are said."""
    text = shot.video_prompt or ""
    names = [(cid, pat) for cid, pat in _names(plan) if cid in shot.characters] or _names(plan)
    nick = _nicknames(plan)
    out: list[tuple[str | None, str]] = []
    pos = 0
    last: str | None = None
    for m in QUOTE_RE.finditer(text):
        words = (m.group(1) or m.group(2) or "").strip()
        before = text[pos:m.start()]
        pos = m.end()
        if not words or words.lower() in nick:
            continue
        speaker = _subject(before, names) or last
        out.append((speaker, words))
        last = speaker
    return out


def speakers(plan: Plan, shot: Shot) -> list[str]:
    """Characters who speak in the shot, in the order they first speak."""
    return list(dict.fromkeys(cid for cid, _ in lines(plan, shot) if cid and cid != GROUP))


def sole_speaker(plan: Plan, shot: Shot) -> str | None:
    """The one character who speaks in the shot, when nobody else does (no group lines, no unknown speaker):
    the only kind of shot a clean voice sample can be cut from."""
    ls = lines(plan, shot)
    who = {cid for cid, _ in ls}
    return next(iter(who)) if len(who) == 1 and None not in who and GROUP not in who else None


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", text) if re.search(r"\w", w)])


def speech_seconds(plan: Plan, shot: Shot, rate: float = DEFAULT_RATE) -> float:
    """Seconds the shot needs for its lines (0 when nobody speaks)."""
    ls = lines(plan, shot)
    if not ls:
        return 0.0
    words = sum(word_count(w) for _, w in ls)
    turns = sum(1 for a, b in zip(ls, ls[1:]) if a[0] != b[0])
    return round(LEAD_S + words * float(rate) + turns * TURN_S + TAIL_S, 2)


def speech_problems(plan: Plan, render: dict) -> tuple[list[str], list[str]]:
    """(problems, warnings). Only when the project has `speech_rate_s_per_word` (older projects: none).
    A problem: the lines need more time than the shot has (H3 would cut them). A warning: a talking shot much
    longer than its speech (people stand still after the line)."""
    if not render.get("speech_rate_s_per_word"):
        return [], []
    rate = float(render["speech_rate_s_per_word"])
    problems, warnings = [], []
    for sc in plan.scenes:          # duration_s never counts the frames a chained shot repeats from the clip before
        for sh in sc.shots:
            need = speech_seconds(plan, sh, rate)
            if not need:
                continue
            if need > sh.duration_s + 0.5:
                problems.append(f"shot {sh.id}: its lines need about {need:.1f} s to be spoken "
                                f"({rate:g} s a word, {TURN_S:g} s per change of speaker) but the shot lasts "
                                f"{sh.duration_s:g} s: make it longer or move some lines to the next shot")
            elif sh.duration_s > need + DEAD_AIR_S:
                warnings.append(f"{sh.id}: about {sh.duration_s - need:.0f} s without speech after the lines "
                                f"(people may stand still): shorten it or give them an action")
    return problems, warnings
