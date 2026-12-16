#!/bin/bash
# run_daily.sh — the daily 04:00 film (user's request 2026-11-22). Started by hahakids-daily-film.timer.
#   1. take the next ready-made film from the story queue (user's request 2026-11-30: story_queue.py, queue/NN-<slug>/,
#      plan and kit already in stories/<slug>/, written ahead by Claude in a session with the user) and check it with
#      check_plan.py, the 40-75 s rule and check_hook.py. No model writes a story at 04:00 any more. An empty queue fails
#      the day ("story queue is empty") with the usual Discord message. STORY_SOURCE=opus runs the old way instead:
#      headless Claude plans a Short (prompt_plan.md), a Tamil check, and the hook gate with up to two repair runs;
#   2. render with the 2-pass MiniMax H3 workflow at native 1080x1920 (clips <= 243 frames, unlocked LoRA off);
#   2b. listen_check.py transcribes every clip (speech recognition on the CPU) and writes stories/<slug>/listen.md:
#      which scripted lines were heard, unclear or not heard. A report only; it never fails the day;
#   3. headless Claude reviews the frames; 4. copy film, kit and review to the 245 server (checksums verified);
#   5. wait for any other hahakids-* timer due before the deadline (e.g. a scheduled Instagram post);
#   6. ONLY when Home Assistant powered the PC on this morning (boot after 03:50 today): POST the HA webhook
#      (/root/temp/pc-agent-notify-home-assistant.md) with success or failed, then /root/desktop/switch-off.sh.
#      HA cuts the plug 5 minutes after the webhook. If the PC was already on, nothing is sent and it stays on.
# No fixed deadline (user 2026-11-22): a step runs as long as it shows progress (files in the job / story folder change,
# or the GPU is busy while rendering). A step with no progress for STALL_MIN minutes (default 45) is stopped and the
# run fails. Claude usage-limit waits count as progress for up to USAGE_WAIT_H hours (default 6).
# On failure the HA run still notifies "failed" and powers off.
# Saturday and Sunday (user's request 2026-11-28): TWO films. After film 1 is copied, this script runs itself again
# with FILM2=1 in <date>/film2 (same plan, checks, render, review and copy; no notify, no power-off). Film 1 is posted
# at 19:30 as usual; film 2 at 12:35 by hahakids-noon-post.timer (post_evening.sh with POST_SLOT=noon). The Discord
# message, the Home Assistant webhook and the power-off come once, after both films.
# The frame review (and the old STORY_SOURCE=opus planning) uses Opus 5.5 (claude-opus-5-5) at high effort (user
# 2026-11-24: Fable needs paid usage credits).
# Status: data/channel/daily/status.log and data/channel/daily/<date>/status.log.
# Test:   DRY_RUN=1 bash run_daily.sh   (no Claude, no render, no copy, no webhook, no power-off; prints the steps)
set -uo pipefail
export PATH="/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export HOME=/root
export RENDERER=2pass PLAN_MAX_FRAMES=243 VIDEO_UNLOCK_LORA=   # never the unlocked LoRA (user rule 2026-11-20)
# Merged into movie-maker (2026-12): CODE = channel/ (scripts, prompts), DATA = data/channel/ (stories, queue, logs).
# ROOT is the data folder: story paths such as stories/<slug> are relative to it, as they were in the old repo.
CODE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
DATA="${CHANNEL_DATA:-$(dirname "$CODE")/data/channel}"
ROOT=$DATA
DAILY=$DATA/daily
CODED=$CODE/jobs/daily
CHROOT="${CHANNELS_DIR:-$(dirname "$CODE")/data/channels}"   # shared by all channels: film.lock (one film at a time), browser lock
NOTIFY_DOC=/root/temp/pc-agent-notify-home-assistant.md
SWITCH_OFF=/root/desktop/switch-off.sh
HOST=root@192.168.0.245
REMOTE_BASE=/storage/ChaosWares2/Videos/tamil-stories
DRY_RUN="${DRY_RUN:-0}"
STORY_SOURCE="${STORY_SOURCE:-queue}"   # queue: ready-made films from story_queue.py; opus: headless Claude plans one
ENTRY=""                                # the queue entry this run renders
LISTEN=""                               # one-line result of listen_check.py
DAY="$(date +%F)"
JOB="${JOB_OVERRIDE:-$DAILY/$DAY}"
FILM2="${FILM2:-}"            # set by this script itself when it runs again for the weekend's second film
TAG=""; [ -n "$FILM2" ] && TAG="film 2: "
# Channel settings and helpers (python -m channel): every call falls back to the old built-in value when it fails, so a broken
# settings file can never stop the day.
ch() { PYTHONPATH="$(dirname "$CODE")${PYTHONPATH:+:$PYTHONPATH}" python3 -m channel "$@"; }
chget() { local v; v=$(ch get "$1" "$2" 2>/dev/null) || v="$2"; echo "${v:-$2}"; }
REVIEW_EFFORT=$(chget llm.reviewer.effort high); export REVIEW_EFFORT   # effort of the claude runs (review, and the old opus planning)
# two films a day (Saturday and Sunday by default; Channel > Schedule changes it)
weekend() {
    local n; n=$(ch films-today "$DAY" 2>/dev/null)
    if [ -n "$n" ]; then [ "$n" = 2 ] || [ -n "${FORCE_FILM2:-}" ]
    else [ "$(date -d "$DAY" +%u)" -ge 6 ] || [ -n "${FORCE_FILM2:-}" ]; fi
}
read -r _rf RUN_UNTIL BOOT_FROM BOOT_TO <<< "$(ch window film 2>/dev/null)"
RUN_UNTIL=${RUN_UNTIL:-05:00}; BOOT_FROM=${BOOT_FROM:-03:50}; BOOT_TO=${BOOT_TO:-04:30}   # start allowed until / HA boot window
START=$(date +%s)
STALL=$(( ${STALL_MIN:-45} * 60 ))
USAGE_WAIT=$(( ${USAGE_WAIT_H:-6} * 3600 ))
SSH=(-o BatchMode=yes -o ConnectTimeout=15)
cd "$ROOT" || exit 1
mkdir -p "$JOB"

