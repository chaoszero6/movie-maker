#!/bin/bash
# post_evening.sh — the daily 19:30 posting run (user's request 2026-11-24). Started by hahakids-evening-post.timer.
#   1. find the film the 04:00 job made today (daily-4am/<date>/slug, "DAY DONE <slug>");
#   2. SEO pass: headless Claude (Opus 5.5) adds/uses SEO keywords in the kit if missing (prompt_seo.md);
#   3. heal the claude-desktop container if it is crash-looping, and check the Claude-in-Chrome extension is connected
#      to the container's Linux Chrome; if it is not, post with X control instead (CHROME_MODE=x: xdotool + screenshots);
#   4. Instagram Reel (instagram/post_ig.sh), YouTube Short (up_one_v2.sh + a Claude-in-Chrome details task:
#      title, SEO description, tags, made for kids, playlist, Public now) and a Pinterest teaser Pin that sends viewers
#      to the Short; posting runs on Sonnet 5.5;
#   5. ONLY when Home Assistant powered the PC on this evening (boot 19:15-19:35): POST the evening webhook
#      (URL in /root/temp/pc-evening-webhook.url, root-only) with success or failed, then /root/desktop/switch-off.sh.
# Status: daily-4am/<date>/evening/status.log and daily-4am/status.log ("evening:" lines).
# Other channels (data/channels/<id>, chosen with CHANNEL_DATA; units mmchan-<id>-post and mmchan-<id>-repost-*): the same run for the film
#   given to the day in the Channel tab, or the next waiting one. Only one channel uses the browser at a time. They switch the PC off only
#   when Home Assistant wakes it for them: /root/temp/pc-<channel id>-webhook.url exists and the boot was in the post's boot window.
# Test:   DRY_RUN=1 bash post_evening.sh   (no Claude, no posting, no webhook, no power-off)
# POST_SLOT=noon (hahakids-noon-post.timer, Saturday and Sunday 12:35; user's request 2026-11-28): the same run for the
#   day's SECOND film, which the 04:00 job made in <date>/film2. Status in <date>/noon/status.log and "noon:" lines.
#   It ends like a one-off job (oneoff_done.sh): ONLY when Home Assistant powered the PC on for it (boot 12:10-12:50),
#   close the container's Chrome, POST the one-off webhook (/root/temp/pc-oneoff-webhook.url), then switch off at once.
set -uo pipefail
export PATH="/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export HOME=/root
# Merged into movie-maker (2026-12): CODE = channel/ (scripts, prompts), DATA = data/channel/ (stories, logs).
# ROOT is the data folder, so story paths such as stories/<slug> stay relative to it.
CODE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
DATA="${CHANNEL_DATA:-$(dirname "$CODE")/data/channel}"
ROOT=$DATA
export CHANNEL_DATA="$DATA"                        # every helper below works on this channel
CHROOT="${CHANNELS_DIR:-$(dirname "$CODE")/data/channels}"
MAIN=1; { [ -e "$DATA/channel.json" ] || [ "$(dirname "$DATA")" = "$CHROOT" ]; } && MAIN=0      # 1 = hahakidstamil
DAILY=$DATA/daily
CODED=$CODE/jobs/daily
IG=$CODE/jobs/instagram; IGD=$DATA/instagram      # scripts / posted.log
YT=$CODE/jobs/youtube; YTD=$DATA/youtube          # scripts / uploads_ok.txt
W=/opt/claude-desktop/workspace
WEBHOOK_FILE=/root/temp/pc-evening-webhook.url
SWITCH_OFF=/root/desktop/switch-off.sh
DRY_RUN="${DRY_RUN:-0}"
# Channel settings and helpers (python -m channel); each call falls back to the old built-in value when it fails.
CHP="$(dirname "$CODE")"
ch() { PYTHONPATH="$CHP${PYTHONPATH:+:$PYTHONPATH}" python3 -m channel "$@"; }
chget() { local v; v=$(ch get "$1" "$2" 2>/dev/null) || v="$2"; echo "${v:-$2}"; }
# on | off (switched off) | unset (the channel has no account link there yet)
plat() { local v; v=$(ch platform "$1" 2>/dev/null); [ -n "$v" ] || { [ "$MAIN" = 1 ] && v=on || v=unset; }; echo "$v"; }
two_films() { local n; n=$(ch films-today "$DAY" 2>/dev/null); if [ -n "$n" ]; then [ "$n" = 2 ]; else [ "$(date -d "$DAY" +%u)" -ge 6 ]; fi; }
# REPOST_DAY (a rescheduled post, Channel > Posting): the film of that day, posting only what is still missing
DAY="${REPOST_DAY:-${DAY_OVERRIDE:-$(date +%F)}}"   # DAY_OVERRIDE only for dry-run tests
JOB="$DAILY/$DAY"
SLOT="${POST_SLOT:-evening}"
if [ "$SLOT" = noon ]; then
    FILMJOB="$JOB/film2"; EV="$JOB/noon"; WHAT="second film"; WHEN="for the 12:35 run"
    RUN_FROM="12:30"; RUN_UNTIL="13:35"; BOOT_FROM="12:10"; BOOT_TO="12:50"
    WEBHOOK_FILE=/root/temp/pc-oneoff-webhook.url
