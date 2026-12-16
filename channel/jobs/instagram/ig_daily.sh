#!/bin/bash
# ig_daily.sh — post the next film from ig_queue.txt (one per run; started daily at 19:30 by hahakids-ig-daily.timer).
# A film already on the profile is skipped and the next one is tried (at most 3 tries per run). To pause: touch STOP here.
CODE="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"; DATA="${CHANNEL_DATA:-$(dirname "$CODE")/data/channel}"
HERE=$DATA/instagram; mkdir -p "$HERE"; cd "$HERE" || exit 1
[ -f "$HERE/STOP" ] && { echo "$(date '+%F %T') paused (STOP file)" >> daily.log; exit 0; }
for try in 1 2 3; do
  slug=$(grep -v '^#' ig_queue.txt | sed '/^$/d' | while read -r s; do grep -q " $s " posted.log || { [ -f "$DATA/stories/$s/clips/film.mp4" ] && { echo "$s"; break; }; }; done)
  [ -n "$slug" ] || { echo "$(date '+%F %T') queue empty" >> daily.log; exit 0; }
  echo "$(date '+%F %T') posting $slug" >> daily.log
  bash "$CODE/jobs/instagram/post_ig.sh" "$slug" > "post_$slug.log" 2>&1
  last=$(grep " $slug " posted.log | tail -1)
  echo "$(date '+%F %T') result: ${last:-FAILED (see post_$slug.log)}" >> daily.log
  case "$last" in *already-on-profile*) continue;; *) exit 0;; esac
done
