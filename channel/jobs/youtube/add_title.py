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

CODE = "/root/temp/movie-maker/channel"
DATA = os.environ.get("CHANNEL_DATA") or "/root/temp/movie-maker/data/channel"
FONT = os.path.join(CODE, "jobs/youtube/fonts/NotoSansTamil-Bold.ttf")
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

# Logo and title settings come from the dashboard (Channel > Settings > Logo and title; channel/settings.py). The defaults are the
# values this script always had, so without settings the output is the same. BRANDING_JSON overrides them (the preview uses it).
sys.path.insert(0, os.path.dirname(CODE))
try:
    from channel import settings as _cs
    _br = _cs.get("branding") or {}
except Exception:                                           # noqa: BLE001  a broken settings file must never stop a post
    _br = {}
if os.environ.get("BRANDING_JSON"):
    _br = {**_br, **json.loads(os.environ["BRANDING_JSON"])}
B = {"logo": True, "logo_pos": "top-right", "logo_scale": 0.15, "logo_opacity": 0.85, "logo_from_s": 2.6, "title": "kit",
     "title_secs": 2.6, "title_size": 1.0, "title_pos": "top", **_br}
if B["title"] == "off":
    text = ""
src = os.path.join(DATA, "stories", slug, "clips", "film.mp4")
out = sys.argv[3] if len(sys.argv) > 3 else f"/opt/claude-desktop/workspace/yt/{slug}.mp4"
work = os.path.join(DATA, "youtube/work")
os.makedirs(work, exist_ok=True)

probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                            "stream=width,height", "-of", "json", src]))
W, H = probe["streams"][0]["width"], probe["streams"][0]["height"]

# Wrap on spaces so each line fits 84% of the width; shrink the font if a single word is still too wide.
size = int(W * 0.095 * float(B["title_size"]))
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
y = int(H * float(os.environ.get("TITLE_Y", {"top": "0.075", "center": "0.42", "bottom": "0.72"}.get(B["title_pos"], "0.075"))))  # top of the text block, as a fraction of height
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

# Channel logo watermark (user's request, 2026-12-05): the round logo in the top-right corner, below the app's top
# bar and above the Shorts/Reels buttons, at 85 % opacity. It fades in at 2.6 s, as the title fades out, because the
# title is as wide as the frame; then it stays to the end. LOGO=0 turns it off.
sys.path.insert(0, os.path.join(CODE, "jobs/youtube"))
from brand.logo import badge
# Only films rendered from 6 Dec 2026 on get it (user, 2026-12-05: "Don't add logo in existing videos"); LOGO=1 forces it.
import datetime
if os.environ.get("LOGO") in ("0", "1"):
    logo_on = os.environ["LOGO"] == "1"
else:
    logo_on = bool(B["logo"]) and datetime.datetime.fromtimestamp(os.path.getmtime(src)) >= datetime.datetime(2026, 12, 6)
ls = int(W * float(B["logo_scale"]))
logo_png = os.path.join(work, f"{slug}_logo.png")
badge(ls, float(B["logo_opacity"])).save(logo_png)
lx = W - ls - int(W * 0.04) if B["logo_pos"].endswith("right") else int(W * 0.04)
ly = int(H * 0.115) if B["logo_pos"].startswith("top") else H - ls - int(H * 0.20)
secs = float(B["title_secs"])

# Pop in over 0.15 s, hold, fade out at 2.3-2.6 s; re-encode video at high quality, copy the audio.
flt = (f"[1:v]format=rgba,fade=t=in:st=0:d=0.15:alpha=1,fade=t=out:st={secs - 0.3:g}:d=0.3:alpha=1[t];"
       "[0:v][t]overlay=0:0:eof_action=pass:format=auto" + ("[v0];" if logo_on else "[v]"))
logo_in = []
if logo_on:
    flt += f"[2:v]format=rgba,fade=t=in:st={float(B['logo_from_s']):g}:d=0.4:alpha=1[l];[v0][l]overlay={lx}:{ly}:shortest=1:format=auto[v]"
    logo_in = ["-loop", "1", "-i", logo_png]
preview = os.environ.get("PREVIEW_DIR")                      # preview: only the first 5 s, a quick encode, then still frames
subprocess.check_call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + (["-t", "5"] if preview else []) + ["-i", src,
                       "-loop", "1", "-t", f"{secs:g}", "-i", png] + logo_in + ["-filter_complex", flt, "-map", "[v]"] + ([] if preview else ["-map", "0:a?"]) +
                      (["-t", "5", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p", out] if preview else
                       ["-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out]))
if preview:
    for t in os.environ.get("PREVIEW_FRAMES", "1.0,3.5").split(","):
        subprocess.check_call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", t, "-i", out, "-frames:v", "1",
                               os.path.join(preview, f"{slug}_{t}.png")])
else:
    try:
        os.chown(out, 1000, 1000)
    except PermissionError:
        pass
print(f"{out}  ({W}x{H}, font {size}px, {len(lines)} line(s): {' / '.join(lines)})")