else
    SLOT=evening; FILMJOB="$JOB"; EV="$JOB/evening"; WHAT="film"; WHEN="this evening"
    RUN_FROM="00:00"; RUN_UNTIL="20:30"; BOOT_FROM="19:15"; BOOT_TO="19:35"
fi
# time windows from the settings (Channel > Schedule); the defaults are the constants above
read -r _a _b _c _d <<< "$(ch window "$SLOT" 2>/dev/null)"
[ -n "${_a:-}" ] && { RUN_FROM=$_a; RUN_UNTIL=$_b; BOOT_FROM=$_c; BOOT_TO=$_d; }
ONEOFF=0; [ "$SLOT" = noon ] && ONEOFF=1                    # one-off webhook and clean-stop path (the weekend post, and any repost)
if [ -n "${REPOST_AT:-}" ]; then ONEOFF=1; WEBHOOK_FILE=/root/temp/pc-oneoff-webhook.url; fi
WAKE=0                                                # Home Assistant wakes the PC for this channel's post
if [ "$MAIN" = 0 ]; then
    wf="${PC_WEBHOOK_DIR:-/root/temp}/pc-$(basename "$DATA")-webhook.url"
    if [ -s "$wf" ]; then WAKE=1; ONEOFF=1; WEBHOOK_FILE="$wf"; fi
fi
ALREADY=0
START=$(date +%s)
cd "$ROOT" || exit 1
mkdir -p "$EV"

log() { echo "$(date '+%F %T') $*" >> "$EV/status.log"; echo "$(date '+%F %T') $SLOT: $*" >> "$DAILY/status.log"; }

exec 9> "$DAILY/.lock-evening"
flock -n 9 || { echo "$(date '+%F %T') $SLOT: another posting run is active; not started" >> "$DAILY/status.log"; exit 0; }
if [ "$DRY_RUN" != 1 ]; then
    if [ -n "${REPOST_DAY:-}" ]; then for f in started finished; do [ -f "$EV/$f" ] && mv "$EV/$f" "$EV/$f.before-repost-$(date +%H%M%S)"; done; fi
    if [ -f "$EV/started" ]; then
        # posted earlier, then woken by Home Assistant for the usual time: nothing to post, but the PC must go off again
        if [ "$WAKE" = 1 ] && [ -f "$EV/finished" ] && [ "$(stat -c %Y "$EV/finished")" -lt "$(date -d "$(uptime -s)" +%s)" ]; then ALREADY=1
        else echo "$(date '+%F %T') $SLOT: $DAY already ran; not started again" >> "$DAILY/status.log"; exit 0; fi
    fi
    if [ -z "${FORCE_RUN:-}" ]; then
        if [ "$START" -ge "$(date -d "$DAY $RUN_UNTIL" +%s)" ] || [ "$START" -lt "$(date -d "$DAY $RUN_FROM" +%s)" ]; then
            echo "$(date '+%F %T') $SLOT: catch-up start outside $RUN_FROM-$RUN_UNTIL (PC switched on late); skipped" >> "$DAILY/status.log"; exit 0
        fi
        if [ "$SLOT" = noon ] && ! two_films; then
            echo "$(date '+%F %T') noon: not a Saturday or Sunday; skipped" >> "$DAILY/status.log"; exit 0
        fi
    fi
    [ "$ALREADY" = 1 ] || date '+%F %T' > "$EV/started"
fi

# Did Home Assistant power the PC on for this run? (boot between 19:15 and 19:35 today; 12:10 and 12:50 for noon)
BOOT=$(date -d "$(uptime -s)" +%s)
if [ -n "${REPOST_AT:-}" ]; then
    RA=$(date -d "${REPOST_AT/T/ }" +%s); if [ "$BOOT" -ge $((RA - 1500)) ] && [ "$BOOT" -le $((RA + 300)) ]; then HA_BOOT=1; else HA_BOOT=0; fi
elif [ "$BOOT" -ge "$(date -d "$DAY $BOOT_FROM" +%s)" ] && [ "$BOOT" -le "$(date -d "$DAY $BOOT_TO" +%s)" ]; then HA_BOOT=1; else HA_BOOT=0; fi
[ -n "${FORCE_HA_BOOT:-}" ] && HA_BOOT="$FORCE_HA_BOOT"
[ "$MAIN" = 1 ] || [ "$WAKE" = 1 ] || HA_BOOT=0       # another channel switches the PC off only when it was woken for it
log "START (boot $(uptime -s), HA boot: $([ $HA_BOOT = 1 ] && echo yes || echo no)$([ "$DRY_RUN" = 1 ] && echo ', DRY RUN'))"

