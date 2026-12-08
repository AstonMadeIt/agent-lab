#!/usr/bin/env bash
# bots_switch.sh off|on|status — the crew off switch (R29). [WRITE] for off/on.
# off: create ~/.agent-lab/bots.paused (every crew script honors it) and pause Hermes cron jobs.
# on:  remove the flag and resume Hermes cron jobs.
# Grok Bot routines live in the Grok Bot app: this script prints the steps; it cannot pause them for you.
set -uo pipefail
STATE="${AGENT_LAB_STATE:-$HOME/.agent-lab}"
FLAG="$STATE/bots.paused"
JOBS=(h1-receipt-audit h2-morning-brief h3-deps h4-skills-check h5-terms-age h6-vault-lint h7-skill-proposals)
fail=0
case "${1:-status}" in
  off)
    mkdir -p "$STATE" && date -u +%FT%TZ > "$FLAG" && echo "[WRITE] $FLAG created"
    if command -v hermes >/dev/null; then
      for j in "${JOBS[@]}"; do
        if hermes cron pause "$j"; then echo "[WRITE] paused $j"; else echo "FAILED to pause $j (missing in this profile? check 'hermes cron list')"; fail=1; fi
      done
    else
      echo "hermes not on PATH here: the flag still stops every crew script; pause jobs on the crew host too"
    fi
    echo "Grok Bot: open the app → Scout, Red Team, and Paper → pause each routine (or hide the teammate). Then rerun: just crew-status"
    ;;
  on)
    rm -f "$FLAG" && echo "[WRITE] $FLAG removed"
    if command -v hermes >/dev/null; then
      for j in "${JOBS[@]}"; do
        if hermes cron resume "$j"; then echo "[WRITE] resumed $j"; else echo "FAILED to resume $j"; fail=1; fi
      done
    fi
    echo "Grok Bot: resume routines in the app."
    ;;
  status)
    if [ -e "$FLAG" ]; then echo "PAUSED since $(cat "$FLAG")"; else echo "crew flag: running"; fi
    R="${AGENT_LAB_CREW_RECEIPTS:-$STATE/crew-receipts}"
    if [ -d "$R" ]; then
      echo "latest crew receipts:"
      ls -t "$R" | head -10
    else
      echo "no crew receipts yet at $R"
    fi
    ;;
  *) echo "usage: bots_switch.sh off|on|status" >&2; exit 2 ;;
esac
exit $fail
