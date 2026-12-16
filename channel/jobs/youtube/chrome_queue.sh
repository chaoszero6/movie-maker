#!/bin/bash
# chrome_queue.sh <task.md>... : run container Claude-in-Chrome tasks one after another, each when the Chrome is free.
for t in "$@"; do
  while docker exec claude-desktop pgrep -f "claude --chrome( |$)" >/dev/null 2>&1 || systemctl show -p ActiveState --value hahakids-ig-daily.service | grep -qE "^(active|activating)$"; do sleep 30; done
  b=$(basename "$t" .md)
  docker exec -w /home/agent/workspace claude-desktop sh -c "timeout 3600 /home/agent/.local/bin/claude --chrome -p \"\$(cat $t)\" --allowedTools 'mcp__claude-in-chrome__*,Read' > $b.out 2>&1"
  echo "$(date '+%F %T') $b finished" >> ${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/youtube/chrome_queue.log
done
