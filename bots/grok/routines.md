# Grok Bot routines (G1–G4)

Create these as routines on the matching teammate. Times are America/Chicago. Grok Bot usage resets weekly; keep routine frequency inside your plan's budget and raise it only in event windows.

| ID | Teammate | Trigger | Routine instruction (paste) |
|---|---|---|---|
| G1 | Scout | Every 2 hours, 7:00–23:00, during event windows (state certification season through December; each NFL playoff week); daily at 9:00 otherwise | "Run your watch list in priority order for anything new since your last run. For each new item, search open `signal` issues by dedupe_key, then file or comment per your brief. If nothing is new, do nothing." |
| G2 | Red Team | When a PR in agent-lab, agent-lab-skills or agent-lab-vault gets the `publish` or `bot` label (or daily at 17:00, reviewing any such PR without a Red Team comment) | "Review the PR per your brief. One review comment. Never approve." |
| G3 | Scout | Mondays 8:00 | "Outside view: summarize in your own words what the main political-data outlets covered last week on forecasting, maps and money. Suggest up to 3 Ballot Ledger post ideas that score systems, not parties. File one issue labeled `content-idea`." |
| G4 | Scout | Daily 10:00 | "Read the unmatched market list at agent-lab `model/unmatched_markets.csv` on the main branch. For each ticker, suggest the most likely race (state, office, district, cycle) with the exchange page URL. File one issue labeled `signal` + `crosswalk`. Suggestions only; the pipeline decides." |
| G5 | Paper | Nightly 23:30, one run | "Follow teammates/paper.md. Read today's paper log, propose a playbook change, and keep it only when held-back results improve and drawdown is not worse. Commit the playbook, one experiment note, and one receipt to `bot/grok/trading`. If the check fails or the push is rejected, stop. Place no orders." |

## Wiring

- GitHub for Scout and Red Team: a fine-grained token limited to the `agent-lab` repo (Issues: read/write, Pull requests: read/write for review comments, Contents: read) plus read access to `agent-lab-skills` and `agent-lab-vault` for context. Store it in Grok Bot's Vault (logins). Branch protection makes approvals from this token irrelevant; still, never ask it to approve.
- GitHub for Paper: no token while `agent-lab` is public. G5 does not run until the repository is private, the private path ruleset is applied, and a non-admin path push has been rejected. That token is not the Scout token.
- Labels to create once: `signal`, `crosswalk`, `content-idea`, `maintenance`, `publish`, `bot`, `terms`, `unconfirmed`, `file-to-vault`.
- Shadow mode (Lab 14): for the first 5 clean runs of each routine, have it post findings in its own chat instead of GitHub, and compare them to primary sources yourself.

## API fallback

`grok_scout_api.py` runs a G1-style search through the xAI Responses API (`x_search` + `web_search`) from the Mac mini, writing candidate leads to the vault inbox. Use it if you want Scout-like signals on a schedule you control (for example from a Hermes script-only cron job) or without a Grok Bot plan. Same rules: leads only.
