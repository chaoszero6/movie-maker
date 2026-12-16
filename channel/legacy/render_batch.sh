#!/bin/bash
# render_batch.sh — render one story on the GPU, detached.
#
#   bash render_batch.sh stories/<slug> [make_film.py options]
#
# Validates the plan, then re-launches itself detached and returns at once.
# Progress is appended to stories/<slug>/render.log; the last line of a
# finished batch is "=== batch end (exit N) ===".
#
# The detached batch stops the units in GPU_STOP_UNITS, starts COMFY_SERVICE,
# runs make_film.py (images -> clips -> clips/film.mp4), and however it ends —
# success, failure or interrupt — stops ComfyUI and starts GPU_START_UNITS
# again. Those settings live in .env. Only one batch runs at a time. To stop a
# running batch, signal its whole process group with the pid printed at
# launch:  kill -- -<pid>
#
# RENDER_FOREGROUND=1 runs the batch inline instead of detaching.
set -uo pipefail

SELF="$(readlink -f "$0")"
ROOT="$(dirname "$SELF")"
# Settings come from .env (the real environment wins): see config.py.
eval "$(python3 "$ROOT/config.py" --export COMFY_URL COMFY_SERVICE COMFY_START_TIMEOUT \
        GPU_STOP_UNITS GPU_START_UNITS GPU_MIN_FREE_MB GPU_LOCK_FILE)"
# One GPU job at a time (merged 2026-12): the channel and movie-maker's worker share data/gpu.lock (flock). GPU_LOCK_FILE
# overrides it. A batch WAITS for the lock (up to GPU_LOCK_WAIT seconds, default 2400, under the 45 min stall limit of
# run_daily.sh) instead of failing the day when the other side is rendering.
REPO="$(cd "$ROOT/../.." && pwd)"
LOCK="${GPU_LOCK_FILE:-$REPO/data/gpu.lock}"
[ -e "$LOCK" ] || { mkdir -p "$(dirname "$LOCK")" && : >> "$LOCK"; } 2>/dev/null
[ -r "$LOCK" ] || LOCK="$SELF"
WAIT="${GPU_LOCK_WAIT:-2400}"

[ $# -ge 1 ] || { echo "usage: bash render_batch.sh stories/<slug> [make_film.py options]" >&2; exit 2; }
STORY="$(readlink -f "$1")"; shift
[ -f "$STORY/movie.json" ] || { echo "[batch] no movie.json in $STORY" >&2; exit 2; }
LOG="$STORY/render.log"

log() { echo "[batch $(date +%H:%M:%S)] $*"; }

# --- launcher: fail fast, before any service is touched ----------------------
if [ -z "${RENDER_BATCH_CHILD:-}" ]; then
    python3 "$ROOT/check_plan.py" "$STORY" || exit 1
    exec 9<"$LOCK"
    flock -w "$WAIT" 9 || { echo "[batch] the GPU lock ($LOCK) stayed busy for ${WAIT}s; not started" >&2; exit 1; }
    exec 9<&-
    export RENDER_BATCH_CHILD=1
    if [ -n "${RENDER_FOREGROUND:-}" ]; then
        exec bash "$SELF" "$STORY" "$@"
    fi
    setsid nohup bash "$SELF" "$STORY" "$@" >>"$LOG" 2>&1 </dev/null &
    echo "[batch] started detached (pid $!)"
    echo "[batch] log:  $LOG"
    echo "[batch] film: $STORY/clips/film.mp4"
    exit 0
fi

# --- detached batch ----------------------------------------------------------
exec 9<"$LOCK"
flock -w "$WAIT" 9 || { log "the GPU lock ($LOCK) stayed busy for ${WAIT}s; exiting"; exit 1; }
cd "$ROOT"
log "=== batch start $(date +%F) story=$STORY $* ==="

# Hand the GPU back however the batch ends.
restore() {
    rc=$?
    trap - EXIT INT TERM
    log "handing the GPU back (stop: ${COMFY_SERVICE:-nothing}; start: ${GPU_START_UNITS:-nothing})..."
    [ -z "$COMFY_SERVICE" ] || systemctl stop "$COMFY_SERVICE" 2>/dev/null || true
    sleep 2
    # shellcheck disable=SC2086  # GPU_START_UNITS is a space-separated list
    [ -z "$GPU_START_UNITS" ] || systemctl start $GPU_START_UNITS 2>/dev/null || true
    log "=== batch end (exit $rc) ==="
    exit "$rc"
}
trap restore EXIT
trap 'exit 130' INT TERM

# 1. Reclaim the GPU: park the units listed in GPU_STOP_UNITS (monitor, LLM).
log "stopping: ${GPU_STOP_UNITS:-nothing}"
# the LLM manager (:8600) runs its models itself; ask it to free the GPU first
curl -s -m 60 -X POST http://127.0.0.1:8600/api/gpu/yield >/dev/null 2>&1 || true
for unit in $GPU_STOP_UNITS; do
    systemctl stop "$unit" 2>/dev/null || true
done
for _ in $(seq 1 45); do
    free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | tr -dc '0-9')
    [ "${free:-0}" -gt "$GPU_MIN_FREE_MB" ] && break
    sleep 2
done
log "VRAM free: ${free:-?} MiB"

# 2. Start ComfyUI (exclusive owner). With COMFY_SERVICE empty, make_film.py
#    uses the server at COMFY_URL or starts the checkout in COMFY_DIR itself.
if [ -n "$COMFY_SERVICE" ]; then
    systemctl reset-failed "$COMFY_SERVICE" 2>/dev/null || true
    systemctl start "$COMFY_SERVICE" 2>/dev/null || true
    ok=0
    for _ in $(seq 1 $((COMFY_START_TIMEOUT / 2))); do
        if curl -sf --max-time 3 "$COMFY_URL/system_stats" >/dev/null 2>&1; then ok=1; break; fi
        sleep 2
    done
    [ "$ok" = 1 ] || { log "ERROR: ComfyUI did not come up at $COMFY_URL"; exit 1; }
    log "ComfyUI healthy."
fi

# 3. Images -> clips -> film.mp4 (resumes: existing images and clips are kept).
python3 make_film.py "$STORY" --comfy "$COMFY_URL" "$@"
RC=$?
log "make_film.py finished (exit $RC)"
exit $RC
