#!/usr/bin/env python3
"""check_hook.py stories/<slug> : check the first three seconds of a planned film (user's request, 2026-11-27).

Why: on Instagram the Reels that kept being shown (15K-73K views) put the magic and a big face on screen inside
the first 1.5 s and changed the picture early. The weak ones (2K-6K) opened on a wide or unchanging shot, or held
one framing for almost 3 s so the surprise only landed at the 3-second mark. Three of them also had empty boxes in
the burned-in title, because the title font cannot draw emoji.

The opening this checks for, in clip 1 of movie.json:
  [Shot 1]  silent, at most 1.5 s: the magic or the big funny action is already happening on frame 0
  [Shot 2]  starts by 00:01.500: a close-up of a face with the first spoken line (a line of any length: the top
            Reels open with lines of 2-3 s, and a line is never trimmed)
and in youtube.md a `Title overlay:` line of 2-4 words using only Tamil letters, digits and ! ? . , - (no emoji,
no English letters).

Prints `[ok] hook: ...` and exits 0, or one `[hook] ...` line per problem and exits 1. It reads only; it never
changes a file. Run from the project root.
"""
import json, re, sys
from pathlib import Path

story = Path(sys.argv[1])
problems = []


def speech_seconds(line):
    """CLAUDE.md timing rule: Tamil syllables / 5.5, +2 per English word, +0.3 s per ! ? ..."""
    syl = 0
    for i, c in enumerate(line):
        if "அ" <= c <= "ஔ":
            syl += 1
        elif "க" <= c <= "ஹ" and not (i + 1 < len(line) and line[i + 1] == "்"):
            syl += 1
    syl += 2 * len(re.findall(r"[A-Za-z]+", line))
    return syl / 5.5 + 0.3 * len(re.findall(r"\.\.\.|[!?]", line))


clip = json.loads((story / "movie.json").read_text(encoding="utf-8"))["clips"][0]
body = clip["prompt"].split("detailed_description:", 1)[1].split("overall_soundscape:", 1)[0]
shots = re.split(r"\[Shot \d+\]", body)[1:]
cut = None
if len(shots) < 2:
    problems.append("clip 1 has only one shot: start with a silent action shot of about 1 s, then cut to a "
                    "close-up for the first line")
else:
    m = re.match(r"\s*At (\d\d):(\d\d\.\d+)", shots[1])
    cut = int(m.group(1)) * 60 + float(m.group(2)) if m else None
    if cut is None or cut > 1.5 + 1e-6:
        problems.append(f"clip 1's first cut is at {cut} s: [Shot 2] must start by 00:01.500 (make the first "
                        "shot of the first beat one silent action beat: tl=[[\"A\"], [0], ...])")
    if "<d>" in shots[0]:
        problems.append("clip 1 [Shot 1] has a spoken line: keep it silent (about 1 s of the magic already "
                        "happening) and put the first line in [Shot 2]")
    if "<d>" not in shots[1]:
        problems.append("clip 1 [Shot 2] has no spoken line: the first line must be spoken in [Shot 2]")
    if "close-up" not in shots[1].lower():
        problems.append("clip 1 [Shot 2] is not a close-up: frame it as a close-up of the speaker's face")
wide = re.compile(r"(?:(?:extreme|very|medium)[- ])?wide(?:-angle)? shot|establishing shot|long shot|aerial shot"
                  r"|bird's-eye", re.I)
if shots and wide.search(shots[0]):
    problems.append(f"clip 1 [Shot 1] is a wide or establishing shot ('{wide.search(shots[0]).group(0)}'): open "
                    "close on the magic, filling the frame")
lines = clip.get("dialogue") or []
first = lines[0]["line"] if lines else ""
secs = speech_seconds(first) if first else 0
if not first:
    problems.append("clip 1 has no spoken line")

kit = (story / "youtube.md").read_text(encoding="utf-8") if (story / "youtube.md").exists() else ""
m = re.search(r"^Title overlay:[ \t]*(.*)$", kit, re.M)
title = m.group(1).replace("`", "").strip() if m else ""
if not title:
    problems.append("youtube.md has no `Title overlay: <text>` line")
else:
    bad = sorted({c for c in title if not ("஀" <= c <= "௿" or c in "‌‍"
                                           or (" " <= c <= "~" and not c.isalpha() and c not in "$&@`"))})
    if bad:
        problems.append(f"Title overlay has characters the title font cannot draw ({' '.join(bad)}): use Tamil "
                        "letters, digits and ! ? . , - only (no emoji, no English letters)")
    if not 2 <= len(title.split()) <= 4:
        problems.append(f"Title overlay has {len(title.split())} words ('{title}'): use 2-4 words")

if problems:
    for p in problems:
        print("[hook]", p)
    sys.exit(1)
print(f"[ok] hook: first cut {cut:.2f} s, first line {secs:.1f} s ends about {cut + secs:.1f} s, "
      f"title overlay '{title}'")