log() { echo "$(date '+%F %T') ${TAG}$*" | tee -a "$JOB/status.log" >> "$DAILY/status.log"; }
SLUG=""
# newest change (epoch s) in the job folder and, once known, the story folder
last_change() {
    local d=("$JOB"); [ -n "$SLUG" ] && [ -d "$ROOT/stories/$SLUG" ] && d+=("$ROOT/stories/$SLUG")
    find "${d[@]}" -type f -printf '%T@\n' 2>/dev/null | sort -n | tail -1 | cut -d. -f1
}
gpu_busy() { local u; u=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1); [ "${u:-0}" -ge 30 ]; }
# progress_watch <label> <gpu 0|1> <cmd...>: run cmd; stop it if nothing changes for STALL seconds (with gpu=1, a busy GPU
# also counts as progress). Returns the command's exit status, or 124 when stopped for no progress.
progress_watch() {
    local label="$1" gpu="$2"; shift 2
    setsid "$@" & local pid=$! seen now lc
    seen=$(date +%s)
    while kill -0 "$pid" 2>/dev/null; do
        sleep 60; now=$(date +%s); lc=$(last_change); lc=${lc:-0}
        [ "$lc" -gt "$seen" ] && seen=$lc
        [ "$gpu" = 1 ] && gpu_busy && seen=$now
        if [ $(( now - seen )) -ge "$STALL" ]; then
            log "$label: no progress for $(( (now - seen) / 60 )) minutes; stopping it"
            kill -TERM -- -"$pid" 2>/dev/null; sleep 30; kill -KILL -- -"$pid" 2>/dev/null
            wait "$pid" 2>/dev/null; return 124
        fi
    done
    wait "$pid"
}

if [ -n "$FILM2" ]; then
    # the second film of a weekend day: the first run started it, holds the lock and has made the once-a-day checks
    [ "$DRY_RUN" = 1 ] || date '+%F %T' > "$JOB/started"
else
exec 9> "$DAILY/.lock"
flock -n 9 || { echo "$(date '+%F %T') another run is active; not started" >> "$DAILY/status.log"; exit 0; }
if [ "$DRY_RUN" != 1 ]; then
    [ -f "$JOB/started" ] && { echo "$(date '+%F %T') $DAY already ran; not started again" >> "$DAILY/status.log"; exit 0; }
    # Persistent=true catches up a missed 04:00 after a late boot; only within the morning window, never when
    # someone switches the PC on later in the day.
    if [ "$START" -ge "$(date -d "$DAY $RUN_UNTIL" +%s)" ] && [ -z "${FORCE_RUN:-}" ]; then
        echo "$(date '+%F %T') $DAY: catch-up start after $RUN_UNTIL (PC switched on late); skipped" >> "$DAILY/status.log"; exit 0
    fi
    date '+%F %T' > "$JOB/started"
fi
fi

