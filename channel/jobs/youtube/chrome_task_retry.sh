#!/bin/bash
# chrome_task_retry.sh <task-name> : kept for older callers; now chrome_run.sh does the work (extension, or X control
# when CHROME_MODE=x). Report: /opt/claude-desktop/workspace/<task-name>.out
exec bash "$(dirname "$(readlink -f "$0")")/chrome_run.sh" "$1" 3600
