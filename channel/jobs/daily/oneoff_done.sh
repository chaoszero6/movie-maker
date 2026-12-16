#!/bin/bash
# oneoff_done.sh <job status log> : after a one-off job (ExecStopPost), tell Home Assistant it is done and power off.
# The plug switches off 1 minute after HA gets the call, so: close the container's Chrome cleanly first (keeps the
# extension's sign-in), then POST the one-off webhook (URL in /root/temp/pc-oneoff-webhook.url, root-only), then shut down
# at once with /root/desktop/switch-off.sh.
SLOG="$1"; DAILY=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/daily
log() { echo "$(date '+%F %T') oneoff: $*" >> "$DAILY/status.log"; [ -n "$SLOG" ] && echo "$(date '+%F %T') oneoff: $*" >> "$SLOG"; }
# another film job must not be cut off
while systemctl list-units --type=service --state=active --plain --no-legend 'hahakids-daily-film*' 'hahakids-evening-post*' | grep -q .; do
    log "waiting for another hahakids job to finish before powering off"; sleep 120
done
last=$(grep -E " (DONE|FAILED:) " "$SLOG" 2>/dev/null | grep "^$(date +%F)" | tail -1)
if echo "$last" | grep -q " DONE "; then body='{"status":"success"}'
else body=$(python3 -c 'import json,sys; print(json.dumps({"status":"failed","detail":sys.argv[1][:120]}))' "${last:-no result line}"); fi
log "job finished (${last:-no result line}); closing the container's Chrome, then notifying Home Assistant and powering off"
/usr/local/sbin/claude-desktop-clean-stop.sh
sync
URL=$(head -1 /root/temp/pc-oneoff-webhook.url 2>/dev/null); sent=0
for i in $(seq 1 10); do
    if curl -sf -m 10 -X POST -H "Content-Type: application/json" -d "$body" "$URL" > /dev/null; then sent=1; break; fi
    sleep 30
done
[ "$sent" = 1 ] && log "Home Assistant notified ($body), attempt $i; powering off" || log "Home Assistant one-off webhook FAILED 10 times; powering off anyway (the plug stays on)"
sync
bash /root/desktop/switch-off.sh
