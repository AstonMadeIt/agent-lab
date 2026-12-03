---
type: decision
status: open
owner: owner
updated: 2026-12-02
---

# Tool versions tested

Fast-moving tools change behavior between releases. Record what you tested before relying on it.

| Tool | Version / build | Date tested | What was verified | Notes |
|---|---|---|---|---|
| OpenCode | | | agents, commands, permissions, .agents/skills discovery | |
| T3 Code (nightly) | | | OpenCode + Grok Build providers, MCP threads, mobile over Tailscale | |
| Grok Build | | | login, T3 Code provider | |
| Grok Bot | | | teammates, routines, approvals, GitHub token scope | |
| Hermes Agent | | | profiles, SOUL, skills path, cron flags, script-only jobs, Telegram | |
| xAI API model | | | /v1/responses with x_search + web_search | |
| DuckDB Python | 2.0.1 (`8d78114e90`) | 2026-12-02 | Local catalog and Parquet read-back | No spatial dependency for this slice |
| DuckLake | catalog 1.1; extension `08089b16dc` | 2026-12-02 | Local snapshots queried with `AT (VERSION => n)` | [Stable time travel docs](https://ducklake.select/docs/stable/duckdb/usage/time_travel); retain both catalog and data directory |
| Dagster | | | | |
| dlt | | | | |
| splink | | | | |
| OpenTofu | | | | |
