#!/usr/bin/env python3
"""make_pin_media.py — Pinterest media that sends viewers to YouTube (user's request 2026-11-24).

  make_pin_media.py teaser <film.mp4> <out.mp4> [cut_seconds]
      A teaser video Pin: the first cut_seconds of the film (default: 15 s, or 40 % of a short film), then a 3 s end
      card on the frozen last frame: "முழு கதை யூடியூப்ல!" and a red "▶ YouTube-ல பாருங்க" button. 720x1280,
      under 9.5 MB (the Claude-in-Chrome upload limit is 10 MB).
  make_pin_media.py card <thumb.jpg> <out.jpg> "<Tamil title>"
      A tall 2:3 image Pin (1000x1500): the thumbnail on a blurred copy of itself, the Tamil title above and the red
      "▶ யூடியூப்ல பாருங்க" button below. Under 1 MB.
"""
import os, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, features

FONT = "/root/temp/movie-maker/channel/jobs/youtube/fonts/NotoSansTamil-Bold.ttf"
# another channel than hahakidstamil (pin_prepare.py sets PIN_CHANNEL): English words and a font with Latin letters
CHANNEL = os.environ.get("PIN_CHANNEL", "")
if CHANNEL:
    FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    CHANNEL = "".join(c for c in CHANNEL if ord(c) < 0x2500).strip()
TEXT = ({"next": "What happens next?", "full": "Watch it on YouTube!", "button": "Watch on YouTube", "name": CHANNEL} if CHANNEL else
        {"next": "அடுத்து என்ன ஆச்சு?", "full": "முழு கதை யூடியூப்ல!", "button": "யூடியூப்ல பாருங்க", "name": "ஹாஹா கிட்ஸ் தமிழ்"})
assert features.check("raqm"), "Pillow needs libraqm to shape Tamil"
RED, WHITE, YELLOW = (230, 33, 23), (255, 255, 255), (255, 225, 60)


def font(sz):
    return ImageFont.truetype(FONT, sz, layout_engine=ImageFont.Layout.RAQM)


def fit_lines(d, text, width, start):
    """Wrap text into at most 2 lines that fit width; shrink the font until they do."""
    sz = start
    while sz > 30:
        f = font(sz)
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if d.textlength(t, font=f) <= width:
                cur = t
            else:
                lines.append(cur); cur = w
        lines.append(cur)
        if len(lines) <= 2 and all(d.textlength(l, font=f) <= width for l in lines):
            return f, lines
        sz -= 6
    return font(30), [text]


def button(img, cx, cy, w, h, label):
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2], radius=h // 2, fill=RED,
                        outline=WHITE, width=6)
    tri = h * 0.42
    tx = cx - w // 2 + h * 0.45
    d.polygon([(tx, cy - tri / 2), (tx, cy + tri / 2), (tx + tri * 0.9, cy)], fill=WHITE)
    left = tx + tri * 0.9 + h * 0.3                 # text area: right of the play triangle
    right = cx + w // 2 - h * 0.35
    size = int(h * 0.42)
    while size > 24 and d.textlength(label, font=font(size)) > right - left:       # one line: shrink until it fits
        size -= 2
    f = font(size)
    lw = d.textlength(label, font=f)
    d.text((left + (right - left - lw) / 2, cy), label, font=f, fill=WHITE, anchor="lm")


def shadow_text(img, lines, f, y, width, fill):
    d = ImageDraw.Draw(img)
    st = max(5, f.size // 10)
    for l in lines:
        x = (width - d.textlength(l, font=f)) / 2
        d.text((x, y), l, font=f, fill=fill, stroke_width=st, stroke_fill=(90, 10, 40))
        y += int(f.size * 1.35)
    return y


def end_card(frame_png, out_png):
    im = Image.open(frame_png).convert("RGB").resize((720, 1280))
    im = ImageEnhance.Brightness(im.filter(ImageFilter.GaussianBlur(6))).enhance(0.55)
    d = ImageDraw.Draw(im)
    f2, l2 = fit_lines(d, TEXT["next"], 640, 60)
    y = shadow_text(im, l2, f2, 300, 720, WHITE)
    f, lines = fit_lines(d, TEXT["full"], 660, 84)
    y = shadow_text(im, lines, f, y + 30, 720, YELLOW)
    button(im, 360, y + 120, 620, 130, TEXT["button"])
    f3, l3 = fit_lines(d, TEXT["name"], 600, 46)
    shadow_text(im, l3, f3, y + 230, 720, WHITE)
    im.save(out_png)


def teaser(src, out, cut=None):
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "csv=p=0", src]).decode())
    cut = float(cut) if cut else min(15.0, max(8.0, dur * 0.4))
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as t:
        fr, card = os.path.join(t, "last.png"), os.path.join(t, "card.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{cut - 0.05:.2f}", "-i", src, "-frames:v", "1", fr],
                       check=True, stdin=subprocess.DEVNULL)
        end_card(fr, card)
        fc = (f"[0:v]trim=0:{cut},setpts=PTS-STARTPTS,scale=720:1280:force_original_aspect_ratio=decrease,"
              f"pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p[a];"
              f"[1:v]scale=720:1280,fps=24,format=yuv420p,trim=0:3,setpts=PTS-STARTPTS[b];"
              f"[a][b]concat=n=2:v=1:a=0[v];"
              f"[0:a]atrim=0:{cut},asetpts=PTS-STARTPTS,afade=t=out:st={cut - 0.8}:d=0.8,apad=pad_dur=3[au]")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-loop", "1", "-t", "3", "-i", card,
                        "-filter_complex", fc, "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-preset", "slow",
                        "-b:v", "2800k", "-maxrate", "3200k", "-bufsize", "6000k", "-c:a", "aac", "-b:a", "96k",
                        "-movflags", "+faststart", "-t", f"{cut + 3}", out], check=True, stdin=subprocess.DEVNULL)
    size = os.path.getsize(out)
    assert size < 9_500_000, f"teaser too big: {size}"
    print(f"{out}  (teaser {cut:.1f} s + 3 s end card, {size / 1e6:.1f} MB)")


def card(thumb, out, title):
    th = Image.open(thumb).convert("RGB")
    bg = th.resize((1000, 1500)).filter(ImageFilter.GaussianBlur(28))
    bg = ImageEnhance.Brightness(bg).enhance(0.6)
    w = 960
    fg = th.resize((w, int(th.height * w / th.width)))
    if fg.height > 900:
        fg = fg.resize((int(fg.width * 900 / fg.height), 900))
    bg.paste(fg, ((1000 - fg.width) // 2, 420))
    d = ImageDraw.Draw(bg)
    f, lines = fit_lines(d, title, 920, 92)
    shadow_text(bg, lines, f, 90, 1000, YELLOW)
    y = 420 + fg.height + 60
    button(bg, 500, y + 80, 780, 150, TEXT["button"])
    f3, l3 = fit_lines(d, TEXT["name"], 700, 52)
    shadow_text(bg, l3, f3, y + 190, 1000, WHITE)
    q = 90
    while True:
        bg.save(out, quality=q)
        if os.path.getsize(out) < 1_000_000 or q < 60:
            break
        q -= 8
    print(f"{out}  (2:3 card, {os.path.getsize(out) / 1e3:.0f} KB)")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "teaser":
        teaser(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
    elif mode == "card":
        card(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
