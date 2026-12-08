# Trading lane

The paper playbook lives on `bot/grok/trading`. `main` stays the lab. This file is the law. The playbook file is experiment state and is not on `main`, so a nightly edit does not collide when `main` is merged in.

`AstonMadeIt/agent-lab` is a **public** repository. A push to this lane is public. Do not put keys, account ids, or a strategy you want kept private on this branch. Make the repository private first if that is what you want.

## What is aligned

Aligned means `bot/grok/trading` contains every commit on `main`. The `trading-align` workflow merges `main` into the lane on each push to `main` and again at 11:15 UTC. It fails closed on a conflict. It does not force-push.

As of 2026-12-08 the repository's Actions permission is read-only, so that push fails until the owner sets Actions workflow permissions to read and write. Until then, alignment is a manual merge by the owner.

## What the Paper teammate may change

- `bots/trading/playbook.json`
- `bots/trading/experiments/*.md` and `*.json`
- `bots/trading/receipts/*.json`

Nothing else. Not this file, not workflows, not `tools/trading_lane.py`, not pipelines, not the lake. The executor stays on the Grok computer. Nightly self-edits are playbook edits, not rewrites of the guard.

## Playbook

`mode` is `paper`. `orders` is false. `venue` is `kalshi`. `rules` is a list of `{id, market, action, note}`. `action` is `hold`, `paper_buy`, or `paper_sell`. Unknown keys fail the check. Market data is read-only. This lane never places an order.

A kept change needs a new receipt in the same commit: `held_back.n >= 1`, `improved: true`, `drawdown_worse: false`, `orders_placed: 0`, and `playbook_sha256` equal to the playbook bytes. No held-back sample, no kept change.

## What GitHub can actually lock

This repository is public. GitHub's file-path push rule is for private and internal repositories. It is not the control here. `docs/github/trading-ruleset-private.json` is that rule, and it stays unapplied until the repository is private.

While the repository is public, branch rulesets can block force-push and deletion on the lane (`docs/github/trading-ruleset.json`) and can limit who may push every other branch (`docs/github/trading-branch-writers.json`). They cannot stop a push that edits `LANE.md` on the lane itself.

`trading-guard.yml` runs from the commit that was just pushed. A lane writer can change it, a merge commit skips its path diff, and a red run leaves the commit public. `trading-audit.yml` runs from `main` and uses `main`'s checker against the lane tip. That is a detector. It does not unpublish a commit.

## Token

Held. Do not create a Paper token while this repository is public. Scout's token stays contents-read. A contents-write token, even after the public branch rulesets, can still push any path on `bot/grok/trading`.

Create a token only after all of these are true: the repository is private, `trading-ruleset-private.json` is applied, and a non-admin push that edits `bots/trading/LANE.md` on the lane is rejected. Store that token in the Paper teammate's Grok Bot login store, never in git. The owner's own pushes to `main` stay rejected by the existing protection (`GH006` on the lab note).

## Rulesets (owner applies; none of these are applied)

Public lane, safe to apply. Blocks force-push and deletion. Does not restrict paths.

```bash
gh api --method POST repos/AstonMadeIt/agent-lab/rulesets \
  --input docs/github/trading-ruleset.json
```

Public writers rule. Blocks non-admins from pushing any branch except the lane. Apply it, then push a scratch commit to a `lab-*` branch with the owner account. If that push is rejected, delete the ruleset. Repository role id 5 is admin. This still does not unlock a Paper token.

```bash
gh api --method POST repos/AstonMadeIt/agent-lab/rulesets \
  --input docs/github/trading-branch-writers.json
```

Private path rule. Apply only after the repository is private.

```bash
gh api --method POST repos/AstonMadeIt/agent-lab/rulesets \
  --input docs/github/trading-ruleset-private.json
```

## Off switch

`just bots-off` cannot reach the Grok app. Pause the Paper routine in the app. The next night must not push.
