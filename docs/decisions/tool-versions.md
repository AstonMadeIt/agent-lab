---
type: decision
status: open
owner: owner
updated: 2026-12-08
---

# Tool versions tested

Fast-moving tools change behavior between releases. Record what you tested before relying on it.

| Tool | Version / build | Date tested | What was verified | Notes |
|---|---|---|---|---|
| OpenCode | | | agents, commands, permissions, .agents/skills discovery | |
| T3 Code (nightly) | | | OpenCode + Grok Build providers, MCP threads, mobile over Tailscale | |
| Grok Build | | | login, T3 Code provider | |
| Grok Bot | app, unversioned here | 2026-12-08 | Trading lane spec and `bot/grok/trading` only. No ruleset applied. Paper token held while the repo is public. | File-path push rules are for private and internal repos |
| Hermes Agent | | | profiles, SOUL, skills path, cron flags, script-only jobs, Telegram | |
| xAI API model | | | /v1/responses with x_search + web_search | |
| DuckDB (+ spatial) | | | | |
| DuckLake | | | | |
| Dagster | | | | |
| dlt | | | | |
| splink | | | | |
| OpenTofu | | | | |
