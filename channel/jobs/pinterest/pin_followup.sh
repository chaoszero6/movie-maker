#!/bin/bash
# After pin_backfill v2 (2026-11-24 07:10) ends: fix its stdin bug for later runs, rename the mislabelled
# "haiyal-1" record to puthaiyal-1, then pin the two Shorts it skipped (thummal-paatti, seval-strike).
J=/root/temp/movie-maker/channel/jobs/pinterest; JD=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest; PINLOG=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/pinterest-posted.log
while systemctl is-active --quiet hahakids-pin-backfill-v2.service; do sleep 30; done
sed -i 's/ haiyal-1 / puthaiyal-1 /' "$PINLOG"
sed -i 's#    if row=$(python3 "$J/pin_prepare.py" "$slug" "$id" "$kind" 2>> "$JD/work/prepare.log"); then#    if row=$(python3 "$J/pin_prepare.py" "$slug" "$id" "$kind" 2>> "$JD/work/prepare.log" < /dev/null); then#' "$J/pin_backfill.sh"
echo "$(date '+%F %T') follow-up: pinning the two Shorts skipped by the stdin bug" >> "$JD/status.log"
bash "$J/pin_backfill.sh"
