# Hermes Agent — Caretaker and Librarian

Hermes Agent (Nous Research, MIT) is the crew's self-hosted maintainer. It runs on the Mac mini to start (later, optionally, a small "crew VM"), talks to you on Telegram, runs cron jobs, and loads skills from the canonical skills repo.

**Verify before you configure.** Hermes ships often. Check the current docs for install, profiles, skills paths and cron flags, and record the version you tested in `docs/decisions/`: https://hermes-agent.nousresearch.com/docs

## Setup (sandbox first)

1. Install Hermes on the Mac mini under a dedicated macOS user (for example `crew`). Prefer the local terminal backend over Docker Desktop on 8 GB.
2. Pick a provider that is **not** xAI for both profiles (Nous Portal, OpenRouter or Anthropic), so Grok Bot stays an independent reviewer (R26). Pin it.
3. Create two profiles, `caretaker` and `librarian`. Copy each `profiles/<name>/SOUL.md` into that profile's SOUL file location.
4. Set the environment the crew scripts read, in `~/.agent-lab/crew.env` (created by `bootstrap.sh crew`):
   ```
   AGENT_LAB_WORKSPACE=~/agent-lab-workspace
   AGENT_LAB_BOT=hermes-caretaker
   AGENT_LAB_RECEIPTS_MIRROR=~/.agent-lab/receipts-mirror
   AGENT_LAB_CREW_RECEIPTS=~/.agent-lab/crew-receipts
   ```
5. Link skills: in `agent-lab-skills`, enable the `hermes` target in `targets.json` (check the path against your Hermes skills docs), then `python3 bin/skillctl.py link --target hermes`.
6. Connect Telegram with `hermes gateway setup`.
7. **Sandbox mode (play-around lane):** no GitHub token, no cloud role yet. Ask it in Telegram: "Load vault-ops and summarize the newest handoffs in ~/agent-lab-workspace/agent-lab-vault." That is your first test.

## Jobs

See `cron/jobs.md`. Install with `bash cron/install.sh caretaker` (dry run), then `--apply`. Do the same for `librarian`.

Script-only jobs (`--no-agent`) are the backbone: they cost nothing, print only findings, and write a crew receipt for every run, including paused runs.

## Access (grant in this order, one per graduation step in Lab 14)

| Stage | GitHub | Cloud | Vault |
|---|---|---|---|
| Sandbox | none | none | read; inbox write (local files) |
| Shadow | read-only fine-grained token (contents, issues, PRs: read) | read-only role on `receipts/` | inbox via PR |
| PR mode | fine-grained token: contents write + pull requests write on agent-lab, agent-lab-skills, agent-lab-vault | read-only role on `receipts/`; write-only on `crew/` for crew receipts | PRs |

Never: admin, workflows write, or any production write role. Branch protection on `main` must block the token; test it (Lab 0 acceptance).

## Off switch (R29)

`just bots-off` creates `~/.agent-lab/bots.paused` and pauses every Hermes cron job. Every script checks the flag first and writes a `paused` receipt. `just bots-on` reverses it.
