#!/usr/bin/env bash
# Usage: docs/conversations/log-prompt.sh user|agent "message text"
# Appends one line to the newest prompts file; starts prompts1.md, prompts2.md, ...
# once the current file reaches MAX_LINES lines.
set -euo pipefail
MAX_LINES=200
dir="$(cd "$(dirname "$0")" && pwd)"
role="$1"; text="$2"
text="${text//$'\n'/ ⏎ }"
n=0
while [ -e "$dir/prompts$((n+1)).md" ]; do n=$((n+1)); done
if [ "$n" -eq 0 ]; then latest="$dir/prompts.md"; else latest="$dir/prompts$n.md"; fi
if [ -f "$latest" ] && [ "$(wc -l < "$latest")" -ge "$MAX_LINES" ]; then
  latest="$dir/prompts$((n+1)).md"
fi
printf '%s %s: %s\n' "$(date -u +"%Y-%m-%d %H:%M:%SZ")" "$role" "$text" >> "$latest"