notify_and_power_off() {   # <status> [detail]
    local status="$1" detail="${2:-}" body url i sent=0
    if [ "$HA_BOOT" != 1 ]; then log "PC was not switched on by Home Assistant $WHEN: no notify, no power-off"; return 0; fi
    # other running or imminent jobs first (channel/power.py)
    if [ "$DRY_RUN" != 1 ]; then ch power-wait 2>> "$EV/run.log" | while IFS= read -r l; do log "$l"; done; fi
    if [ "$status" = success ]; then body='{"status":"success"}'
    else body=$(python3 -c 'import json,sys; print(json.dumps({"status":"failed","detail":sys.argv[1][:120]}))' "$detail"); fi
    url=$(head -1 "$WEBHOOK_FILE" 2>/dev/null)
    [ -n "$url" ] || { log "$SLOT webhook URL missing ($WEBHOOK_FILE); not notifying, not powering off"; return 1; }
    if [ "$DRY_RUN" = 1 ]; then log "(dry run) would POST $body to the $SLOT webhook ($WEBHOOK_FILE), then run $SWITCH_OFF"; return 0; fi
    if [ "${ONEOFF:-0}" = 1 ]; then
        # one-off webhook: the plug switches off 1 minute after Home Assistant gets the call (see oneoff_done.sh), so
        # close the container's Chrome first, then notify, then shut down at once
        log "closing the container's Chrome cleanly, then notifying Home Assistant (one-off webhook) and powering off"
        /usr/local/sbin/claude-desktop-clean-stop.sh
        sync
    fi
    for i in $(seq 1 10); do
        if curl -sf -m 10 -X POST -H "Content-Type: application/json" -d "$body" "$url" > /dev/null; then
            log "Home Assistant notified ($body), attempt $i"; sent=1; break
        fi
        log "notify attempt $i failed, retrying in 30 s"; sleep 30
    done
    [ "$sent" = 1 ] || log "Home Assistant notify FAILED 10 times; the plug stays on"
    if [ "${ONEOFF:-0}" = 1 ]; then sync; log "powering off: $SWITCH_OFF"; bash "$SWITCH_OFF"; return 0; fi
    sync; sleep 10
    log "closing the container's Chrome cleanly, then powering off: $SWITCH_OFF"
    /usr/local/sbin/claude-desktop-clean-stop.sh
    sync
    bash "$SWITCH_OFF"
}

finish() {   # <status> [detail]
    declare -F browser_down > /dev/null && browser_down      # before the lock is released
    [ "${CHANNEL_BROWSER_HELD:-0}" = 1 ] && flock -u 8       # another channel may use the browser now
    if [ "$1" != success ]; then
        [ -n "${PRE_WHY:-}" ] && [ -n "${PRE_BLOCK// /}" ] && set -- "$1" "${2:-} [account check: ${PRE_WHY}]"
        [ -n "${HEAL_NOTE:-}" ] && set -- "$1" "${2:-} [the self-heal gave up:${HEAL_NOTE}]"
        set -- "$1" "${2:-} (retry or reschedule it from the Channel tab, Posting)"
    elif [ -n "${PRE_FAIL:-}" ]; then set -- "$1" "${2:-} (account check was not ready for: ${PRE_FAIL})"; fi
    if [ "$1" = success ]; then log "DONE ${SLUG:-}: ${2:-}"; else log "FAILED: $2"; fi
    [ "$DRY_RUN" = 1 ] || date '+%F %T' > "$EV/finished"
    # Discord DM through Hermes Focus, with the posted links, or the failure and haul-server links to the files for
    # posting by hand (user's request 2026-11-27). Never blocks the power-off.
    if [ "$DRY_RUN" != 1 ] || [ -n "${NOTIFY_TEST:-}" ]; then
        timeout 1800 bash "$CODE/jobs/notify/notify.sh" "$SLOT" "$1" "${2:-}" "${SLUG:-}" "$EV/status.log" < /dev/null
        log "discord: $(tail -1 "$DATA/notify/notify.log" 2>/dev/null | cut -c21-)"
    fi
    notify_and_power_off "$@"
    exit 0
}

if [ "$ALREADY" = 1 ]; then log "already posted earlier today; only switching the PC off"; notify_and_power_off success; exit 0; fi

# Paused from the dashboard (Channel > Overview): post nothing; on a Home Assistant boot still end like a normal run (notify, power off)
if [ "$DRY_RUN" != 1 ] && [ -z "${REPOST_DAY:-}" ] && [ "$(chget paused.$SLOT false)" = true ]; then
    log "paused from the dashboard; skipped"
    date '+%F %T' > "$EV/finished"
    notify_and_power_off success
    exit 0
fi

