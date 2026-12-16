#!/bin/bash
# chrome_run.sh <task-name> [timeout s] : run /opt/claude-desktop/workspace/<task-name>.md in the claude-desktop
# container's Chrome. CHROME_MODE=ext (default): through the Claude-in-Chrome extension. CHROME_MODE=x: with X control
# (xdotool + screenshots, workspace/xcontrol_run.sh); post_evening.sh sets it when the extension is not connected.
# Waits for a free Chrome; retries every 15 min (up to 4 h) on a usage limit. Report: workspace/<task-name>.out
W=/opt/claude-desktop/workspace; L=${CHANNEL_DATA:-/root/temp/movie-maker/data/channel}/youtube/chrome_queue.log; mkdir -p "$(dirname "$L")"
t=$1; to=${2:-3600}; mode=${CHROME_MODE:-ext}; m=${POST_MODEL:-$(PYTHONPATH=/root/temp/movie-maker python3 -m channel get llm.poster.model claude-sonnet-5-5 2>/dev/null || echo claude-sonnet-5-5)}
busy() { docker exec claude-desktop pgrep -f "claude --chrome( |$)|xcontrol_run" >/dev/null 2>&1; }
chown 1000:1000 "$W/$t.md" 2>/dev/null
if [ "$mode" = dsh ]; then      # the poster is dsh (local model, Playwright tools on the same Chrome): channel/poster.py takes the browser lock and writes $t.out
  echo "$(date '+%F %T') $t started (dsh)" >> $L
  PYTHONPATH=/root/temp/movie-maker python3 -m channel dsh-run "$t" "$to" >> "$L" 2>&1
  echo "$(date '+%F %T') $t finished (dsh)" >> $L; exit 0
fi
for i in $(seq 1 16); do
  while busy; do sleep 30; done
  if [ "$mode" = x ]; then
    docker exec claude-desktop sh /home/agent/workspace/xcontrol_run.sh "$t" $((to * 2)) "$m" < /dev/null
  else
    docker exec -w /home/agent/workspace claude-desktop sh -c "timeout $to /home/agent/.local/bin/claude --chrome --model $m -p \"\$(cat $t.md)\" --allowedTools 'mcp__claude-in-chrome__*,Read' > $t.out 2>&1" < /dev/null
  fi
  if grep -qi "hit your .*limit" "$W/$t.out"; then echo "$(date '+%F %T') $t usage limit ($mode), retry in 15 min" >> $L; sleep 900; continue; fi
  echo "$(date '+%F %T') $t finished ($mode)" >> $L; exit 0
done
echo "$(date '+%F %T') $t gave up ($mode)" >> $L
