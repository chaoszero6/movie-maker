#!/bin/bash
# post_ig.sh <slug> — post a film as an Instagram Reel on the current channel's profile (CHANNEL_DATA; default @hahakidstamil) through the claude-desktop container's Chrome
# (Claude in Chrome). v2 (user's request 2026-11-20, "fix all"):
#  - posts the version with the big Tamil title in the first 2.6 s (/opt/claude-desktop/workspace/yt/<slug>.mp4;
#    made with ../youtube/add_title.py if missing), as a <10 MB copy (extension upload limit);
#  - uploads the Tamil-text cover (yt/<slug>_thumb.jpg) when Instagram offers a cover upload;
#  - caption from youtube.md "## Instagram Reel", trimmed to 5 hashtags, plus a share line for parents;
#  - skips a film that is already on the profile; waits while another Claude uses the container's Chrome.
# v3 (user's request 2026-12-05): uploads a FULL-QUALITY copy (<slug>-ig-full.mp4, about 8-10 Mbps, 48 kHz audio).
#  The extension's file-upload tool stops at 10 MB, and its clicks cannot open Chrome's own file dialog (tested 5 Dec),
#  so the post runs in X control (CHROME_MODE=x: xclick/xfile.sh type the path into the "Open File" dialog, as for the
#  full-quality anju-nimisham post on 23 Nov). If that run does not post, a second run through the extension posts the
#  <10 MB copy; its duplicate check stops a second post. The closing caption line asks parents to save and share.
set -uo pipefail
SLUG="$1"; W=/opt/claude-desktop/workspace; HERE="$(dirname "$(readlink -f "$0")")"
# Merged into movie-maker (2026-12): HERE = channel/jobs/instagram (scripts), data in data/channel/ (stories, instagram/posted.log)
CODE="$(cd "$HERE/../.." && pwd)"; DATA="${CHANNEL_DATA:-$(dirname "$CODE")/data/channel}"; ROOT=$DATA
IGD=$DATA/instagram; mkdir -p "$IGD"
YT="$CODE/jobs/youtube"
ch() { PYTHONPATH="$(dirname "$CODE")" python3 -m channel "$@"; }       # names, links and texts of the current channel (channel/tasks.py)
if grep -q " $SLUG " "$IGD/posted.log" 2>/dev/null; then echo "$SLUG is already posted:"; grep " $SLUG " "$IGD/posted.log"; exit 1; fi
[ -f "$ROOT/stories/$SLUG/clips/film.mp4" ] || { echo "no film for $SLUG"; exit 1; }
# 1. the titled version
SRC="$W/yt/$SLUG.mp4"
if [ ! -f "$SRC" ]; then
  hook=$(awk -F'\t' -v s="$SLUG" '$1==s{print $2; exit}' "$YT/titles.tsv" "$YT/titles_old.tsv" 2>/dev/null)
  [ -n "$hook" ] || hook=$(grep -m1 '^Title overlay:' "$ROOT/stories/$SLUG/youtube.md" | sed 's/^Title overlay:[[:space:]]*//; s/`//g')
  if [ -n "$hook" ]; then python3 "$YT/add_title.py" "$SLUG" "$hook" < /dev/null || SRC="$ROOT/stories/$SLUG/clips/film.mp4"
  else SRC="$ROOT/stories/$SLUG/clips/film.mp4"; fi
  [ -f "$W/yt/${SLUG}_thumb.jpg" ] || { [ -n "$hook" ] && python3 "$YT/make_thumb.py" "$SLUG" "$hook" < /dev/null; }
fi
COVER="$W/yt/${SLUG}_thumb.jpg"; [ -f "$COVER" ] && COVERNOTE="/home/agent/workspace/yt/${SLUG}_thumb.jpg" || COVERNOTE="none"
# 2a. full-quality copy for the "Select from computer" upload
ffmpeg -nostdin -v error -y -i "$SRC" -c:v libx264 -preset slow -crf 18 -maxrate 10M -bufsize 20M -profile:v high \
       -pix_fmt yuv420p -c:a aac -b:a 192k -ar 48000 -movflags +faststart "$W/$SLUG-ig-full.mp4" || { echo "full encode failed"; exit 1; }
