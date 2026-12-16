#!/bin/bash
# install_noon_post.sh [one-off webhook URL] : run ONCE AS ROOT to switch on the weekend 12:35 post (user's request
# 2026-11-28). It installs hahakids-noon-post.timer + .service (Saturday and Sunday 12:35, post_evening.sh with
# POST_SLOT=noon), makes sure the one-off Home Assistant webhook URL is in /root/temp/pc-oneoff-webhook.url (root-only;
# the 12:35 run reads it from there), and runs a dry run that posts nothing.
# To switch it off again:  systemctl disable --now hahakids-noon-post.timer
set -u
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
D=/root/temp/movie-maker/channel/jobs/daily
S=/root/temp/movie-maker/channel/jobs/systemd
LOGF=/root/temp/movie-maker/data/channel/daily/status.log
F=/root/temp/pc-oneoff-webhook.url
if [ -n "${1:-}" ]; then
    if [ "$(head -1 "$F" 2>/dev/null)" = "$1" ]; then echo "[ok] $F already holds this URL"
    else
        [ -s "$F" ] && cp -p "$F" "$F.bak-$(date +%Y%m%d)" && echo "[note] $F held a different URL; the old one is kept as $F.bak-$(date +%Y%m%d)"
        (umask 077; printf '%s\n' "$1" > "$F") && echo "[ok] wrote the URL to $F"
    fi
fi
[ -s "$F" ] || { echo "[stop] $F is missing: run again with the webhook URL as the argument"; exit 1; }
echo "[ok] the 12:35 run will call: $(head -1 "$F")"
bash -n "$D/post_evening.sh" && bash -n "$D/run_daily.sh" || { echo "[stop] a job script has a syntax error"; exit 1; }
install -m 644 "$S/hahakids-noon-post.service" "$S/hahakids-noon-post.timer" /etc/systemd/system/ || exit 1
systemctl daemon-reload
systemctl enable --now hahakids-noon-post.timer || exit 1
echo "--- dry run (posts nothing, calls no webhook, no power-off):"
POST_SLOT=noon DRY_RUN=1 bash "$D/post_evening.sh"
grep " noon: " "$LOGF" | tail -4
echo "--- timer:"
systemctl list-timers hahakids-noon-post.timer --no-pager | head -3