# Did Home Assistant power the PC on this morning? (boot between 03:50 and 04:30 today)
BOOT=$(date -d "$(uptime -s)" +%s)
if [ "$BOOT" -ge "$(date -d "$DAY $BOOT_FROM" +%s)" ] && [ "$BOOT" -le "$(date -d "$DAY $BOOT_TO" +%s)" ]; then HA_BOOT=1; else HA_BOOT=0; fi
[ -n "${FORCE_HA_BOOT:-}" ] && HA_BOOT="$FORCE_HA_BOOT"
log "DAY START $DAY (boot $(uptime -s), HA boot: $([ $HA_BOOT = 1 ] && echo yes || echo no), stop after ${STALL_MIN:-45} min without progress$([ "$DRY_RUN" = 1 ] && echo ', DRY RUN'))"

CLAUDE_OPTS=(--output-format stream-json --verbose --permission-mode dontAsk
             --allowedTools "Bash,Read,Write,Edit,Glob,Grep,WebSearch,WebFetch"
             --disallowedTools "Bash(rm:*),Bash(git:*),Bash(ssh:*),Bash(scp:*),Bash(systemctl:*),Bash(shutdown:*),Bash(poweroff:*),Bash(reboot:*),Bash(upsmon:*),Bash(curl:*),Bash(bash render_batch.sh:*)")

# claude_run <model> <prompt file> <transcript base>: headless Claude under the progress watchdog (its stream-json
# transcript grows while it works). A usage limit waits 15 min and retries, up to USAGE_WAIT in total; other failures
# retry twice, 5 minutes apart.
claude_run() {
    local model="$1" prompt="$2" out="$3" try=0 other=0 waited=0
    while :; do
        try=$((try+1))
        progress_watch "claude $(basename "$prompt" .md)" 0 bash -c 'claude -p "$(cat "$1")" --model "$2" --effort "${REVIEW_EFFORT:-high}" "${@:5}" > "$3" 2> "$4" < /dev/null' \
            _ "$prompt" "$model" "$out.$try.jsonl" "$out.$try.err" "${CLAUDE_OPTS[@]}" && return 0
        if tail -c 20000 "$out.$try.jsonl" "$out.$try.err" 2>/dev/null | grep -q -E "credits_required|requires usage credits"; then
            log "Claude says this model needs paid usage credits; not retrying"; return 1
        fi
        if tail -c 20000 "$out.$try.jsonl" "$out.$try.err" 2>/dev/null \
                | grep -q -i -E "usage limit|rate.?limit|limit reached|hit your .*limit|limit will reset|overloaded"; then
            [ "$waited" -ge "$USAGE_WAIT" ] && { log "usage limit still reached after $(( waited / 3600 )) h; giving up"; return 1; }
            log "Claude usage limit (attempt $try); waiting 15 minutes"; sleep 900; waited=$(( waited + 900 ))
        else
            other=$((other+1)); [ "$other" -ge 3 ] && return 1
            log "claude run failed (attempt $try); retrying in 5 minutes"; sleep 300
        fi
    done
}

copy_to_245() {   # <slug>
    local slug="$1" dest="$REMOTE_BASE/$1" src name ok try
    local -A files=(["stories/$slug/clips/film.mp4"]="$slug.mp4" ["stories/$slug/youtube.md"]="youtube.md"
                    ["stories/$slug/review.md"]="review.md" ["stories/$slug/contact_sheet.png"]="contact_sheet.png"
                    ["stories/$slug/listen.md"]="listen.md")
    for try in 1 2 3; do
        ok=1
        ssh "${SSH[@]}" "$HOST" "mkdir -p '$dest'" || ok=0
        for src in "${!files[@]}"; do
            [ -f "$src" ] || continue
            name="${files[$src]}"
            scp -q "${SSH[@]}" "$src" "$HOST:$dest/$name" || { ok=0; continue; }
            [ "$(sha256sum "$src" | cut -d' ' -f1)" = \
              "$(ssh "${SSH[@]}" "$HOST" "sha256sum '$dest/$name'" | cut -d' ' -f1)" ] || ok=0
        done
        [ "$ok" = 1 ] && return 0
        sleep 60
    done
    return 1
}

