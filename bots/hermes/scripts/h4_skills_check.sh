#!/usr/bin/env bash
# H4 — skills validate + drift (Hermes caretaker, script-only cron, weekly Fri 16:30).
# Prints findings only; silent when healthy. Exit non-zero only if the check cannot run.
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")")" && pwd)"
JOB=h4-skills-check
python3 "$HERE/_crew.py" gate "$JOB"; rc=$?
[ "$rc" -eq 10 ] && exit 0      # paused: receipt written, stay silent (R29)
[ "$rc" -ne 0 ] && exit "$rc"     # fail closed (R11)
WS="$(python3 "$HERE/_crew.py" workspace)"
SKILLS="$WS/agent-lab-skills"
[ -f "$SKILLS/bin/skillctl.py" ] || { echo "$JOB: $SKILLS/bin/skillctl.py not found" >&2; exit 3; }
out="$(cd "$SKILLS" && { python3 bin/skillctl.py validate; python3 bin/skillctl.py drift; } 2>&1)"
findings="$(printf '%s\n' "$out" | grep -E '^(ERROR|DRIFT)' || [ $? -eq 1 ])"   # grep: 1 = no match (fine), 2 = error (fails)
count="$(printf '%s' "$findings" | grep -c . || [ $? -eq 1 ])"   # grep: 1 = no match (fine), 2 = error (fails)
[ -n "$findings" ] && printf '%s\n' "$findings"
python3 "$HERE/_crew.py" receipt "$JOB" ok "${count:-0}"