# 1. Today's film
if [ "$MAIN" = 0 ]; then
    [ "$(plat instagram)" = on ] || [ "$(plat youtube)" = on ] || finish failed "no Instagram or YouTube link is set for this channel (Channel > Settings)"
    [ -s "$FILMJOB/slug" ] || [ "$DRY_RUN" = 1 ] || ch next-film "$DAY" "$SLOT" >> "$EV/run.log" 2>&1
    if [ ! -s "$FILMJOB/slug" ]; then
        # a channel that makes its own films (Schedule > Make a film): its film may simply not exist yet (the first day); that is no failure,
        # unless today's film job failed, which is reported with its reason
        mk="$DATA/daily/$DAY/make/status.log"
        mkfail=$(grep -h ' FAILED: ' "$mk" 2>/dev/null | tail -1 | sed 's/^.* FAILED: //' | cut -c1-200)
        [ -n "$mkfail" ] && finish failed "today's film could not be made: $mkfail"
        if [ "$(chget making.when off)" != off ]; then
            log "nothing to post: no film is waiting yet (this channel makes its next one after hahakidstamil's morning job or at its film time); skipped"
            [ "$DRY_RUN" = 1 ] || date '+%F %T' > "$EV/finished"
            notify_and_power_off success
            exit 0
        fi
        finish failed "no film is waiting in this channel (Channel > Films)"
    fi
    WHAT="film"
fi
SLUG="$(tr -d ' \n\r' < "$FILMJOB/slug" 2>/dev/null)"
if [ -z "$SLUG" ] || ! grep -q "DAY DONE $SLUG" "$FILMJOB/status.log" 2>/dev/null || [ ! -f "stories/$SLUG/clips/film.mp4" ]; then
    finish failed "no finished $WHAT from this morning's job"
fi
STORY="stories/$SLUG"
log "today's $WHAT: $STORY"
if [ "$DRY_RUN" = 1 ]; then
    wh=""; [ "$(plat instagram)" = on ] && wh="the Instagram Reel"; [ "$(plat youtube)" = on ] && wh="${wh:+$wh and }the YouTube Short"
    log "(dry run) would run the SEO pass, heal the container, check the extension, post ${wh:-nothing (no platform is on)}"
    finish success "dry run"
fi

for i in $(seq 1 20); do
    ping -c1 -W2 192.168.0.245 >/dev/null 2>&1 && curl -s -m 10 -o /dev/null https://www.youtube.com && break
    [ "$i" = 20 ] && finish failed "network not ready"
    sleep 30
done

# 2. SEO pass (Opus 5.5, no browser)
if [ "$(chget posting.seo "$([ "$MAIN" = 1 ] && echo true || echo false)")" = true ]; then
sed -e "s#{{JOB}}#${FILMJOB#"$ROOT"/}#g" "$CODED/prompt_seo.md" > "$EV/prompt_seo.md"
cp "$STORY/youtube.md" "$EV/youtube.md.before-seo"
if [ "$(chget llm.reviewer.backend claude)" = dsh ]; then
    log "seo: dsh (local model) is checking the kit's SEO keywords"
    ch agent-run reviewer "$EV/prompt_seo.md" "$EV/dsh_seo" 1800 || log "seo pass failed; posting with the kit as written"
else
log "seo: Claude is checking the kit's SEO keywords"
timeout 1800 claude -p "$(cat "$EV/prompt_seo.md")" --model "$(chget llm.reviewer.model claude-opus-5-5)" --effort "$(chget llm.reviewer.effort high)" --permission-mode dontAsk \
    --allowedTools "Bash,Read,Write,Edit,Glob,Grep,WebSearch,WebFetch" \
    --disallowedTools "Bash(rm:*),Bash(git:*),Bash(ssh:*),Bash(scp:*),Bash(systemctl:*),Bash(shutdown:*),Bash(poweroff:*),Bash(upsmon:*),Bash(curl:*),Bash(docker:*)" \
    --output-format stream-json --verbose > "$EV/claude_seo.jsonl" 2> "$EV/claude_seo.err" < /dev/null \
    || log "seo pass failed; posting with the kit as written"
fi
fi
grep -q "^## SEO keywords" "$STORY/youtube.md" && log "$(grep 'seo: ' "$FILMJOB/status.log" | tail -1 | sed 's/^.*seo: /seo: /' | cut -c1-200)"

# 2b. One channel at a time in the browser: from here to the end no other channel may switch the accounts (channel/browser.py uses the same lock)
mkdir -p "$CHROOT"; exec 8>> "$CHROOT/browser-account.lock"
if ! flock -n 8; then
    log "browser: waiting for another channel or account task to finish with it"
    flock -w 10800 8 || finish failed "the browser stayed busy with another channel for 3 hours"
fi
export CHANNEL_BROWSER_HELD=1
ch hold-note browser 2>> "$EV/run.log" || true
# A stopped browser container is started for this run and stopped again when the run is over (one that was running stays on)
BROWSER_STARTED=0
browser_down() { [ "${BROWSER_STARTED:-0}" = 1 ] || return 0; BROWSER_STARTED=0; log "browser: work is over; stopping the container again"; ch browser-down 2>> "$EV/run.log"; }
trap browser_down EXIT
if [ "$(ch browser-up 2>> "$EV/run.log")" = started ]; then BROWSER_STARTED=1; log "browser: the container was stopped; started it"; fi

