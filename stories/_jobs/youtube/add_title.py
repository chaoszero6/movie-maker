#!/usr/bin/env python3
"""add_title.py <slug> "<Tamil hook>" [out.mp4]

Burns a big Tamil title on the first 2.6 s of stories/<slug>/clips/film.mp4 for YouTube Shorts (user's request,
2026-11-20: the analytics showed 41% of viewers swiping away, and a readable hook in the first second helps them
stay). The text sits in the upper third, clear of the Shorts buttons at the right edge and the caption area at the
bottom. Default output: /opt/claude-desktop/workspace/yt/<slug>.mp4 (the claude-desktop container sees it as
/home/agent/workspace/yt/<slug>.mp4). The original film.mp4 is never changed.
"""
import json, os, re, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

ROOT = "/root/temp/movie-maker"
FONT = os.path.join(ROOT, "stories/_jobs/youtube/fonts/NotoSansTamil-Bold.ttf")
assert features.check("raqm"), "Pillow needs libraqm to shape Tamil"

slug, text = sys.argv[1], sys.argv[2]
# The title font (NotoSansTamil-Bold) has Tamil letters, digits and ASCII punctuation only: no emoji, no symbols and
# no English letters. Anything else is drawn as an empty box (seen on three Reels, 24-27 Nov 2026), so every
# character the font cannot draw is dropped before the text is laid out.
def drawable(s):
    s = "".join(c for c in s if "\u0b80" <= c <= "\u0bff" or c in "\u200c\u200d"
                or (" " <= c <= "~" and not c.isalpha() and c not in "$&@`"))
    s = re.sub("[\u200c\u200d]+(?![\u0b80-\u0bff])|(?<![\u0b80-\u0bff])[\u200c\u200d]+", "", s)
    return " ".join(s.split())
text = drawable(text)
src = os.path.join(ROOT, "stories", slug, "clips", "film.mp4")
out = sys.argv[3] if len(sys.argv) > 3 else f"/opt/claude-desktop/workspace/yt/{slug}.mp4"
work = os.path.join(ROOT, "stories/_jobs/youtube/work")
os.makedirs(work, exist_ok=True)

probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                            "stream=width,height", "-of", "json", src]))
W, H = probe["streams"][0]["width"], probe["streams"][0]["height"]

# Wrap on spaces so each line fits 84% of the width; shrink the font if a single word is still too wide.
size = int(W * 0.095)
def lines_for(sz):
    f = ImageFont.truetype(FONT, sz, layout_engine=ImageFont.Layout.RAQM)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if f.getlength(t) <= W * 0.92 or not cur:
            cur = t
        else:
            lines.append(cur); cur = w
    lines.append(cur)
    return f, lines
font, lines = lines_for(size)
while (max(font.getlength(l) for l in lines) > W * 0.94 or len(lines) > 2) and size > 30:
    size -= 4
    font, lines = lines_for(size)

img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
d, ds = ImageDraw.Draw(img), ImageDraw.Draw(shadow)
line_h = int(size * 1.45)
y = int(H * float(os.environ.get("TITLE_Y", "0.075")))  # top of the text block, as a fraction of height
stroke = max(6, size // 9)
for l in lines:
    x = (W - font.getlength(l)) / 2
    ds.text((x + 6, y + 8), l, font=font, fill=(0, 0, 0, 170), stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
    d.text((x, y), l, font=font, fill=(255, 225, 60, 255), stroke_width=stroke, stroke_fill=(120, 20, 60, 255))
    y += line_h
shadow = shadow.filter(ImageFilter.GaussianBlur(6))
card = Image.alpha_composite(shadow, img)
png = os.path.join(work, f"{slug}_title.png")
card.save(png)

# Pop in over 0.15 s, hold, fade out at 2.3-2.6 s; re-encode video at high quality, copy the audio.
flt = ("[1:v]format=rgba,fade=t=in:st=0:d=0.15:alpha=1,fade=t=out:st=2.3:d=0.3:alpha=1[t];"
       "[0:v][t]overlay=0:0:eof_action=pass:format=auto[v]")
subprocess.check_call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                       "-loop", "1", "-t", "2.6", "-i", png, "-filter_complex", flt, "-map", "[v]", "-map", "0:a?",
                       "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "copy",
                       "-movflags", "+faststart", out])
try:
    os.chown(out, 1000, 1000)
except PermissionError:
    pass
print(f"{out}  ({W}x{H}, font {size}px, {len(lines)} line(s): {' / '.join(lines)})")
