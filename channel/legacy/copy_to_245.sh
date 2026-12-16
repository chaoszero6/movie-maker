#!/bin/bash
# copy_to_245.sh — copy a finished story film, YouTube kit and review to the 245 server.
#
# Usage:
#   bash copy_to_245.sh <slug|story-folder> [--watch]
#
#   <slug>       a folder name under stories/ (e.g. poi-solladha-poo), or a path to one
#   --watch      wait for clips/film.mp4 to stop growing and for youtube.md, then copy
#
# Automatic use after a hand-made render (it copies as soon as the film and kit exist):
#   setsid nohup bash copy_to_245.sh <slug> --watch >/dev/null 2>&1 &
#   tail -f stories/<slug>/copy_245.log
#
# Copies to root@192.168.0.245:/storage/ChaosWares2/Videos/tamil-stories/<slug>/:
#   clips/film.mp4 -> <slug>.mp4
#   youtube.md     -> youtube.md
#   review.md      -> review.md (skipped if absent)
# Files whose SHA-256 already matches on 245 are left alone, so reruns are safe.
# Exit 0 = copied and verified, 1 = failed after 3 attempts, 2 = usage/story error.
set -uo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA="${CHANNEL_DATA:-$ROOT/../../data/channel}"
HOST=root@192.168.0.245
BASE=/storage/ChaosWares2/Videos/tamil-stories
SSH=(-o BatchMode=yes -o ConnectTimeout=15)
WATCH=0
ARG=""

while [ $# -gt 0 ]; do
    case "$1" in
        --watch)   WATCH=1 ;;
        -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*)        echo "unknown option: $1" >&2; exit 2 ;;
        *)         if [ -n "$ARG" ]; then echo "only one story argument is allowed" >&2; exit 2; fi
                   ARG="$1" ;;
    esac
    shift
done
[ -n "$ARG" ] || { echo "usage: bash copy_to_245.sh <slug|story-folder> [--watch]" >&2; exit 2; }

if [ -d "$ARG" ] && [ -f "$ARG/movie.json" ]; then
    STORY="$(cd "$ARG" && pwd)"
elif [ -d "$DATA/stories/$ARG" ] && [ -f "$DATA/stories/$ARG/movie.json" ]; then
    STORY="$DATA/stories/$ARG"
else
    echo "not a story folder: $ARG (expected stories/<slug> with movie.json)" >&2
    exit 2
fi
SLUG="$(basename "$STORY")"
FILM="$STORY/clips/film.mp4"
LOG="$STORY/copy_245.log"
DEST="$BASE/$SLUG"

status() {
    local line
    line="$(date '+%F %T') $*"
    printf '%s\n' "$line" >> "$LOG"
    printf '%s\n' "$line"
}

if [ "$WATCH" = 1 ]; then
    status "waiting for $SLUG: stable film.mp4 + youtube.md"
    prev=-1
    while :; do
        if [ -f "$FILM" ] && [ -f "$STORY/youtube.md" ]; then
            size=$(stat -c %s "$FILM")
            if [ "$size" -gt 0 ] && [ "$size" = "$prev" ]; then
                if ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$FILM" 2>/dev/null | grep -q .; then
                    break
                fi
            fi
            prev="$size"
        fi
        sleep 15
    done
    status "film is ready"
fi

[ -f "$FILM" ] || { status "ERROR no film: $FILM"; exit 2; }

copy_one() {  # <local path> <remote file name>
    local src="$1" name="$2" dst="$DEST/$2" lsum rsum
    if [ ! -f "$src" ]; then
        status "skip $name (not present locally)"
        return 0
    fi
    lsum=$(sha256sum "$src" | cut -d' ' -f1)
    rsum=$(ssh "${SSH[@]}" "$HOST" "sha256sum '$dst'" 2>/dev/null | cut -d' ' -f1)
    if [ "$lsum" = "$rsum" ]; then
        status "up to date: $name"
        return 0
    fi
    scp -q "${SSH[@]}" "$src" "$HOST:$dst" || { status "scp failed: $name"; return 1; }
    rsum=$(ssh "${SSH[@]}" "$HOST" "sha256sum '$dst'" 2>/dev/null | cut -d' ' -f1)
    if [ "$lsum" != "$rsum" ]; then
        status "checksum mismatch: $name local=$lsum remote=${rsum:-none}"
        return 1
    fi
    status "copied: $name ($lsum)"
}

status "copying $SLUG to $HOST:$DEST"
for attempt in 1 2 3; do
    ok=1
    ssh "${SSH[@]}" "$HOST" "mkdir -p '$DEST'" || ok=0
    if [ "$ok" = 1 ]; then
        copy_one "$FILM" "$SLUG.mp4" || ok=0
        copy_one "$STORY/youtube.md" "youtube.md" || ok=0
        copy_one "$STORY/review.md" "review.md" || ok=0
    fi
    if [ "$ok" = 1 ]; then
        status "copied to 245: $DEST/ - checksums match"
        exit 0
    fi
    status "attempt $attempt failed; retrying in 60 s"
    sleep 60
done
status "FAILED after 3 attempts; the film is still at $FILM"
exit 1