fullmb=$(python3 -c "import os; print(round(os.path.getsize('$W/$SLUG-ig-full.mp4')/1048576))")
# 2b. <10 MB encode (fallback)
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$SRC")
vb=$(python3 -c "print(int((9.3*8*1024*1024/$dur - 100000)/1000))")   # aim ~9.3 MB total
T=$(mktemp -d "$IGD/enc.XXXX"); cd "$T"
ffmpeg -nostdin -v error -y -i "$SRC" -c:v libx264 -preset slower -b:v ${vb}k -pass 1 -an -f mp4 /dev/null &&
ffmpeg -nostdin -v error -y -i "$SRC" -c:v libx264 -preset slower -b:v ${vb}k -pass 2 -pix_fmt yuv420p -c:a aac -b:a 96k -ar 44100 \
       -movflags +faststart "$W/$SLUG-ig.mp4" || { echo "encode failed"; exit 1; }
cd "$IGD"; size=$(stat -c %s "$W/$SLUG-ig.mp4"); [ "$size" -lt 10000000 ] || { echo "encode too big: $size"; exit 1; }
# 3. caption: text lines + share line + 5 hashtags
ch task ig-caption "$ROOT/stories/$SLUG/youtube.md" > "$W/$SLUG-caption.txt" && [ -s "$W/$SLUG-caption.txt" ] || { echo "no Instagram caption in the kit"; exit 1; }
mb=$(python3 -c "print(round($size/1048576,1))"); secs=$(printf %.0f "$dur")
for kind in full backup; do
    f="$W/ig_post_$SLUG.md"; [ "$kind" = backup ] && f="$W/ig_post_${SLUG}_b.md"
    ch task ig "$SLUG" "$mb" "$secs" "$COVERNOTE" "$fullmb" "$kind" "$W/$SLUG-caption.txt" > "$f" && [ -s "$f" ] || { echo "could not write the Instagram task"; exit 1; }
done
chown 1000:1000 "$W/$SLUG-ig.mp4" "$W/$SLUG-ig-full.mp4" "$W/$SLUG-caption.txt" "$W/ig_post_$SLUG.md" "$W/ig_post_${SLUG}_b.md"
# 4. one Claude in the container's Chrome at a time. First X control with the full-quality file; if that run gives no
#    reel link (and found no existing post), the extension posts the <10 MB copy (its own duplicate check runs first).
if [ "$(ch get llm.poster.backend claude 2>/dev/null)" = dsh ]; then
  # dsh (local model): the browser tool moves files over DevTools, 50 MB at most, so it posts the <10 MB copy (the "backup" task) directly
  echo "poster is dsh: posting the <10 MB copy with the browser tools"
  CHROME_MODE=dsh bash "$YT/chrome_run.sh" "ig_post_${SLUG}_b" 1500
  cp "$W/ig_post_${SLUG}_b.out" "$W/ig_post_$SLUG.out"; cat "$W/ig_post_$SLUG.out"
  upnote=" (<10 MB upload, dsh)"
else
CHROME_MODE=x bash "$YT/chrome_run.sh" "ig_post_$SLUG" 1500
cat "$W/ig_post_$SLUG.out"
upnote=" (full-quality upload, $fullmb MB, X control)"
if ! grep -q "ALREADY_POSTED" "$W/ig_post_$SLUG.out" && ! grep -q 'https://www.instagram.com/\([^ /)]*/\)\?\(reel\|p\)/[A-Za-z0-9_-]' "$W/ig_post_$SLUG.out"; then
  echo "full-quality post gave no reel link; posting the <10 MB copy through the extension"
  cp "$W/ig_post_$SLUG.out" "$W/ig_post_$SLUG.full.out"
  CHROME_MODE=ext bash "$YT/chrome_run.sh" "ig_post_${SLUG}_b" 1500
  cp "$W/ig_post_${SLUG}_b.out" "$W/ig_post_$SLUG.out"; cat "$W/ig_post_$SLUG.out"
  upnote=" (backup <10 MB upload, extension)"
fi
fi
# The full-quality copy (about 60 MB) is deleted once the reel is on the profile (user, 2026-12-05); if the post fails
# it stays for a retry. The <10 MB copy is kept as before.
if grep -q "ALREADY_POSTED" "$W/ig_post_$SLUG.out"; then echo "$(date '+%F %T') $SLUG already-on-profile" >> "$IGD/posted.log"; rm -f "$W/$SLUG-ig-full.mp4"; exit 0; fi
url=$(grep -o 'https://www.instagram.com/\([^ /)]*/\)\?reel/[A-Za-z0-9_-]*/\?' "$W/ig_post_$SLUG.out" | head -1)
[ -n "$url" ] && echo "$(date '+%F %T') $SLUG $url$upnote" >> "$IGD/posted.log" && rm -f "$W/$SLUG-ig-full.mp4" && echo "deleted $SLUG-ig-full.mp4"
