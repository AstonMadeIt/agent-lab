#!/usr/bin/env bash
# Install Hermes crew jobs. DRY RUN by default: prints the commands.
#   bash bots/hermes/cron/install.sh caretaker            # print caretaker jobs
#   bash bots/hermes/cron/install.sh caretaker --apply    # [WRITE] create them
#   bash bots/hermes/cron/install.sh librarian --apply    # [WRITE]
# Run inside the matching Hermes profile (see Hermes profile docs). Verify flags
# against `hermes cron --help` on your version before --apply: Hermes moves fast.
set -euo pipefail

PROFILE="${1:-}"
APPLY="${2:-}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_SRC="$(cd "$HERE/../scripts" && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
DELIVER="${AGENT_LAB_DELIVER:-telegram}"

if [[ "$PROFILE" != "caretaker" && "$PROFILE" != "librarian" ]]; then
  echo "usage: install.sh caretaker|librarian [--apply]" >&2
  exit 2
fi
if [[ "$APPLY" == "--apply" ]]; then
  command -v hermes >/dev/null || { echo "hermes CLI not found on PATH" >&2; exit 2; }
fi

run() {
  if [[ "$APPLY" == "--apply" ]]; then
    echo "[WRITE] $*"
    "$@"
  else
    printf '[dry-run]'; printf ' %q' "$@"; echo
  fi
}

prompt() {  # extract a prompt block from jobs.md by its heading
  awk -v h="### $1" '$0 ~ "^"h {f=1; next} f && /^### / {exit} f && /^> / {sub(/^> /, ""); print}' "$HERE/jobs.md"
}

# Scripts must live in $HERMES_HOME/scripts; symlink so git stays the source of truth.
run mkdir -p "$HERMES_HOME/scripts"
for f in "$SCRIPTS_SRC"/*; do
  run ln -sfn "$f" "$HERMES_HOME/scripts/$(basename "$f")"
done

if [[ "$PROFILE" == "caretaker" ]]; then
  run hermes cron create "30 6 * * *" --no-agent --script h1_receipt_audit.py --deliver "$DELIVER" --name h1-receipt-audit
  run hermes cron create "15 7 * * *" "$(prompt 'H2')" --skill crew-maintenance --skill vault-ops --skill git-workflow --deliver "$DELIVER" --name h2-morning-brief
  run hermes cron create "0 16 * * 5" "$(prompt 'H3')" --skill crew-maintenance --skill git-workflow --deliver "$DELIVER" --name h3-deps
  run hermes cron create "30 16 * * 5" --no-agent --script h4_skills_check.sh --deliver "$DELIVER" --name h4-skills-check
  run hermes cron create "0 9 1 * *" --no-agent --script h5_terms_age.py --deliver "$DELIVER" --name h5-terms-age
else
  run hermes cron create "0 18 * * 0" --no-agent --script h6_vault_lint.sh --deliver "$DELIVER" --name h6-vault-lint
  run hermes cron create "30 18 * * 0" "$(prompt 'H7')" --skill skill-authoring --skill vault-ops --skill git-workflow --deliver "$DELIVER" --name h7-skill-proposals
fi

echo
echo "Next: pin the model for LLM jobs (hermes cron edit <job> --provider <p> --model <m>), then 'hermes cron list'."
echo "Shadow mode first (Lab 14): keep DELIVER=telegram and the GitHub token read-only until 5 clean nights."