# Wait for every other hahakids-* timer that fires within the next WAIT_WINDOW_H hours (default 3), and for its
# service to finish, so a scheduled post (e.g. Instagram at 07:00) is not cut off by the power-off.
wait_other_jobs() {
    local horizon=$(( $(date +%s) + ${WAIT_WINDOW_H:-3} * 3600 )) t svc next nexts busy
    local cap=$(( horizon + 3600 )) lim films
    local fcap=$(( $(date +%s) + ${FOLLOW_WAIT_H:-10} * 3600 ))   # another channel's film (made after this job) may take hours
    local soon=$(( $(date +%s) + 1800 ))
    while :; do
        busy=""; films=""
        for t in $(systemctl list-units --type=timer --state=active --plain --no-legend 'hahakids-*' | awk '{print $1}'); do
            [ "$t" = hahakids-daily-film.timer ] && continue
            svc="${t%.timer}.service"
            next=$(systemctl show -p NextElapseUSecRealtime --value "$t")
            nexts=$( [ -n "$next" ] && [ "$next" != "n/a" ] && date -d "$next" +%s 2>/dev/null || echo 0 )
            # the weekend 12:35 post has its own power cycle (Home Assistant switches the PC on again for it), so
            # it is waited for only when it is due within 30 minutes or already running
            lim=$horizon; [ "$t" = hahakids-noon-post.timer ] && lim=$soon
            if { [ "$nexts" -gt 0 ] && [ "$nexts" -le "$lim" ]; } || systemctl is-active --quiet "$svc"; then busy="$busy $t"; fi
        done
        for svc in $(systemctl list-units --type=service --state=active --plain --no-legend 'hahakids-*' | awk '{print $1}'); do
            [ "$svc" = hahakids-daily-film.service ] || busy="$busy $svc"
        done
        # a post of another channel (channel/registry.py) must not be cut off by the power-off either
        for svc in $(systemctl list-units --type=service --state=active,activating --plain --no-legend 'mmchan-*' | awk '{print $1}'); do
            busy="$busy $svc"; case "$svc" in mmchan-*-film.service) films=1;; esac
        done
        [ -z "$busy" ] && return 0
        [ "$(date +%s)" -ge "$( [ -n "$films" ] && echo "$fcap" || echo "$cap")" ] && { log "still waiting for$busy at the cap; going on"; return 0; }
        [ "${said:-}" = "$busy" ] || { log "waiting for other channel jobs:$busy"; said="$busy"; }
        [ "$DRY_RUN" = 1 ] && { log "(dry run: not waiting)"; return 0; }
        sleep 30
    done
}

notify_and_power_off() {   # <status> [detail]
    local status="$1" detail="${2:-}" body url i sent=0
    if [ "$HA_BOOT" != 1 ]; then log "PC was already on before $BOOT_FROM: no Home Assistant notify, no power-off"; return 0; fi
    wait_other_jobs
    if [ "$status" = success ]; then body='{"status":"success"}'
    else body=$(python3 -c 'import json,sys; print(json.dumps({"status":"failed","detail":sys.argv[1][:120]}))' "$detail"); fi
    url=$(grep -o -m1 'http://192\.168\.0\.245:8123/api/webhook/[A-Za-z0-9_]*' "$NOTIFY_DOC")
    [ -n "$url" ] || { log "webhook URL not found in $NOTIFY_DOC; not notifying, not powering off"; return 1; }
    if [ "$DRY_RUN" = 1 ]; then log "(dry run) would POST $body to the Home Assistant webhook, then run $SWITCH_OFF"; return 0; fi
    for i in $(seq 1 10); do
        if curl -sf -m 10 -X POST -H "Content-Type: application/json" -d "$body" "$url" > /dev/null; then
            log "Home Assistant notified ($body), attempt $i"; sent=1; break
        fi
        log "notify attempt $i failed, retrying in 30 s"; sleep 30
    done
    [ "$sent" = 1 ] || log "Home Assistant notify FAILED 10 times; the plug stays on"
    [ "${NOTIFY_TEST:-0}" = 1 ] && { log "NOTIFY_TEST: stopping before power-off"; return 0; }
    sync; sleep 10
    log "closing the container's Chrome cleanly, then powering off: $SWITCH_OFF"
    /usr/local/sbin/claude-desktop-clean-stop.sh
    sync
    bash "$SWITCH_OFF"
}