# 3. Container and extension
container_ok() {
    [ "$(docker inspect -f '{{.State.Running}} {{.State.Restarting}}' claude-desktop 2>/dev/null)" = "true false" ] &&
    docker exec claude-desktop getent hosts www.youtube.com >/dev/null 2>&1
}
if ! container_ok; then
    # at boot it can crash-loop because it started before the network was up: a plain restart (keeps the container
    # and the extension's sign-in) is tried first; recreate only if that does not help
    log "claude-desktop container not healthy; restarting it"
    docker restart claude-desktop >> "$EV/run.log" 2>&1; sleep 45
fi
if ! container_ok; then
    log "claude-desktop container still not healthy; recreating it (logins are kept in its volume)"
    (cd /opt/claude-desktop && docker compose up -d --force-recreate --no-build) >> "$EV/run.log" 2>&1
    sleep 45
    container_ok || finish failed "claude-desktop container still not healthy after recreate"
fi
docker exec -u root claude-desktop sh -c 'command -v xclip >/dev/null || (apt-get update -qq && apt-get install -y -qq xclip)' >> "$EV/run.log" 2>&1
sleep 20
# The extension can take minutes to connect after a boot (26 Nov: the network came up at ~19:27, one test at 19:30
# found no browser, yet it connected by itself later without a new sign-in). So test up to 6 times, 90 s apart,
# and restart the container (keeps the sign-in) before the 4th try.
DEV=$(chget accounts.browser.device_id 8448602a-89a2-46e0-b137-b07071de9069)
ext_check() {
    docker exec -e DEV="$DEV" -w /home/agent/workspace claude-desktop sh -c 'timeout 240 /home/agent/.local/bin/claude --chrome --model claude-sonnet-5-5 -p "Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId $DEV); never use the Windows browser. Read-only connection test: call tabs_context_mcp once (create a tab group if needed). Reply with exactly CONNECTED and the selected browser OS, or NOT_CONNECTED and the error text. Do not open or change any page." --allowedTools "mcp__claude-in-chrome__*" 2>&1 | tail -3'
}
POSTER=$(chget llm.poster.backend claude)      # claude = Claude-in-Chrome extension (X control as the fallback) | dsh = local model with Playwright tools
connected=0
[ "$POSTER" = dsh ] || for try in 1 2 3 4 5 6; do
    if [ "$try" = 4 ]; then
        log "extension still not connected after 3 tries; restarting the claude-desktop container"
        docker restart claude-desktop >> "$EV/run.log" 2>&1; sleep 60
    fi
    CHECK=$(ext_check)
    echo "try $try: $CHECK" >> "$EV/run.log"
    echo "$CHECK" | grep -q "^CONNECTED" && { connected=1; break; }
    log "extension not connected yet (try $try of 6)"
    [ "$try" -lt 6 ] && sleep 90
done
# No extension: post anyway with X control (Claude in the container drives the same Chrome with xdotool +
# screenshots, workspace/xcontrol_run.sh; user's request 2026-11-27). Only fail if Chrome itself is not there.
export CHROME_MODE=ext
if [ "$POSTER" = dsh ]; then
    export CHROME_MODE=dsh
    log "browser: dsh (local model; Playwright tools attached to the container's Chrome; no extension needed)"
elif [ "$connected" = 1 ]; then
    log "extension connected to the container's Chrome"
else
    xp=$(docker exec claude-desktop sh /home/agent/workspace/x_prep.sh 2>&1 | tail -1)
    [ "$xp" = OK ] || finish failed "Claude-in-Chrome not connected after 6 tries, and no Chrome window for X control ($xp)"
    export CHROME_MODE=x
    log "extension not connected after 6 tries; posting with X control (xdotool + screenshots) instead (sign in to the extension at http://192.168.0.207:6080 to restore it)"
fi

# 3b. Account check (Channel > Posting): is the browser on this channel's Instagram profile, YouTube channel and Pinterest board, and allowed to
# post? If another account is open it switches to the right one (accounts that are already signed in only). With several channels in one
# browser an account that is wrong or could not be confirmed blocks that platform; other findings are only reported, unless
# accounts.preflight.enforce is on.
PRE_FAIL=""; PRE_BLOCK=""; PRE_WHY=""
SHARED=$(ch info 2>/dev/null | awk '{print $3}'); SHARED=${SHARED:-shared}
if [ "$SHARED" = shared ] || [ "$MAIN" = 0 ] || [ "$(chget accounts.preflight.enabled true)" = true ]; then
    log "preflight: checking the accounts in the browser"
    pf=$(CHROME_MODE=$CHROME_MODE timeout 2700 env PYTHONPATH="$CHP" python3 -m channel preflight 2>> "$EV/run.log"); echo "$pf" >> "$EV/run.log"
    PRE_FAIL=$(echo "$pf" | awk '/^FAIL/{print $2}' | tr '\n' ' ' | sed 's/ $//')
    PRE_BLOCK=$(echo "$pf" | awk '/^BLOCK/{print $2}' | tr '\n' ' ' | sed 's/ $//')
    if [ "$SHARED" = shared ] || [ "$MAIN" = 0 ]; then     # no answer at all for a platform is not a pass
        for p in instagram youtube pinterest; do
            if [ "$(plat $p)" = on ] && ! echo "$pf" | grep -q -E "^(OK|FAIL) $p( |\$)"; then PRE_FAIL="${PRE_FAIL:+$PRE_FAIL }$p"; PRE_BLOCK="${PRE_BLOCK:+$PRE_BLOCK }$p"; fi
        done
    fi
    if [ -n "$PRE_FAIL" ]; then
        log "preflight: NOT READY: $(echo "$pf" | grep '^FAIL' | tr '\n' ';' | cut -c1-300)"
        if [ -n "$PRE_BLOCK" ]; then PRE_WHY=$(echo "$pf" | grep '^FAIL' | sed 's/^FAIL //' | tr '\n' ';' | cut -c1-240); PRE_WHY=${PRE_WHY:-no answer for $PRE_BLOCK}; log "preflight: nothing is posted to: $PRE_BLOCK"
        else log "preflight: only a warning (Channel > Settings can make it block posting); posting goes ahead"; fi
    else
        echo "$pf" | grep -q '^OK .*switched to' && log "preflight: switched the browser to this channel's account"
        log "preflight: all accounts ready"
    fi
