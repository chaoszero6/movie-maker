#!/bin/bash
# pin_run.sh <task name> <rows.tsv> : have the container Claude (Claude in Chrome, Sonnet 5.5) create one Pin per row
# (slug, type, media file, link; from pin_prepare.py) on the board "Tamil Kids Stories | தமிழ் குழந்தைகள் கதைகள்".
# Pinned URLs go to data/channel/pinterest-posted.log; status to data/channel/pinterest/status.log.
set -uo pipefail
name="$1"; rows="$2"
J=/root/temp/movie-maker/channel/jobs/pinterest                  # scripts
JD=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest   # status.log, work/, list.tsv
mkdir -p "$JD"
W=/opt/claude-desktop/workspace
YT=/root/temp/movie-maker/channel/jobs/youtube
PINLOG=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest-posted.log
# the account, board and names of THIS channel (CHANNEL_DATA); without both account and board nothing is pinned
chget() { PYTHONPATH=/root/temp/movie-maker python3 -m channel get "$1" "" 2>/dev/null; }
PROFILE=$(chget accounts.pinterest.profile); BOARD=$(chget accounts.pinterest.board); OWNER=$(chget posting.name)
DEVICE=$(chget accounts.browser.device_id); DEVICE=${DEVICE:-8448602a-89a2-46e0-b137-b07071de9069}
[ -n "$PROFILE" ] && [ -n "$BOARD" ] || { echo "pinterest: no profile or board is set for this channel" >&2; exit 1; }
if [ -e "${CHANNEL_DATA:-/nonexistent}/channel.json" ]; then TOPICS="that fit $(chget about.channel)"; OWNER=${OWNER:-$(basename "$CHANNEL_DATA")}
else TOPICS="that fit (Tamil, kids stories, cartoon, moral stories, animation)"; fi
log() { echo "$(date '+%F %T') $*" >> "$JD/status.log"; }
cp "$rows" "$W/$name.tsv"
cat > "$W/$name.md" <<EOF
Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId
$DEVICE) before anything else; never use the Windows browser (the owner's own PC).

You are in Chrome (Claude in Chrome tools). Chrome is signed in to Pinterest as the owner's account "$OWNER"
(@$PROFILE, https://in.pinterest.com/$PROFILE/). If another account is the active one, switch to @$PROFILE with the account switcher; if that
is not possible, stop and report. Never type a password; if Pinterest asks to log in, for a password,
2FA, a phone code or a captcha, stop and report. Do not delete or edit any existing pin or board. Skip ads,
promotion and boost offers.

Goal of every Pin: make Pinterest viewers tap through to the YouTube video. Read /home/agent/workspace/$name.tsv
(tab-separated: slug, type, media file, link). For EACH row, one at a time, create ONE new Pin (Create > Create Pin)
on the board "$BOARD":
1. Media: upload the row's media file with the file upload tool (a short teaser video ending on a "watch the full
   story on YouTube" card, or a 2:3 image card with a YouTube button).
2. Title: exact text of /home/agent/workspace/ytmeta/pin_<slug>_title.txt (Read tool).
3. Description: exact text of /home/agent/workspace/ytmeta/pin_<slug>_desc.txt (keep its line breaks; it starts
   with the call to watch on YouTube).
4. Link (destination URL): the row's link (the YouTube video). This is the most important field: check it is set
   exactly before publishing.
5. Board: "$BOARD". If Pinterest offers "tagged topics", add up to 5
   $TOPICS. Publish, wait until it is published, open it,
   check that its link button opens the YouTube URL, and get the Pin's URL. Then the next row.
Before starting, look at the board: if a Pin for the same video already exists (same title, or same YouTube link),
skip that row and report it as SKIPPED.
Report one line per row, exactly: "PIN <slug> <pin URL> <video|image>" or "FAILED <slug> <reason>" or
"SKIPPED <slug> <existing pin URL>". Then any problems.
EOF
chown 1000:1000 "$W/$name.tsv" "$W/$name.md"
log "$name: Claude is creating $(wc -l < "$rows") Pins"
bash "$YT/chrome_task_retry.sh" "$name"
while read -r tag slug url kind; do
    case "$tag" in PIN|SKIPPED) echo "$(date '+%F %T') $slug $url ${kind:-} ($name)" >> "$PINLOG"; log "$tag $slug $url ${kind:-}";;
                   FAILED) log "FAILED $slug $url ${kind:-}";; esac
done < <(grep -E "^(PIN|FAILED|SKIPPED) " "$W/$name.out" | tr -d '`*')
