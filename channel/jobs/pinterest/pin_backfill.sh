#!/bin/bash
# pin_backfill.sh (user's request 2026-11-24, v2 "Pinterest should send viewers to YouTube"): pin every public YouTube
# video that is not on Pinterest yet. Shorts get a teaser video Pin (first ~15 s + "முழு கதை யூடியூப்ல!" end card),
# long videos and videos without local files get a 2:3 image card with a "▶ யூடியூப்ல பாருங்க" button; every Pin's
# title, description and link point to the YouTube video (pin_prepare.py, pin_run.sh). Also updates the text of the
# Anju Nimisham Pin made at 07:05 by the first version. Status: data/channel/pinterest/status.log.
set -uo pipefail
export PATH="/root/.local/bin:/usr/local/bin:/usr/bin:/bin" HOME=/root
J=/root/temp/movie-maker/channel/jobs/pinterest                  # scripts
JD=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest   # status.log, work/, list.tsv
mkdir -p "$JD"
W=/opt/claude-desktop/workspace
YT=/root/temp/movie-maker/channel/jobs/youtube
PINLOG=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest-posted.log
log() { echo "$(date '+%F %T') $*" >> "$JD/status.log"; }
mkdir -p "$JD/work"; touch "$PINLOG"
log "start (v2: teaser and card Pins that point to YouTube)"
CH() { PYTHONPATH=/root/temp/movie-maker python3 -m channel "$@"; }
[ "$(CH browser-up)" = started ] && trap 'CH browser-down' EXIT      # started for this run only: stopped again after it

: > "$JD/work/rows.tsv"
while IFS=$'\t' read -r slug id kind; do
    [ -n "$slug" ] || continue
    grep -q " $slug " "$PINLOG" && { log "$slug already pinned"; continue; }
    if row=$(python3 "$J/pin_prepare.py" "$slug" "$id" "$kind" 2>> "$JD/work/prepare.log" < /dev/null); then
        echo "$row" >> "$JD/work/rows.tsv"; log "prepared $slug ($(echo "$row" | cut -f2))"
    else
        log "$slug: not public on YouTube or media failed; skipped (see work/prepare.log)"
    fi
done < "$JD/list.tsv"

n=$(wc -l < "$JD/work/rows.tsv"); log "$n Pins to create"
if [ "$n" -gt 0 ]; then
    run="b$(date +%Y%m%d%H%M%S)_"                       # a fresh name per run (old batch files are never re-used)
    split -l 6 -d "$JD/work/rows.tsv" "$JD/work/$run"
    for b in "$J"/work/"$run"*; do
        bash "$J/pin_run.sh" "pin_v2_$(basename "$b")" "$b"
    done
fi

# Update the Anju Nimisham Pin (full video, made at 07:05 by v1) so its text and link send viewers to YouTube.
if ! grep -q "anju-nimisham .* text-updated" "$PINLOG"; then
    python3 "$J/pin_prepare.py" anju-nimisham Yp1M-_zsz6I short > /dev/null 2>> "$JD/work/prepare.log"
    T=pin_v2_edit_anju
    cat > "$W/$T.md" <<'EOF'
Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId
8448602a-89a2-46e0-b137-b07071de9069) before anything else; never use the Windows browser (the owner's own PC).

You are in Chrome (Claude in Chrome tools), signed in to Pinterest as the owner's account "Haha Kids Tamil" (@yonivex).
Never type a password; if Pinterest asks to log in, for a password, 2FA, a phone code or a captcha, stop and report.
Edit ONE existing Pin, the owner's own: https://in.pinterest.com/pin/228135537373925645/ (Anju Nimisham). Open it,
choose Edit (the "..." menu or the pencil), and change only:
1. Title: exact text of /home/agent/workspace/ytmeta/pin_anju-nimisham_title.txt (Read tool).
2. Description: exact text of /home/agent/workspace/ytmeta/pin_anju-nimisham_desc.txt (keep its line breaks).
3. Link / website: https://youtube.com/shorts/Yp1M-_zsz6I
Save. Do not delete the Pin, do not change its board or media. Report "EDITED <pin URL>" or "FAILED <reason>".
EOF
    chown 1000:1000 "$W/$T.md"
    bash "$YT/chrome_task_retry.sh" "$T"
    if grep -q "^EDITED" <(tr -d '`*' < "$W/$T.out"); then
        echo "$(date '+%F %T') anju-nimisham https://in.pinterest.com/pin/228135537373925645/ video text-updated" >> "$PINLOG"
        log "anju-nimisham Pin text updated to point to YouTube"
    else
        log "anju-nimisham Pin edit FAILED (see $W/$T.out)"
    fi
fi
log "done"