fi

hook=$(grep -m1 '^Title overlay:' "$STORY/youtube.md" | sed 's/^Title overlay:[[:space:]]*//; s/`//g')
[ -n "$hook" ] || hook=$(python3 -c "import re,sys; t=re.search(r'^1\. \`(.*?)\`', open(sys.argv[1],encoding='utf-8').read(), re.M); print(t.group(1).split('|')[0].split('!')[0].strip()[:24] + '!' if t else '')" "$STORY/youtube.md")
if [ "$(chget branding.title kit)" = llm ] && ! grep -q '^Title overlay:' "$STORY/youtube.md"; then
    llmhook=$(timeout 600 env PYTHONPATH="$CHP" python3 -m channel title "$SLUG" 2>> "$EV/run.log" | tail -1)
    [ -n "$llmhook" ] && { hook="$llmhook"; log "title: written by the title model: $hook"; }
fi
# add_title.py and make_thumb.py overwrite yt/<slug>.mp4 and yt/<slug>_thumb.jpg from the current film and hook
python3 "$YT/add_title.py" "$SLUG" "$hook" < /dev/null >> "$EV/run.log" 2>&1 || cp "$STORY/clips/film.mp4" "$W/yt/$SLUG.mp4"
python3 "$YT/make_thumb.py" "$SLUG" "$hook" < /dev/null >> "$EV/run.log" 2>&1
python3 "$YT/kit_meta.py" "$SLUG" >> "$EV/run.log" 2>&1 || finish failed "kit_meta could not read the kit"
chown -R 1000:1000 "$W/yt" "$W/ytmeta"
ok_ig=0; ok_yt=0; ok_pin=0; ig_url=""; yt_url=""; pin_url=""; HEAL_NOTE=""
PINLOG="$DATA/pinterest-posted.log"; PJ="$CODE/jobs/pinterest"
blocked() { case " $PRE_BLOCK " in *" $1 "*) log "$1: skipped, the account check failed (Channel > Posting)"; return 0;; esac; return 1; }

# 4a. Instagram Reel
post_ig() {
case "$(plat instagram)" in off) ok_ig=1; log "instagram: switched off in the settings; skipped"; return 0;; unset) ok_ig=1; log "instagram: skipped, no account link is set"; return 0;; esac
blocked instagram && return 1
if grep -q " $SLUG https://www.instagram.com" "$IGD/posted.log"; then
    ok_ig=1; ig_url=$(grep " $SLUG https://www.instagram.com" "$IGD/posted.log" | tail -1 | awk '{print $4}'); log "instagram: already posted $ig_url"
else
    log "instagram: posting the Reel"
    bash "$IG/post_ig.sh" "$SLUG" > "$EV/ig.log" 2>&1
    ig_url=$(grep " $SLUG https://www.instagram.com" "$IGD/posted.log" | tail -1 | awk '{print $4}')
    if [ -n "$ig_url" ]; then ok_ig=1; log "instagram: posted $ig_url"; else log "instagram: FAILED (see evening/ig.log)"; fi
fi
}

