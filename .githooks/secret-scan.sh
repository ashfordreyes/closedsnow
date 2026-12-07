#!/usr/bin/env bash
# Shared secret scan (ADR-0027, ADR-0040). Usage: secret-scan.sh <git diff revision args...>
#   pre-commit calls it with --cached; CI calls it with <base> <head>.
set -u
fail=0
DIFF_ARGS=("$@")

# 1. Forbidden file names (allow *.example templates).
while IFS= read -r f; do
  case "$f" in
    *.example|*.sample) continue ;;
    .env|.env.*|*/.env|*/.env.*|*.pem|*.key|*.p12|*.pfx|*.jks|*.keystore|*service-account*.json|*serviceaccount*.json|*firebase-adminsdk*.json|*credentials*.json|*client_secret*.json|*application_default_credentials.json|.npmrc|*/.npmrc|.netrc)
      echo "BLOCKED: secret-like file staged: $f"; fail=1 ;;
  esac
done < <(git diff "${DIFF_ARGS[@]}" --name-only --diff-filter=ACMR)

# 2. Secret-looking content in added lines.
patterns='AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"private_key_id"|"type": *"service_account"|GOCSPX-[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{10,}|(api[_-]?key|secret|token|password)[A-Za-z_]*["'"'"']? *[:=] *["'"'"'][^"'"'"' ]{16,}["'"'"']'
hits=$(git diff "${DIFF_ARGS[@]}" -U0 --diff-filter=ACMR -- . ':(exclude)*.example' ':(exclude)package-lock.json' ':(exclude).githooks/*' ':(exclude)docs/conversations/*' \
  | grep -E '^\+[^+]' | grep -E -i "$patterns" || true)
if [ -n "$hits" ]; then
  echo "BLOCKED: possible secret in staged changes:"
  echo "$hits" | sed -E 's/^(.{120}).*/\1…/'
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "Remove the secret (use .env.local / a secret manager). If it was real, rotate it."
  exit 1
fi
