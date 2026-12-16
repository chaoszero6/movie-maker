#!/bin/bash
# notify.sh <job> <status> <detail> [slug] [status log]
#   Sends a Discord DM to the owner through the Hermes Focus bot (`hermes send --to discord`, its home channel is the
#   owner's DM; user's request 2026-11-27: "post to hermes focus bot, not to the channel").
#   job:    "evening" (posting run), "noon" (the weekend 12:35 posting run; treated like evening) or "morning" (04:00 film job)
#   status: success | failed
#   With a slug and job=evening, it first uploads the files needed to post by hand to the haul file server
#   (192.168.0.245:8770, /root/affiliate-marketing/scripts/haul_deliver.py) and puts their links in the message:
#   the titled video, the thumbnail, the Pinterest teaser, and one text file with every title, description, tag list
#   and caption. On failure the last lines of the status log go in the message too.
# Never fails the caller: every step has a timeout, and the exit code is always 0. Log: notify/notify.log
# Test: NOTIFY_TO=discord bash notify.sh evening failed "test message" <slug> <status log>
job="$1"; status="$2"; detail="$3"; slug="${4:-}"; slog="${5:-}"
label="$job"; [ "$job" = noon ] && label="12:35 weekend post"; [ "$job" = report ] && label="channel report"
W=/opt/claude-desktop/workspace; HERE="$(dirname "$(readlink -f "$0")")"
# Merged into movie-maker (2026-12): HERE = channel/jobs/notify (scripts); stories, log and messages are in data/channel/
CODE="$(cd "$HERE/../.." && pwd)"; DATA="${CHANNEL_DATA:-$(dirname "$CODE")/data/channel}"; ROOT=$DATA; ND=$DATA/notify
TO="${NOTIFY_TO:-discord}"
D="$ND/out/$(date +%F)-$job${slug:+-$slug}"; mkdir -p "$D"
L="$ND/notify.log"; mkdir -p "$ND"
log() { echo "$(date '+%F %T') $*" >> "$L"; }
ch() { PYTHONPATH="$(dirname "$CODE")" python3 -m channel "$@" 2>/dev/null; }
NAME=$(ch get posting.name); [ -n "$NAME" ] || { [ -e "$DATA/channel.json" ] && NAME=$(basename "$DATA") || NAME="Haha Kids Tamil"; }
[ -e "$DATA/channel.json" ] && [ "$job" = evening ] && label="post"
export PATH="/root/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH" HOME=/root

up() {   # <file> <name> : print the haul link, or nothing
    [ -s "$1" ] || return 0
    DELIVER_FALLBACK=none timeout 900 python3 /root/affiliate-marketing/scripts/haul_deliver.py "$1" "$2" 2>> "$L" | tail -1 | grep -E '^https?://'
}

