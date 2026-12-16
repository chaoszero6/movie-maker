#!/usr/bin/env python3
"""pin_prepare.py <slug> <youtube id> <short|long|ytimage>

Prepares one Pinterest Pin whose job is to send viewers to the YouTube video (user's request 2026-11-24):
  - media: a Short becomes a teaser video (first ~15 s + a 3 s "முழு கதை யூடியூப்ல!" end card); a long video, or a
    video without local files, becomes a tall 2:3 image card with the Tamil title and a red "▶ யூடியூப்ல பாருங்க"
    button (make_pin_media.py);
  - text, from the live YouTube title and description (so the SEO keywords carry over):
    title "<title> | Full Story on YouTube" (<= 100), description opening with the call to watch on YouTube and the
    link, then the story text and up to 5 hashtags (<= 495 characters);
  - link: the YouTube video.
Writes /opt/claude-desktop/workspace/ytmeta/pin_<slug>_{title,desc}.txt and the media under workspace/pin/, and prints
one TSV row: slug, type, media file, link (container paths). Exit 1 when the video is not public on YouTube.
"""
import json, os, re, subprocess, sys, time, urllib.request

W = "/opt/claude-desktop/workspace"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
from channel import paths as CH, settings          # noqa: E402  the channel is chosen with CHANNEL_DATA
MAIN = CH.is_main()                                # hahakidstamil pins in Tamil, every other channel in English
if not MAIN:
    os.environ["PIN_CHANNEL"] = str(settings.get("posting.name") or CH.data().name)
slug, vid, kind = sys.argv[1:4]
os.makedirs(f"{W}/pin", exist_ok=True)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    return urllib.request.urlopen(req, timeout=30).read()


d = {}
for attempt in range(6):          # a just-published video can take a minute to show as public
    h = fetch(f"https://www.youtube.com/watch?v={vid}").decode("utf-8", "replace")
    m = re.search(r"var ytInitialPlayerResponse = (\{.*?\});(?:var|</script>)", h)
    d = json.loads(m.group(1)) if m else {}
    if d.get("playabilityStatus", {}).get("status") == "OK":
        break
    time.sleep(60)
else:
    sys.exit(1)

vd = d["videoDetails"]
link = f"https://youtube.com/shorts/{vid}" if kind == "short" else f"https://youtu.be/{vid}"
base = re.sub(r"\s*#\w+", "", vd["title"]).strip()
main = base.split("|")[0].strip()
title = f"{main} | {'Full Story' if MAIN else 'Watch'} on YouTube"
if len(title) > 100:
    title = main[:100].rsplit(" ", 1)[0]

raw = vd.get("shortDescription", "")
tags = [t for t in re.findall(r"(?m)^\s*(#[^\s#]+)\s*$", raw) if t.lower() not in ("#shorts", "#short", "#reels")][:5]
lines = [l.strip() for l in raw.split("\n") if l.strip() and not l.strip().startswith("#")
         and not re.match(r"^\d+:\d\d", l.strip()) and "Like" not in l and "Subscribe" not in l
         and "Chapters" not in l]
cta = f"▶ முழு கதை யூடியூப்ல பாருங்க! Watch the full story on YouTube 👉 {link}" if MAIN else f"▶ Watch it on YouTube 👉 {link}"
body = ""
for w in " ".join(lines).split(" "):               # cut at a word boundary, never mid-word
    if len(cta) + 1 + len(body) + len(w) + 1 > 400:
        break
    body = (body + " " + w).strip()
desc = cta + "\n" + body
keep = []
for t in tags:                                      # Pinterest allows 500 characters in all
    if len(desc) + 1 + len(" ".join(keep + [t])) <= 495:
        keep.append(t)
if keep:
    desc += "\n" + " ".join(keep)
for name, val in (("title", title), ("desc", desc)):
    p = f"{W}/ytmeta/pin_{slug}_{name}.txt"
    open(p, "w", encoding="utf-8").write(val)
    os.chown(p, 1000, 1000)

if kind == "short":
    src = f"{W}/yt/{slug}.mp4"
    if not os.path.isfile(src):
        src = f"{os.environ.get('CHANNEL_DATA') or '/root/temp/movie-maker/data/channel'}/stories/{slug}/clips/film.mp4"
    out = f"{W}/pin/{slug}-teaser.mp4"
    subprocess.run([sys.executable, f"{HERE}/make_pin_media.py", "teaser", src, out], check=True, stdin=subprocess.DEVNULL,
                   stdout=sys.stderr)
    ptype = "video"
else:
    thumb = f"{W}/yt/{slug}_thumb.jpg"
    if kind == "ytimage" or not os.path.isfile(thumb):
        thumb = f"{W}/pin/{slug}-yt.jpg"
        for q in ("maxresdefault", "hqdefault"):
            try:
                open(thumb, "wb").write(fetch(f"https://i.ytimg.com/vi/{vid}/{q}.jpg")); break
            except Exception:
                continue
    # the card font has Tamil, digits and punctuation but no Latin letters or emoji
    card_title = re.sub(r"[A-Za-z]+", "", main) if MAIN else main
    card_title = re.sub(r"[^஀-௿0-9 !?.,:\-–]" if MAIN else r"[^ -ɏ–’]", "", card_title)
    card_title = re.sub(r"\s+", " ", card_title).strip(" -–")
    out = f"{W}/pin/{slug}-card.jpg"
    subprocess.run([sys.executable, f"{HERE}/make_pin_media.py", "card", thumb, out, card_title], check=True, stdin=subprocess.DEVNULL,
                   stdout=sys.stderr)
    ptype = "image"
os.chown(out, 1000, 1000)
print("\t".join([slug, ptype, out.replace(W, "/home/agent/workspace"), link]))
