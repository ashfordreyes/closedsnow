#!/usr/bin/env bash
# Usage: docs/prompts/log-prompt.sh user|agent "message text"
# Appends one line to the newest prompts file; starts prompts1.txt, prompts2.txt, ...
# once the current file reaches MAX_LINES lines.
set -euo pipefail
MAX_LINES=200
dir="$(cd "$(dirname "$0")" && pwd)"
role="$1"; text="$2"
text="${text//$'\n'/ ⏎ }"
n=0
while [ -e "$dir/prompts$((n+1)).txt" ]; do n=$((n+1)); done
if [ "$n" -eq 0 ]; then latest="$dir/prompts.txt"; else latest="$dir/prompts$n.txt"; fi
if [ -f "$latest" ] && [ "$(wc -l < "$latest")" -ge "$MAX_LINES" ]; then
  latest="$dir/prompts$((n+1)).txt"
fi
printf '%s %s: %s\n' "$(date -u +"%Y-%m-%d %H:%M:%SZ")" "$role" "$text" >> "$latest"