links=""
if [ -n "$slug" ] && { [ "$job" = evening ] || [ "$job" = noon ]; } && [ -s "$ROOT/stories/$slug/clips/film.mp4" ]; then
    # a run that failed early has not made the titled video, thumbnail and metadata yet: make them the way
    # post_evening.sh does
    YT="$CODE/jobs/youtube"
    if [ ! -s "$W/yt/$slug.mp4" ] || [ ! -s "$W/ytmeta/${slug}_title.txt" ]; then
        hook=$(grep -m1 '^Title overlay:' "$ROOT/stories/$slug/youtube.md" | sed 's/^Title overlay:[[:space:]]*//; s/`//g')
        [ -n "$hook" ] || hook=$(python3 -c "import re,sys; t=re.search(r'^1\. \`(.*?)\`', open(sys.argv[1],encoding='utf-8').read(), re.M); print(t.group(1).split('|')[0].split('!')[0].strip()[:24] + '!' if t else '')" "$ROOT/stories/$slug/youtube.md")
        [ -s "$W/yt/$slug.mp4" ] || timeout 900 python3 "$YT/add_title.py" "$slug" "$hook" < /dev/null >> "$L" 2>&1
        [ -s "$W/yt/${slug}_thumb.jpg" ] || timeout 300 python3 "$YT/make_thumb.py" "$slug" "$hook" < /dev/null >> "$L" 2>&1
        timeout 120 python3 "$YT/kit_meta.py" "$slug" < /dev/null >> "$L" 2>&1
        chown -R 1000:1000 "$W/yt" "$W/ytmeta" 2>/dev/null
    fi
    kit="$D/${slug}_post_kit.txt"
    {
        echo "POST KIT: $slug ($(date '+%d %b %Y'))"
        echo "Files to post by hand: the video, the thumbnail, the Pinterest teaser (links in the Discord message)."
        for part in "YOUTUBE TITLE:$W/ytmeta/${slug}_title.txt" "YOUTUBE DESCRIPTION:$W/ytmeta/${slug}_desc.txt" \
                    "YOUTUBE TAGS (paste into the Tags box):$W/ytmeta/${slug}_tags.txt" \
                    "INSTAGRAM CAPTION:$W/${slug}-caption.txt" \
                    "PINTEREST TITLE:$W/ytmeta/pin_${slug}_title.txt" "PINTEREST DESCRIPTION:$W/ytmeta/pin_${slug}_desc.txt"; do
            f="${part#*:}"; [ -s "$f" ] || continue
            printf '\n===== %s =====\n' "${part%%:*}"; cat "$f"; echo
        done
        echo; ch hand-note
        if [ -s "$ROOT/stories/$slug/youtube.md" ]; then printf '\n===== FULL KIT (youtube.md) =====\n'; cat "$ROOT/stories/$slug/youtube.md"; fi
    } > "$kit"
    video="$W/yt/$slug.mp4"; [ -s "$video" ] || video="$ROOT/stories/$slug/clips/film.mp4"
    u=$(up "$video" "${slug}_video.mp4");            [ -n "$u" ] && links+=$'\n'"🎬 Video: $u"
    u=$(up "$W/yt/${slug}_thumb.jpg" "${slug}_thumb.jpg"); [ -n "$u" ] && links+=$'\n'"🖼️ Thumbnail: $u"
    u=$(up "$W/pin/${slug}-teaser.mp4" "${slug}_pinterest_teaser.mp4"); [ -n "$u" ] && links+=$'\n'"📌 Pinterest teaser: $u"
    u=$(up "$kit" "${slug}_post_kit.txt");           [ -n "$u" ] && links+=$'\n'"📝 Titles, description, tags, captions: $u"
    [ -n "$links" ] || links=$'\n'"(could not upload the files to the haul server; see data/channel/notify/notify.log)"
fi

msg="$D/message.txt"
{
    if [ "$status" = success ]; then echo "✅ $NAME, $label: done${slug:+ ($slug)}"
    else echo "❌ $NAME, $label: FAILED${slug:+ ($slug)}"; fi
    echo "$detail" | sed -E 's/, (instagram|youtube|pinterest) /\n\1: /g; s/^(instagram|youtube|pinterest) /\1: /'
    if [ "$status" != success ] && [ -s "$slog" ]; then
        echo; echo "Last steps:"; tail -8 "$slog" | cut -c12-220
    fi
    if [ -n "$links" ]; then
        echo; [ "$status" = success ] && echo "Files (backup):" || echo "To post by hand, download:"
        echo "${links#$'\n'}"
    fi
} > "$msg"
# Discord's limit is 2000 characters per message
python3 - "$msg" <<'PY'
import sys; p = sys.argv[1]; t = open(p, encoding='utf-8').read()
if len(t) > 1900: t = t[:1880] + '\n…'
open(p, 'w', encoding='utf-8').write(t)
PY
for i in 1 2 3; do
    if timeout 60 hermes send --to "$TO" -q -f "$msg" >> "$L" 2>&1; then log "$job $status ${slug:-} sent to $TO"; exit 0; fi
    log "$job $status ${slug:-}: hermes send failed (try $i)"; sleep 20
done
log "$job $status ${slug:-}: NOT sent"
exit 0