# 4b. YouTube Short
# dsh: the browser tool moves a file over DevTools, 50 MB at most (found 2026-12-12), so upload a copy under 45 MB (same picture, lower bitrate than the
# full file). Prints "<slug> <url>" or "<slug> FAILED (<why>)", the same as up_one_v2.sh.
dsh_upload() {
    local small="$W/yt_dsh/$SLUG.mp4" crf F="yt_upload_$SLUG" id res
    mkdir -p "$W/yt_dsh"
    for crf in 20 23 26 29 32; do
        ffmpeg -nostdin -v error -y -i "$W/yt/$SLUG.mp4" -c:v libx264 -preset medium -crf $crf -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart "$small" || { echo "$SLUG FAILED (re-encode for the browser tool failed)"; return; }
        [ "$(stat -c %s "$small")" -lt 45000000 ] && break
    done
    [ "$(stat -c %s "$small")" -lt 50000000 ] || { echo "$SLUG FAILED (copy still over 50 MB)"; return; }
    ch task dsh-upload "$SLUG" > "$W/$F.md" 2>> "$EV/run.log" || { echo "$SLUG FAILED (no YouTube channel id)"; return; }; chown 1000:1000 "$W/$F.md" "$small" 2>/dev/null
    [ -f "$W/$F.out" ] && mv "$W/$F.out" "$W/$F.out.old-$(date +%H%M%S)"      # a stale report must not be read as this run's
    CHROME_MODE=dsh bash "$YT/chrome_run.sh" "$F" 1800
    cat "$W/$F.out" >> "$EV/run.log" 2>/dev/null
    id=$(tr -d '`*' < "$W/$F.out" 2>/dev/null | grep -o -m1 -E 'UPLOAD_ID [A-Za-z0-9_-]{11}' | awk '{print $2}')
    if [ -n "$id" ]; then echo "$SLUG https://youtube.com/shorts/$id"; else echo "$SLUG FAILED (dsh upload gave no video id; see $F.out)"; fi
}

post_yt() {
case "$(plat youtube)" in off) ok_yt=1; log "youtube: switched off in the settings; skipped"; return 0;; unset) ok_yt=1; log "youtube: skipped, no account link is set"; return 0;; esac
blocked youtube && return 1
if grep -q " $SLUG https://youtube.com/shorts/" "$YTD/uploads_ok.txt"; then
    ok_yt=1; yt_url=$(grep " $SLUG https://youtube.com/shorts/" "$YTD/uploads_ok.txt" | tail -1 | awk '{print $3}'); log "youtube: already posted $yt_url"
else
    YTID=$(ch get accounts.youtube.channel_id 2>/dev/null)
    if [ -z "$YTID" ] && [ "$MAIN" = 0 ]; then log "youtube: FAILED, the channel id is not known yet (run Check accounts now in Channel > Posting)"; return 1; fi
    while docker exec claude-desktop pgrep -f "claude --chrome( |$)|xcontrol_run" >/dev/null 2>&1; do sleep 30; done
    if [ "${SKIP_UPLOAD:-0}" = 1 ]; then
        up="(upload skipped: the video was already uploaded as a draft)"
    else
        if [ "$CHROME_MODE" = dsh ]; then up=$(dsh_upload); else up=$(docker exec -u agent claude-desktop sh /home/agent/workspace/up_one_v2.sh "$SLUG" "$YTID" 2>&1 | tail -1); fi
    fi
    echo "$up" >> "$EV/run.log"
    vid=$(echo "$up" | grep -o -E 'shorts/[A-Za-z0-9_-]{11}|youtu\.be/[A-Za-z0-9_-]{11}' | head -1 | sed 's#.*/##')
    if [ -z "$vid" ]; then
        # The upload usually still worked (Studio saved it as Private; the link just was not shown yet). Have Claude
        # find the newest draft with the placeholder title and report its ID, instead of uploading a second copy.
        log "youtube: no link from the upload ($up); Claude is looking for the draft in Studio"
        F="yt_find_$SLUG"
        ch task yt-find "$SLUG" > "$W/$F.md" 2>> "$EV/run.log"
        chown 1000:1000 "$W/$F.md"
        bash "$YT/chrome_task_retry.sh" "$F"
        cat "$W/$F.out" >> "$EV/run.log"
        vid=$(tr -d '`*' < "$W/$F.out" | grep -o -m1 -E '^VIDEO_ID [A-Za-z0-9_-]{11}' | awk '{print $2}')
    fi
    if [ -z "$vid" ]; then
        log "youtube: upload FAILED ($up; the draft was not found in Studio either)"
    else
        log "youtube: uploaded $vid as Private; Claude is filling in the details"
        T="yt_evening_$SLUG"
        ch task yt-details "$SLUG" "$vid" > "$W/$T.md" 2>> "$EV/run.log"
        chown 1000:1000 "$W/$T.md"
        bash "$YT/chrome_task_retry.sh" "$T"
        cat "$W/$T.out" >> "$EV/run.log"
        if grep -q -i "public" "$W/$T.out" && grep -q "VIDEO_URL" "$W/$T.out"; then
            ok_yt=1; yt_url="https://youtube.com/shorts/$vid"
            echo "$DAY $SLUG $yt_url (public $(date '+%d %b %H:%M'), $SLOT job)" >> "$YTD/uploads_ok.txt"
            log "youtube: published $yt_url"
            grep -q "AUDIENCE_OVERRIDDEN" "$W/$T.out" && log "NOTE: YouTube itself set this video to made for kids (comments and some recommendations are off)"
        else
            log "youtube: details/publish step did not confirm Public (video $vid stays Private; see evening/run.log)"
        fi
    fi
fi
}

