# Grok — Scout, Red Team, and Grok Build

Three different Grok surfaces, three different jobs:

| Surface | What it is | Our job for it |
|---|---|---|
| **Grok Bot** (app: macOS, Windows, iOS) | Always-on named teammates, each running on a persistent cloud computer with a browser, terminal and files; skills, routines, approvals, plugins/MCP | **Scout** (signals from X and the web) and **Red Team** (cross-family review) |
| **Grok Build** (terminal coding agent) | A coding harness that T3 Code can drive | Second builder and reviewer of OpenCode's PRs, from T3 Code |
| **xAI API** (`/v1/responses` with `x_search`, `web_search`) | Programmatic Grok with live X search | `grok_scout_api.py`: a scriptable Scout for scheduled runs you control |

**Verify before you configure.** Grok Bot, Grok Build and the API change often; plan availability changes too. Check current docs and record what you tested in `docs/decisions/`.

## Setup

1. **Grok Bot:** create two teammates from `teammates/scout.md` and `teammates/red-team.md`. Add routines from `routines.md`. Turn on approvals and auto-review rules as each brief says.
2. **GitHub token:** fine-grained, `agent-lab` only (Issues read/write, Pull requests read/write for comments, Contents read), plus read on the other two repos. Keep it in Grok Bot's Vault (its login store) — not the Obsidian vault, and never in a file on the shared computer.
3. **Grok Build:** install it on the Mac mini and run `grok login`, then enable it as a provider in T3 Code. Use it for `review/*` threads on OpenCode work, and as a parallel builder in Lab 9.
4. **API fallback (optional):** put `XAI_API_KEY` in your secrets manager and load it into the environment at run time. Try `python3 bots/grok/grok_scout_api.py --topic certification --print-request` first (no key needed), then a dry run.

## Shadow first

For the first 5 clean runs of each routine, Scout posts in its own chat instead of GitHub. You compare each lead with the primary source and note the result in the vault. That comparison is the R27 receipt that lets Scout file issues.

## What Grok never does here

Merge, approve, push code, edit the vault, touch the lake, hold cloud credentials, or post anywhere public.
