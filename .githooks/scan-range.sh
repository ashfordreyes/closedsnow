#!/usr/bin/env bash
# CI entry point: scan the diff between two commits with the pre-commit rules.
base="${1:-}"; head="${2:-HEAD}"
if [ -z "$base" ] || [ "$base" = "0000000000000000000000000000000000000000" ]; then
  base="$(git hash-object -t tree /dev/null)"
fi
exec "$(dirname "$0")/secret-scan.sh" "$base" "$head"
