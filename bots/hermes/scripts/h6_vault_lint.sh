#!/usr/bin/env bash
# H6 — vault lint (Hermes librarian, script-only cron, weekly Sun 18:00).
# Prints errors and warnings only; silent when the vault is clean.
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")")" && pwd)"
JOB=h6-vault-lint
python3 "$HERE/_crew.py" gate "$JOB"; rc=$?
[ "$rc" -eq 10 ] && exit 0      # paused: receipt written, stay silent (R29)
[ "$rc" -ne 0 ] && exit "$rc"     # fail closed (R11)
WS="$(python3 "$HERE/_crew.py" workspace)"
LINT="$WS/agent-lab/tools/vault_lint.py"
[ -f "$LINT" ] || { echo "$JOB: $LINT not found" >&2; exit 3; }
out="$(python3 "$LINT" "$WS/agent-lab-vault" 2>&1)"
findings="$(printf '%s\n' "$out" | grep -E '^(ERROR|WARN)' || [ $? -eq 1 ])"   # grep: 1 = no match (fine), 2 = error (fails)
count="$(printf '%s' "$findings" | grep -c . || [ $? -eq 1 ])"   # grep: 1 = no match (fine), 2 = error (fails)
[ -n "$findings" ] && printf '%s\n' "$findings"
python3 "$HERE/_crew.py" receipt "$JOB" ok "${count:-0}"
