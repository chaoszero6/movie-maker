#!/usr/bin/env python3
"""Syllable/duration calculator for பொய் சொல்லாத பூ (CLAUDE.md timing rule)."""
import re
import unicodedata

FPS = 24
MIN, MAX = 90, 379

LINES = {
    1: [
        ("S4", "ஐயோ! நான் தான் தேங்காயை சாப்பிட்டேன்!"),
        ("S1", "ஏன் ஆச்சி?"),
        ("S3", "அம்மு! அது சாமி பூ. மணக்கிறவன் பொய் சொல்ல மாட்டான்."),
    ],
    2: [
        ("S4", "தேங்காய் எல்லாம் எங்க? நீ தான் இங்க இருந்தே!"),
        ("S2", "நான் எடுக்கல!"),
        ("S1", "பூவை மணக்கட்டும்!"),
    ],
    3: [
        ("S1", "மொட்டை! தேங்காயைத் திருடினது நீ தானே!"),
        ("S2", "அவன் கையில தேங்காய்!"),
        ("S3", "அம்மு! மணி அடிக்கப் போகுது!"),
    ],
    4: [
        ("S1", "மொட்டை! பூவைக் கொடு!"),
        ("S2", "ஐயோ! அவன் காதுல பூ!"),
        ("S3", "மணி அடிச்சா பூ வாடும்!"),
    ],
    5: [
        ("S5", "நான் தான் தேங்காயை எடுத்தேன்!"),
        ("S4", "முத்து! நான் தப்பா நினைச்சேன்!"),
        ("S5", "ஆனா அது ரொம்ப பழசு!"),
    ],
    6: [
        ("S3", "உண்மையை அன்பா சொல்லு."),
        ("S1", "முத்து, நான் உன்னை நம்பல. மன்னிச்சிடு."),
        ("S2", "பரவால்ல அம்மு!"),
        ("S5", "இந்தத் தேங்காய் புதுசு!"),
    ],
}

BEATS = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 2}


def syllables(text: str) -> int:
    n = 0
    i = 0
    while i < len(text):
        ch = text[i]
        o = ord(ch)
        if 0x0B85 <= o <= 0x0B94:          # independent vowel
            n += 1
        elif 0x0B95 <= o <= 0x0BB9:        # consonant, unless followed by pulli
            if i + 1 >= len(text) or text[i + 1] != "\u0BCD":
                n += 1
        i += 1
    # English words count 2 syllables each
    n += 2 * len(re.findall(r"[A-Za-z]+", text))
    return n


def speech(text: str) -> float:
    s = syllables(text) / 5.5
    s += 0.3 * len(re.findall(r"!|\?|\.\.\.", text))
    return s


def snap(seconds: float) -> tuple[int, float]:
    f = 5
    while f < seconds * FPS:
        f += 17
    f = max(f, MIN)
    f = min(f, MAX)
    if (f - 5) % 17:
        raise ValueError
    return f, f / FPS


def main() -> None:
    total = 0
    for idx, lines in LINES.items():
        parts = [speech(t) for _, t in lines]
        speech_total = sum(parts)
        between = 0.3 * (len(lines) - 1)
        dur = speech_total + between + 1.0 * BEATS[idx] + 0.5
        frames, secs = snap(dur)
        total += frames
        print(f"clip {idx}: {len(lines)} lines, speech {speech_total:.2f}s + "
              f"gaps {between:.1f} + beats {BEATS[idx]} + buffer .5 = {dur:.2f}s "
              f"-> {frames}f / {secs:.2f}s")
        for (spk, text), p in zip(lines, parts):
            print(f"   {spk}: {p:4.2f}s  ({syllables(text):2d} syl) {text}")
    print(f"TOTAL {total}f = {total / FPS:.2f}s, plus stitch drops {len(LINES)-1} frames")


if __name__ == "__main__":
    main()
