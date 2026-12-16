#!/usr/bin/env python3
"""make_thumb_wide.py <slug> "<Tamil text>" [seconds]  (16:9 1280x720 variant of make_thumb.py, for regular videos)


Custom YouTube thumbnail (user's request, 2026-11-20: attract viewers from search results). Takes a frame from
stories/<slug>/clips/film.mp4 (the "Cover frame" time in youtube.md unless seconds are given), makes it 1080x1920
(9:16, how Shorts appear in search and the Shorts shelf), lifts colour and contrast a little, and puts the Tamil
hook in big yellow letters with a dark outline in the top quarter, clear of the face in the middle.
Output: /opt/claude-desktop/workspace/yt/<slug>_thumb.jpg, kept under YouTube's 2 MB limit.
"""
import os, re, subprocess, sys
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

CODE = "/root/temp/movie-maker/channel"
DATA = os.environ.get("CHANNEL_DATA") or "/root/temp/movie-maker/data/channel"
FONT = os.path.join(CODE, "jobs/youtube/fonts/NotoSansTamil-Bold.ttf")
slug, text = sys.argv[1], sys.argv[2]
src = os.path.join(DATA, "stories", slug, "clips", "film.mp4")
if not os.path.isfile(src):
    src = f"/opt/claude-desktop/workspace/yt/{slug}.mp4"
work = os.path.join(DATA, "youtube/work")
out = f"/opt/claude-desktop/workspace/yt/{slug}_thumb.jpg"

if len(sys.argv) > 3:
    t = float(sys.argv[3])
else:
    t = 1.0
    try:
        kit = open(os.path.join(DATA, "stories", slug, "youtube.md"), encoding="utf-8").read()
        row = next(l for l in kit.splitlines() if l.startswith("| Cover frame"))
        m = re.search(r"(\d+):(\d{2})", row)
        if m:
            t = int(m.group(1)) * 60 + int(m.group(2))
    except (OSError, StopIteration):
        pass

frame = os.path.join(work, f"{slug}_thumbsrc.png")
subprocess.check_call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", src,
                       "-frames:v", "1", frame])
W, H = 1280, 720
img = Image.open(frame).convert("RGB").resize((W, H), Image.LANCZOS)
img = ImageEnhance.Color(img).enhance(1.15)
img = ImageEnhance.Contrast(img).enhance(1.08)
img = img.convert("RGBA")

size = 120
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
top = int(H * 0.05)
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
