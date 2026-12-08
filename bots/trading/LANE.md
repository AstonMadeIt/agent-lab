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

## Ruleset (owner applies; not applied yet)

`docs/github/trading-ruleset.json` blocks deletion and force-push on `bot/grok/trading`, and blocks pushes that touch any path outside the three above. Repository admins and GitHub Actions (app id 15368) bypass it, so the owner can repair the lane and Actions can merge `main`. Apply it before creating the Paper token:

```bash
gh api --method POST repos/AstonMadeIt/agent-lab/rulesets \
  --input docs/github/trading-ruleset.json
```

Then confirm with a token that is not an admin: a commit that edits `bots/trading/LANE.md` on this branch is rejected, and a push to `main` is still rejected. This spec is not active until that POST succeeds.

## Token

Scout's token stays contents-read. Paper gets a second fine-grained token: `agent-lab` only, Contents read and write, Metadata read, no Administration. Create it after the ruleset. Without the ruleset that token can push any unprotected branch, including `lab-*`. Store it in the Paper teammate's Grok Bot login store, never in git.

## Off switch

`just bots-off` cannot reach the Grok app. Pause the Paper routine in the app. The next night must not push.