queue_left() { python3 "$CODED/story_queue.py" left 2>/dev/null || echo "?"; }
# Other channels can make their film right after this job (Channel > <channel> > Schedule: "after hahakidstamil's 04:00 film"). They are
# started here, once this run no longer holds the film lock; they make their films one after the other, and the power-off waits for them.
start_followers() {
    exec 7>&-                    # closing an fd that was never opened is not an error
    local l
    while IFS= read -r l; do [ -n "$l" ] && log "other channels: $l"; done < <(ch start-followers $([ "$DRY_RUN" = 1 ] && echo --dry-run) 2>&1)
}
finish() {   # <status> [detail]
    if [ "$1" = success ]; then log "DAY DONE ${SLUG:-}"; else log "DAY FAILED: $2"; fi
    [ "$DRY_RUN" = 1 ] || date '+%F %T' > "$JOB/finished"
    # the queue entry: done, or failed (tried once more on a later day, then skipped)
    if [ -n "$ENTRY" ] && [ "$DRY_RUN" != 1 ]; then
        if [ "$1" = success ]; then python3 "$CODED/story_queue.py" done "$ENTRY"
        else python3 "$CODED/story_queue.py" fail "$ENTRY" "${2:-}"; fi
        ENTRY=""
    fi
    if [ -n "$FILM2" ]; then [ "$1" = success ] && exit 0; exit 1; fi   # the first run notifies and powers off
    # Discord DM through Hermes Focus (user's request 2026-11-27); never blocks the power-off
    if [ "$DRY_RUN" != 1 ] || [ -n "${NOTIFY_TEST:-}" ]; then
        if [ "$1" = success ]; then d="film ready: stories/${SLUG:-} ($(ffprobe -v error -show_entries format=duration -of csv=p=0 "stories/${SLUG:-x}/clips/film.mp4" 2>/dev/null | cut -d. -f1) s), copied to 245; it posts at 19:30${EXTRA:-}${AUTO_NOTE:-}"
            [ -n "$LISTEN" ] && d="$d; listening check: $LISTEN"
        else d="${2:-}"; fi
        if [ "$STORY_SOURCE" = queue ]; then
            left=$(queue_left)
            case "$left" in 0) d="$d; STORY QUEUE IS EMPTY: no film tomorrow until Claude writes new stories";;
                            1|2) d="$d; story queue: only $left left, ask Claude for new stories";; esac
        fi
        timeout 300 bash "$CODE/jobs/notify/notify.sh" morning "$1" "$d" "" "$JOB/status.log" < /dev/null
    fi
    start_followers
    notify_and_power_off "$@"
    exit 0
}

# Paused from the dashboard (Channel > Overview): no film today, but the day still ends like a normal one (on a Home Assistant boot: notify
# and power off, so the PC is not left on). The posting jobs have their own pause switches.
if [ -z "$FILM2" ] && [ "$(chget paused.film false)" = true ]; then
    log "paused from the dashboard; skipped"
    [ "$DRY_RUN" = 1 ] || date '+%F %T' > "$JOB/finished"
    start_followers
    notify_and_power_off success
    exit 0
fi