# 4c. Pinterest: a Pin that sends viewers to the YouTube Short (teaser video ending on "முழு கதை யூடியூப்ல!",
#     title/description/link pointing to YouTube; jobs/pinterest/pin_prepare.py + pin_run.sh)
post_pin() {
if [ "$(plat pinterest)" != on ]; then ok_pin=1; log "pinterest: switched off in the settings; skipped"; return 0; fi
blocked pinterest && return 1
if grep -q " $SLUG https://in.pinterest.com" "$PINLOG" 2>/dev/null; then
    ok_pin=1; pin_url=$(grep " $SLUG https://in.pinterest.com" "$PINLOG" | tail -1 | awk '{print $4}'); log "pinterest: already pinned $pin_url"
elif [ -z "$yt_url" ]; then
    log "pinterest: skipped (no YouTube video to send viewers to)"; [ "$(plat youtube)" != on ] && ok_pin=1
else
    if row=$(python3 "$PJ/pin_prepare.py" "$SLUG" "${yt_url##*/}" short 2>> "$EV/run.log"); then
        printf '%s\n' "$row" > "$EV/pin_row.tsv"
        log "pinterest: Claude is creating the Pin"
        bash "$PJ/pin_run.sh" "pin_evening_$SLUG" "$EV/pin_row.tsv"
        pin_url=$(grep " $SLUG https://in.pinterest.com" "$PINLOG" | tail -1 | awk '{print $4}')
        if [ -n "$pin_url" ]; then ok_pin=1; log "pinterest: pinned $pin_url"; else log "pinterest: FAILED (see pinterest/status.log)"; fi
    else
        log "pinterest: could not prepare the Pin (video not public yet?)"
    fi
fi
}

# Self-heal (Channel > Settings > Posting safety): after a failed platform the healer LLM picks one safe action from a fixed list
# (check whether the post exists, close a dialog, restart the container, use X control, ...); this loop runs the platform's block again.
# It never touches CAPTCHAs, passwords or 2-step pages: those end the loop and are reported to the owner.
refresh_urls() {
    ig_url=$(grep " $SLUG https://www.instagram.com" "$IGD/posted.log" 2>/dev/null | tail -1 | awk '{print $4}')
    yt_url=$(grep " $SLUG https://youtube.com/shorts/" "$YTD/uploads_ok.txt" 2>/dev/null | tail -1 | awk '{print $3}')
    pin_url=$(grep " $SLUG https://in.pinterest.com" "$PINLOG" 2>/dev/null | tail -1 | awk '{print $4}')
}
heal_loop() {   # <platform> <ok variable> <function>
    local plat="$1" okvar="$2" fn="$3" attempt=0 max line
    max=$(chget heal.max_attempts 3)
    while :; do
        "$fn"
        [ "${!okvar}" = 1 ] && return 0
        [ "$DRY_RUN" = 1 ] && return 1
        { [ "$(chget heal.enabled true)" = true ] && [ "$attempt" -lt "$max" ]; } || return 1
        attempt=$((attempt+1))
        line=$(CHROME_MODE=$CHROME_MODE timeout 3600 env PYTHONPATH="$CHP" python3 -m channel heal "$DAY" "$SLOT" "$plat" "$SLUG" "$attempt" 2>> "$EV/run.log" | tail -1)
        echo "$line" >> "$EV/run.log"; log "heal $plat (attempt $attempt): ${line:-no answer}"
        case "$line" in
            "HEAL healed") printf -v "$okvar" '%s' 1; refresh_urls; log "$plat: healed (the post is live)"; return 0;;
            "HEAL retry"*)
                case "$line" in *x_mode*) export CHROME_MODE=x;; esac
                case "$line" in *skip_upload*) export SKIP_UPLOAD=1;; esac
                case " $PRE_BLOCK " in *" $plat "*) if CHROME_MODE=$CHROME_MODE timeout 2700 env PYTHONPATH="$CHP" python3 -m channel preflight "$plat" --force >> "$EV/run.log" 2>&1; then PRE_BLOCK=$(echo " $PRE_BLOCK " | sed "s/ $plat / /"); fi;; esac;;
            "HEAL give_up"*) HEAL_NOTE="$HEAL_NOTE $plat: ${line#HEAL give_up };"; return 1;;
            *) return 1;;
        esac
    done
}
heal_loop instagram ok_ig post_ig
heal_loop youtube ok_yt post_yt
heal_loop pinterest ok_pin post_pin

miss=""; [ "$ok_ig" = 1 ] || miss="$miss instagram"; [ "$ok_yt" = 1 ] || miss="$miss youtube"; [ "$ok_pin" = 1 ] || miss="$miss pinterest"
[ "$CHROME_MODE" = x ] && via=" (via X control)" || via=""
if [ -z "$miss" ]; then
    said="instagram $ig_url, youtube $yt_url, pinterest $pin_url"
    [ "$MAIN" = 1 ] || said=$(for x in "instagram $ig_url" "youtube $yt_url" "pinterest $pin_url"; do [ -n "${x#* }" ] && printf '%s, ' "$x"; done | sed 's/, $//')
    finish success "$said$via"
else finish failed "not posted:$miss$via"; fi
