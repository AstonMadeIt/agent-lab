# The Crew

| Agent | Where | Model family | Job | Writes | Never |
|---|---|---|---|---|---|
| OpenCode `builder` | Mac mini, in T3 Code | owner's pick (pinned) | builds labs | feature branches, PRs, handoffs | merge, prod creds |
| OpenCode `reviewer` / `lab-auditor` | same | different from builder | read-only review / audit | review notes | edit, shell writes |
| Grok Build | Mac mini, in T3 Code | Grok | second builder, cross-reviewer | branches, PR reviews | merge, prod |
| Hermes `caretaker` | Mac mini → crew VM | not Grok | H1–H5, H8 maintenance | `bot/hermes/*`, PRs, issues, inbox, Telegram | merge, lake, infra, publish |
| Hermes `librarian` | same | not Grok | H6–H7 vault + skill proposals | vault PRs, `incoming/` PRs | promote, edit canonical skills |
| Grok Bot `Scout` | Grok Bot cloud computer | Grok | G1, G3, G4 signals | `signal` / `content-idea` issues | code, PRs, data |
| Grok Bot `Red Team` | same | Grok | G2 cross-family review | PR review comments | approve, merge |
| Grok Bot `Paper` | same | Grok | G5 daily scorecard log | `bots/trading/log/YYYY-MM-DD.md` on `bot/grok/trading` | live orders, playbook edits, `main`, lake, secrets |

**Enforcement:** branch protection on `main` (owner review + CI), CODEOWNERS, one fine-grained token per bot, read-only lake role for Hermes, `AGENT_LAB_BOT` set in every bot environment (skillctl refuses promotion), and the pause flag every crew script checks.

**Off switch (R29):** `just bots-off` → creates `~/.agent-lab/bots.paused`, pauses all Hermes cron jobs, prints the steps to pause Grok Bot routines (Scout, Red Team, and Paper). `just bots-on` reverses it. `just crew-status` reads the last crew receipts.

**Trading lane:** the paper bot runs on the Grok computer. `bot/grok/trading` stores the morning scorecard in `bots/trading/log/`. See `bots/trading/LANE.md`. Scout's token stays contents-read.

**Graduation (Lab 14):** sandbox → shadow → PR mode, one job at a time, each after 5 consecutive clean scheduled runs with receipts. Record each step in an ADR in the vault.

Details: `hermes/README.md`, `grok/README.md`, `../t3code/README.md`.
