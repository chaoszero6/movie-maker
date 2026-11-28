#!/usr/bin/env python3
"""make_thumb.py <slug> "<Tamil text>" [seconds]

Custom YouTube thumbnail (user's request, 2026-11-20: attract viewers from search results). Takes a frame from
stories/<slug>/clips/film.mp4 (the "Cover frame" time in youtube.md unless seconds are given), makes it 1080x1920
(9:16, how Shorts appear in search and the Shorts shelf), lifts colour and contrast a little, and puts the Tamil
hook in big yellow letters with a dark outline in the top quarter, clear of the face in the middle.
Output: /opt/claude-desktop/workspace/yt/<slug>_thumb.jpg, kept under YouTube's 2 MB limit.
"""
import os, re, subprocess, sys
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = "/root/temp/movie-maker"
FONT = os.path.join(ROOT, "stories/_jobs/youtube/fonts/NotoSansTamil-Bold.ttf")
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
work = os.path.join(ROOT, "stories/_jobs/youtube/work")
out = f"/opt/claude-desktop/workspace/yt/{slug}_thumb.jpg"

if len(sys.argv) > 3:
    t = float(sys.argv[3])
else:
    t = 1.0
    try:
        kit = open(os.path.join(ROOT, "stories", slug, "youtube.md"), encoding="utf-8").read()
        row = next(l for l in kit.splitlines() if l.startswith("| Cover frame"))
        m = re.search(r"(\d+):(\d{2})", row)
        if m:
            t = int(m.group(1)) * 60 + int(m.group(2))
    except (OSError, StopIteration):
        pass

frame = os.path.join(work, f"{slug}_thumbsrc.png")
subprocess.check_call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", src,
                       "-frames:v", "1", frame])
W, H = 1080, 1920
img = Image.open(frame).convert("RGB").resize((W, H), Image.LANCZOS)
img = ImageEnhance.Color(img).enhance(1.15)
img = ImageEnhance.Contrast(img).enhance(1.08)
img = img.convert("RGBA")

size = 150
def layout(sz):
    f = ImageFont.truetype(FONT, sz, layout_engine=ImageFont.Layout.RAQM)
    lines, cur = [], ""
    for w in text.split():
        cand = (cur + " " + w).strip()
        if f.getlength(cand) <= W * 0.9 or not cur:
            cur = cand
        else:
            lines.append(cur); cur = w
    lines.append(cur)
    return f, lines
font, lines = layout(size)
while (max(font.getlength(l) for l in lines) > W * 0.92 or len(lines) > 2) and size > 60:
    size -= 6
    font, lines = layout(size)

# A soft dark band behind the text so it reads on any background, then shadow, outline and fill.
band = Image.new("RGBA", (W, H), (0, 0, 0, 0))
line_h = int(size * 1.4)
top = int(H * 0.06)
ImageDraw.Draw(band).rectangle([0, top - 30, W, top + line_h * len(lines) + 30], fill=(0, 0, 0, 90))
band = band.filter(ImageFilter.GaussianBlur(30))
img = Image.alpha_composite(img, band)
shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))
ds, dt = ImageDraw.Draw(shadow), ImageDraw.Draw(txt)
stroke = max(8, size // 9)
y = top
for l in lines:
    x = (W - font.getlength(l)) / 2
    ds.text((x + 8, y + 10), l, font=font, fill=(0, 0, 0, 200), stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
    dt.text((x, y), l, font=font, fill=(255, 225, 60, 255), stroke_width=stroke, stroke_fill=(120, 20, 60, 255))
    y += line_h
img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(8)))
img = Image.alpha_composite(img, txt).convert("RGB")
q = 92
while True:
    img.save(out, "JPEG", quality=q, optimize=True)
    if os.path.getsize(out) < 1_900_000 or q <= 60:
        break
    q -= 6
try:
    os.chown(out, 1000, 1000)
except PermissionError:
    pass
print(f"{out}  (frame at {t:.1f} s, font {size}px, {' / '.join(lines)}, {os.path.getsize(out)//1024} KB)")
