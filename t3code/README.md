# T3 Code — the builders' cockpit

T3 Code is an open-source control surface for coding agents. A server on your machine starts the harnesses you already use (OpenCode, Grok Build, Claude Code, Codex and others) and shows their threads in one desktop, web or mobile app. It does not replace their config; `opencode.json`, `.opencode/agents/` and `AGENTS.md` still drive OpenCode.

**Nightly is fine for a lab, but pin it.** Record the build you tested in `docs/decisions/tool-versions.md`, and re-check provider support after each update.

## Setup on the Mac mini

1. Install OpenCode and run its auth; install Grok Build and run `grok login`.
2. Install T3 Code (desktop app, nightly build, or `npx t3@latest` for the server) on the Mac mini.
3. Add one project per repo: `agent-lab`, `agent-lab-skills`, `agent-lab-vault`, all under `~/agent-lab-workspace/`.
4. Reach it from the MacBook and phone over **Tailscale only**. No public tunnel for the lab.
5. Memory: at most two builder threads at once while Hermes runs (8 GB).

## Conventions

| Thread | Harness | Agent | Ends in |
|---|---|---|---|
| `lab-N/<task>` | OpenCode | `builder` | PR + handoff note |
| `review/lab-N/<task>` | Grok Build (or OpenCode `reviewer` on a different model) | reviewer | review comment |
| `audit/lab-N` | OpenCode | `lab-auditor` | PROVEN/UNPROVEN table |
| `plan/<topic>` | any | — | child threads via the T3 Code MCP, each ending in a PR |

- R26: builder and reviewer threads use different model families.
- One thread per task note in the vault control plane (`agent-lab-vault/10-labs/`).
- Worktree per thread that touches shared files: `git worktree add ../agent-lab-wt/<task> -b lab-N/<task>`.
- If a nightly update breaks a thread: stop, write the handoff, restart from the handoff in a fresh thread; fall back to `agent-manager` + tmux over SSH if needed.

## Starting a lab

In a new `lab-N/...` thread with OpenCode: `/lab-next`. At the end: `/handoff`. For review: open a `review/...` thread with Grok Build and point it at the PR.
