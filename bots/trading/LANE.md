# Trading lane

The paper bot runs on the Grok computer. This branch is its log.

`bot/grok/trading` receives one file a day, `bots/trading/log/YYYY-MM-DD.md`, the same scorecard the bot already posts in chat at 9:00 America/Chicago. `main` stays the lab. The nightly self-improving loop stays off until you say otherwise.

The repository is public, so the scorecard is public. Do not put keys in it.

## A scorecard

```markdown
# YYYY-MM-DD

- as_of: 09:00 America/Chicago
- mode: paper
- orders_placed: 0
- bot: healthy
- nightly_loop: off

## Exit rules
- rule name — what the paper book did today

## Playbook rules
- rule name — hit rate from the bot's own log
```

Numbers come from the bot's run. An empty section is fine. `orders_placed` stays 0.

## Push

A contents-write token on `agent-lab` only, stored in the Grok login store, is enough. Scout's token stays contents-read. `main` already rejects a direct push. Do not force-push this branch. If the push fails, the chat scorecard still stands.

`docs/github/trading-ruleset.json` can also block force-push and deletion on this branch. It does not restrict paths. It is optional.
