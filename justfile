# Agent Lab command surface. Read-only recipes are unlabeled; anything that writes says [WRITE].
# R18: nothing here swallows errors. Recipes for labs not yet built fail loudly with the lab number.

skills := "../agent-lab-skills"
vault := "../agent-lab-vault"

default:
    @just --list

# ---------------------------------------------------------------- checks (read-only)
# run the tool test suite
test:
    python3 -m unittest discover -s tests -v

# secret scan (whole repo), neutrality lint on drafts, vault lint
lint:
    python3 tools/secret_scan.py .
    if ls publish/drafts/*.md >/dev/null 2>&1; then python3 tools/neutrality_lint.py publish/drafts/*.md; else echo "no drafts to lint"; fi
    python3 tools/vault_lint.py {{vault}}

# validate skills and check drift (lock + links)
skills:
    python3 {{skills}}/bin/skillctl.py validate
    python3 {{skills}}/bin/skillctl.py drift

# list skills
skills-list:
    python3 {{skills}}/bin/skillctl.py list

# [WRITE] link canonical skills into enabled targets
skills-link:
    python3 {{skills}}/bin/skillctl.py link

# verify one receipt file
receipt-verify file:
    python3 tools/receipt.py verify {{file}}

# weekly: tests, lint, skills drift
friday: test lint skills

# ---------------------------------------------------------------- gateway (model registry + call ledger)
# validate the model registry and role policy (read-only)
gateway-validate:
    python3 tools/gateway.py validate

# [WRITE] make one policy-checked model call (writes the call ledger and cache)
gateway-call role prompt:
    python3 tools/gateway.py call --role {{role}} --prompt {{prompt}}

# [WRITE] ingest the call ledger into DuckDB and print spend (writes data/agent/*.duckdb)
model-spend:
    python3 tools/model_ledger.py

# ---------------------------------------------------------------- crew
# show crew pause state and latest crew receipts
crew-status:
    bash tools/bots_switch.sh status

# [WRITE] pause every bot (flag + Hermes cron); prints Grok Bot steps
bots-off:
    bash tools/bots_switch.sh off

# [WRITE] resume bots
bots-on:
    bash tools/bots_switch.sh on

# print (dry run) the Hermes cron install for a profile: caretaker | librarian
crew-install profile:
    bash bots/hermes/cron/install.sh {{profile}}

# ---------------------------------------------------------------- lab surface (built lab by lab)
# show the machine identity this shell runs as (Lab 0)
whoami:
    @echo "not built yet: Lab 0 implements whoami (cloud identity via the machine role)" && exit 1

# evidence-based status page (Lab 10)
proof:
    @echo "not built yet: Lab 10 builds the proof page" && exit 1

# list recent receipts (Lab 1)
receipts source="all":
    @echo "not built yet: Lab 1 implements receipts listing for {{source}}" && exit 1

# [WRITE] kill switch for production jobs (Lab 0)
off:
    @echo "not built yet: Lab 0 implements the production kill switch" && exit 1

# [WRITE] re-enable production jobs (Lab 0)
on:
    @echo "not built yet: Lab 0 implements the production kill switch" && exit 1
