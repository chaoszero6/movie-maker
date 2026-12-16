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
log() { echo "$(date '+%F %T') $*" >> "$JD/status.log"; }
cp "$rows" "$W/$name.tsv"
cat > "$W/$name.md" <<EOF
Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId
8448602a-89a2-46e0-b137-b07071de9069) before anything else; never use the Windows browser (the owner's own PC).

You are in Chrome (Claude in Chrome tools). Chrome is signed in to Pinterest as the owner's account "Haha Kids Tamil"
(@yonivex, https://in.pinterest.com/yonivex/). Never type a password; if Pinterest asks to log in, for a password,
2FA, a phone code or a captcha, stop and report. Do not delete or edit any existing pin or board. Skip ads,
promotion and boost offers.

Goal of every Pin: make Pinterest viewers tap through to the YouTube video. Read /home/agent/workspace/$name.tsv
(tab-separated: slug, type, media file, link). For EACH row, one at a time, create ONE new Pin (Create > Create Pin)
on the board "Tamil Kids Stories | தமிழ் குழந்தைகள் கதைகள்":
1. Media: upload the row's media file with the file upload tool (a short teaser video ending on a "watch the full
   story on YouTube" card, or a 2:3 image card with a YouTube button).
2. Title: exact text of /home/agent/workspace/ytmeta/pin_<slug>_title.txt (Read tool).
3. Description: exact text of /home/agent/workspace/ytmeta/pin_<slug>_desc.txt (keep its line breaks; it starts
   with the call to watch on YouTube).
4. Link (destination URL): the row's link (the YouTube video). This is the most important field: check it is set
   exactly before publishing.
5. Board: "Tamil Kids Stories | தமிழ் குழந்தைகள் கதைகள்". If Pinterest offers "tagged topics", add up to 5 that
   fit (Tamil, kids stories, cartoon, moral stories, animation). Publish, wait until it is published, open it,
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