if [ "$DRY_RUN" = 1 ]; then
    log "(dry run) story source: $STORY_SOURCE; would take a story (queue) or plan one (opus), render (RENDERER=$RENDERER PLAN_MAX_FRAMES=$PLAN_MAX_FRAMES VIDEO_UNLOCK_LORA='$VIDEO_UNLOCK_LORA'), review and copy to 245"
    ssh "${SSH[@]}" "$HOST" true && log "(dry run) ssh to 245 ok" || log "(dry run) ssh to 245 FAILED"
    command -v claude >/dev/null && log "(dry run) claude: $(claude --version 2>/dev/null | head -1)"
    weekend && log "(dry run) Saturday or Sunday: would then make a second film in $JOB/film2 for the 12:35 post"
    if [ "$STORY_SOURCE" = queue ]; then
        if pick=$(python3 "$CODED/story_queue.py" next); then
            log "(dry run) story queue: would render ${pick%% *} (stories/${pick##* }); $(queue_left) waiting"
            python3 "$CODE/legacy/check_plan.py" "stories/${pick##* }" > /dev/null 2>&1 && log "(dry run) check_plan ok" || log "(dry run) check_plan FAILED for stories/${pick##* }"
            log "(dry run) $(python3 "$CODED/check_hook.py" "stories/${pick##* }" 2>&1 | head -1)"
        else log "(dry run) story queue is EMPTY: the day would fail with no film"; fi
    fi
    SLUG=dry-run; finish success
fi

# One film at a time across all channels (channel/making.py takes the same lock): wait while another channel's film is being made.
# FILM2 runs inherit the lock from the first run.
if [ -z "$FILM2" ]; then
    mkdir -p "$CHROOT"; exec 7>> "$CHROOT/film.lock"
    if ! flock -n 7; then
        log "waiting: another channel is making a film (one film at a time)"
        flock -w 21600 7 || finish failed "another channel's film kept the GPU for 6 hours"
        log "the other channel's film is finished; starting"
    fi
    ch hold-note film 2>/dev/null || true
fi

# Network (the PC has just booted)
for i in $(seq 1 20); do
    ping -c1 -W2 192.168.0.245 >/dev/null 2>&1 && curl -s -m 10 -o /dev/null https://api.anthropic.com && break
    [ "$i" = 20 ] && finish failed "network not ready"
    sleep 30
done

for p in plan tamil hookfix review; do
    sed -e "s#{{JOB}}#${JOB#"$ROOT"/}#g" -e "s#{{DAILY}}#${DAILY#"$ROOT"/}#g" "$CODED/prompt_$p.md" > "$JOB/prompt_$p.md"
done
plan_secs() { python3 -c "import json; m=json.load(open('stories/$1/movie.json')); print(round(sum(c['duration_frames'] for c in m['clips'])/24))"; }

if [ "$STORY_SOURCE" = queue ]; then
# 1. Take the next ready-made film from the story queue (user's request 2026-11-30). The plan, the Tamil and the kit
# were written and checked ahead of time; here they are only validated. An entry whose plan does not pass is rejected
# for good and the next one is tried.
tries=0
while :; do
    pick=$(python3 "$CODED/story_queue.py" next --day "$DAY" --slot "$([ -n "$FILM2" ] && echo 2 || echo 1)"); rc=$?
    # empty queue: the writer LLM makes one film now (Channel > Settings > Films and stories), once per run
    if [ "$rc" = 3 ] && [ -z "${AUTO_WROTE:-}" ] && [ "$(chget stories.auto_write_when_empty false)" = true ] && [ "$DRY_RUN" != 1 ]; then
        AUTO_WROTE=1; log "story queue is empty: the writer LLM is making a film (it can take up to an hour)"
        newentry=$(timeout 7200 python3 -c "import sys; sys.path.insert(0, '$(dirname "$CODE")'); from channel.__main__ import main; sys.exit(main(['write', '--auto']))" 2>> "$JOB/writer.err" | tail -1)
        if [ -n "$newentry" ]; then AUTO_NOTE="; the queue was empty, so $newentry was written automatically"; log "the writer made $newentry"; continue; fi
        log "the writer made no film (see $JOB/writer.err)"
    fi
    [ "$rc" = 3 ] && finish failed "story queue is empty: no film today (ask Claude to write new stories)"
    { [ "$rc" = 0 ] && [ -n "$pick" ]; } || finish failed "story queue helper failed (exit $rc): no film today"
    ENTRY="${pick%% *}"; SLUG="${pick##* }"; STORY="stories/$SLUG"; why=""
    ENGINE=$(python3 "$CODED/story_queue.py" engine "$ENTRY" 2>/dev/null); ENGINE=${ENGINE:-legacy}
    if [ "$ENGINE" = moviemaker ]; then
        # a movie-maker project (queue/NN-slug/mm.json): there is no plan to check here; the project is planned and rendered by the dashboard
        [ -f "$DATA/queue/$ENTRY/mm.json" ] || why="moviemaker entry has no mm.json"
        secs=0
    else
    python3 "$CODE/legacy/check_plan.py" "$STORY" >> "$JOB/run.log" 2>&1 || why="plan does not validate"
    if [ -z "$why" ]; then
        secs=$(plan_secs "$SLUG")
        { [ "${secs:-0}" -ge 40 ] && [ "${secs:-0}" -le 75 ]; } || why="plan is ${secs:-?} s, outside 40-75 s"
    fi
    if [ -z "$why" ] && ! python3 "$CODED/check_hook.py" "$STORY" > "$JOB/hook_check.txt" 2>&1; then
        grep -q '^\[hook\]' "$JOB/hook_check.txt" && why="opening hook: $(grep -m1 '^\[hook\]' "$JOB/hook_check.txt" | cut -c1-140)"
    fi
    fi
    [ -z "$why" ] && break
    log "story queue: $ENTRY rejected ($why); trying the next one"
    python3 "$CODED/story_queue.py" reject "$ENTRY" "$why"
    ENTRY=""; SLUG=""; tries=$((tries+1))
    [ "$tries" -ge 5 ] && finish failed "story queue: 5 entries in a row did not validate"
done
echo "$SLUG" > "$JOB/slug"; echo "$ENTRY" > "$JOB/queue_entry"
python3 "$CODED/story_queue.py" take "$ENTRY" "${JOB#"$ROOT"/}"
echo "$ENGINE" > "$JOB/engine"
cp -p "$DATA/queue/$ENTRY/film.py" "$DATA/queue/$ENTRY/tamil_check.md" "$JOB/" 2>/dev/null
left=$(queue_left); [[ "$left" =~ ^[0-9]+$ ]] && left=$(( left - 1 ))
if [ "$ENGINE" = moviemaker ]; then
    log "story queue: taking $ENTRY (moviemaker engine: rendered as a movie-maker project); $left left after this one"
else
    log "story queue: taking $ENTRY ($STORY, $secs s, $(python3 -c "import json; print(sum(len(c['dialogue']) for c in json.load(open('$STORY/movie.json'))['clips']))") lines); $left left after this one"
    grep -q '^\[ok\]' "$JOB/hook_check.txt" && log "hook check: $(grep -m1 '^\[ok\]' "$JOB/hook_check.txt" | cut -c6-)"
fi
else
# 1. Plan
log "planning: Claude is choosing a fantasy + moral + fun idea and writing the story, plan and kit"
claude_run claude-opus-5-5 "$JOB/prompt_plan.md" "$JOB/claude_plan" || finish failed "planning did not complete"
SLUG="$(tr -d ' \n\r' < "$JOB/slug" 2>/dev/null)"
[ -n "$SLUG" ] || finish failed "planning wrote no slug"
STORY="stories/$SLUG"
{ [ -n "$SLUG" ] && python3 "$CODE/legacy/check_plan.py" "$STORY" >> "$JOB/run.log" 2>&1; } || finish failed "no valid plan (slug '$SLUG')"
secs=$(plan_secs "$SLUG")
{ [ "$secs" -ge 40 ] && [ "$secs" -le 75 ]; } || finish failed "plan is $secs s, outside 40-75 s"
log "plan validated: $STORY ($secs s)"

# 1b. Tamil check
log "tamil check: Claude is proofreading every Tamil line"
claude_run claude-opus-5-5 "$JOB/prompt_tamil.md" "$JOB/claude_tamil" || log "tamil check failed; continuing with the plan as written"
python3 "$CODE/legacy/check_plan.py" "$STORY" >> "$JOB/run.log" 2>&1 || finish failed "plan does not validate after the tamil check"
secs=$(plan_secs "$SLUG")
{ [ "$secs" -ge 40 ] && [ "$secs" -le 75 ]; } || finish failed "plan is $secs s after the tamil check"

# 1c. Hook gate (user's rule 2026-11-27): the first three seconds must pass check_hook.py, or nothing is rendered.
# A plan that fails gets up to two repair runs (prompt_hookfix.md); if it still fails, the day fails before the
# render. Only real findings ("[hook] ..." lines) block: if the checker itself crashes, the film goes ahead.
hook_check() { python3 "$CODED/check_hook.py" "$STORY" > "$JOB/hook_check.txt" 2>&1; }
fix=0
until hook_check; do
    if ! grep -q '^\[hook\]' "$JOB/hook_check.txt"; then
        log "WARNING: hook checker did not run cleanly ($(tail -1 "$JOB/hook_check.txt" | cut -c1-120)); rendering anyway"
        break
    fi
    [ "$fix" -ge 2 ] && finish failed "opening hook still fails after 2 repair runs: $(grep -m1 '^\[hook\]' "$JOB/hook_check.txt" | cut -c1-160)"
    fix=$((fix+1))
    log "hook check: $(grep -c '^\[hook\]' "$JOB/hook_check.txt") problem(s) in the first 3 seconds; Claude is repairing the opening (run $fix of 2)"
    claude_run claude-opus-5-5 "$JOB/prompt_hookfix.md" "$JOB/claude_hookfix$fix" || log "hook repair run $fix did not complete"
    python3 "$CODE/legacy/check_plan.py" "$STORY" >> "$JOB/run.log" 2>&1 || finish failed "plan does not validate after the hook repair"
    secs=$(plan_secs "$SLUG")
    { [ "$secs" -ge 40 ] && [ "$secs" -le 75 ]; } || finish failed "plan is $secs s after the hook repair"
done
grep -q '^\[ok\]' "$JOB/hook_check.txt" && log "hook check: $(grep -m1 '^\[ok\]' "$JOB/hook_check.txt" | cut -c6-)"
fi

# 2. Render (2-pass, plates then clips)
[ "${ENGINE:-legacy}" = moviemaker ] || log "rendering (2-pass, 1080x1920): progress in $STORY/render.log"
if [ "${ENGINE:-legacy}" = moviemaker ]; then
    log "rendering as a movie-maker project: progress in $JOB/engine.log"
    progress_watch render 1 bash -c 'PYTHONPATH="$1" python3 -m channel engine-run "$2" >> "$3" 2>&1' _ "$(dirname "$CODE")" "$ENTRY" "$JOB/engine.log"
    rc=$?
else
progress_watch render 1 env CODE="$CODE" RENDER_FOREGROUND=1 bash -c 'bash "$CODE/legacy/render_batch.sh" "$1" >> "$1/render.log" 2>&1' _ "$STORY"
rc=$?
fi
engerr=""; [ "${ENGINE:-legacy}" = moviemaker ] && engerr=$(grep -m1 'ENGINE FAILED' "$JOB/engine.log" 2>/dev/null | cut -c1-200)
[ "$rc" = 124 ] && finish failed "render stalled (no progress for ${STALL_MIN:-45} min)"
[ "$rc" = 0 ] && [ -f "$STORY/clips/film.mp4" ] || finish failed "render exited $rc${engerr:+: $engerr}"
if [ -f "$STORY/render.log" ] && grep -q "unlock=on" "$STORY/render.log"; then finish failed "render log shows unlock=on"; fi
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$STORY/clips/film.mp4")
ffprobe -v error -select_streams a -show_entries stream=codec_type -of csv=p=0 "$STORY/clips/film.mp4" | grep -q audio \
    || log "WARNING: film has no audio track"
rows=$(python3 -c "import math; print(max(1, math.ceil(math.ceil($dur/2.5)/6)))")
ffmpeg -v error -y -i "$STORY/clips/film.mp4" -vf "fps=1/2.5,scale=480:-1,tile=6x$rows" -frames:v 1 \
    "$STORY/contact_sheet.png" >> "$JOB/run.log" 2>&1
log "rendered: $STORY/clips/film.mp4 ($(printf %.1f "$dur") s, unlock=off x$(grep -c 'unlock=off' "$STORY/render.log" 2>/dev/null || echo 0))"

# 2b. Listening check (not fatal): which scripted lines can be heard in the clips (stories/<slug>/listen.md)
LISTEN=$(timeout 1200 python3 "$CODED/listen_check.py" "$STORY" 2>> "$JOB/run.log" | tail -1)
if [ -n "$LISTEN" ]; then log "listening check: $LISTEN"; else log "listening check did not run (see run.log); the film itself is fine"; fi

# 3. Review (not fatal)
if [ "$(chget llm.reviewer.backend claude)" = dsh ]; then
    log "reviewing: dsh (local model) is checking the frames"
    progress_watch "dsh review" 0 ch agent-run reviewer "$JOB/prompt_review.md" "$JOB/dsh_review" 3000 || log "review step failed; the film itself is fine"
else
    log "reviewing: Claude is checking the frames"
    claude_run "$(chget llm.reviewer.model claude-opus-5-5)" "$JOB/prompt_review.md" "$JOB/claude_review" || log "review step failed; the film itself is fine"
fi

# 4. Copy to 245
if copy_to_245 "$SLUG"; then log "copied to 245: $REMOTE_BASE/$SLUG/ - checksums match"
else finish failed "copy to 245 failed (film is in $STORY/clips/film.mp4)"; fi

# 5. Weekend: the second film (user's request 2026-11-28). Film 1 is marked done first, so the 19:30 post has it even
# if the second film fails or the PC goes down while it is being made.
EXTRA=""
if [ -z "$FILM2" ] && weekend; then
    log "DAY DONE $SLUG (film 1 of 2: it posts at 19:30 as usual)"
    # film 1's queue entry is done now, so the second run takes the NEXT story, and a failed film 2 cannot mark it failed
    [ -n "$ENTRY" ] && { python3 "$CODED/story_queue.py" done "$ENTRY"; ENTRY=""; }
    log "weekend: making the second film, for the 12:35 post (details in $JOB/film2/status.log)"
    FILM2=1 FORCE_RUN=1 JOB_OVERRIDE="$JOB/film2" bash "$(readlink -f "$0")" 9>&-
    rc2=$?
    SLUG2="$(tr -d ' \n\r' < "$JOB/film2/slug" 2>/dev/null)"
    if [ "$rc2" = 0 ] && [ -n "$SLUG2" ] && [ -f "stories/$SLUG2/clips/film.mp4" ]; then
        dur2=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "stories/$SLUG2/clips/film.mp4" 2>/dev/null | cut -d. -f1)
        log "weekend: second film ready: stories/$SLUG2 ($dur2 s); it posts at 12:35"
        EXTRA="; second film ready: stories/$SLUG2 ($dur2 s), copied to 245; it posts at 12:35"
    else
        why=$(grep "DAY FAILED: " "$JOB/film2/status.log" 2>/dev/null | tail -1 | sed 's/^.*DAY FAILED: //')
        finish failed "second film failed (${why:-exit $rc2}): no 12:35 post today; film 1 ($SLUG) is ready and posts at 19:30"
    fi
fi

# Optional (Channel > Settings > Posting safety and numbers): read the Instagram/YouTube numbers while the browser is idle.
# Read-only; it never fails the day.
if [ -z "$FILM2" ] && [ "$DRY_RUN" != 1 ] && [ "$(chget analytics.auto_sync false)" = true ]; then
    log "analytics: reading the numbers"
    if timeout 2700 env PYTHONPATH="$(dirname "$CODE")" python3 -m channel analytics-sync >> "$JOB/run.log" 2>&1; then log "analytics: numbers saved"
    else log "analytics: did not finish (see run.log); the day itself is fine"; fi
fi

finish success
