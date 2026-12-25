---
type: decision
status: proposed
owner: owner
updated: 2026-12-25
---

# ADR-0005 — Control plane across agent-lab and Holiday Gauntlet

## Context

`holiday-gauntlet` (HG) is a live, public benchmark with its own immutable tags, receipt
verification, CI, Pages deploy and invariants I1–I7. `agent-lab` holds the rulebook (R1–R29),
skills, vault, crew roles and metric catalog, but its labs are still mostly paper. Merging the
two mid-season would break HG's provenance chain (receipts name commit SHAs and tags in its own
history) and expose a live public claim to practice-lab churn. Keeping them disconnected would
duplicate skills, metric definitions, model configuration and agent policy.

## Decision

Keep the code, data, CI, Pages, tags and tokens **separate**. Share one **control plane** made of
versioned files that both repos reference:

| Control-plane piece | Canonical home | How HG uses it |
|---|---|---|
| Skills | `agent-lab-skills/skills/` (proposals in `incoming/` via `skillctl`) | Repo-local runbooks stay in `holiday-gauntlet/skills/`; reusable procedures are proposed to `incoming/` with provenance |
| Handoffs | `agent-lab-vault/40-handoffs/` (and the gauntlet vault) | One template and frontmatter for both projects |
| Rules and autonomy charter | `agent-lab/AGENTS.md`, this ADR, `ops/policy.yaml` | HG's `ops/run_job.py` enforces the same policy and pause flag |
| Metric definitions | `agent-lab/gold/catalog.yaml` (R7) | `forecast.*` entries name HG's tagged-only scorer as the sports realization; no second formula |
| Model and prompt registry | `agent-lab/models.yaml`, `prompts/`, `eval/` | HG may use the same gateway for narrative-only calls; never for probabilities, scores, CIs or gate thresholds |

HG is declared the realized **Gridiron / sports track** of `docs/plan-v3.md`. The older
`gridiron/` rehearsal track is retired (superseded by HG); Ballot Ledger stays in `agent-lab`.

Write authority stays per repo: only HG's pipeline writes `freeze/` and `scores/`; only the owner
merges to `main` in either repo and publishes; agents propose branches and PRs.

## Invariant ↔ rule mapping

| HG invariant | agent-lab rules | Enforcement |
|---|---|---|
| I1 zero-leakage PIT | R3, R7, R11 | Future-perturbation tests in HG; `point-in-time-features` skill |
| I2 market read-only | hard constraint (no orders/bets); R19 | DQ gate `market_readonly`; market never in features |
| I3 atomic freeze + Git tag | R1, R3, R16 | `os.link` write-once, annotated tags, CI byte check, missed = `MISSED_FREEZE` |
| I4 DQ circuit breaker | R11, R18 | DQ FAIL halts freeze; no `|| true`; job runner fails closed |
| I5 deterministic math, bounded agents | R7, R19, R25, R29 | Code/SQL own numbers; LLM narrates from receipts only; budgets and kill switch |
| I6 tagged-only scoring | R3, R16, R17 | Scorer reads `git show <tag>:...`; untagged/verifiable exclusions counted |
| I7 one-command replay | R3, R18, R20 | `uv sync && pytest && build_site`; receipts linked on every claim |

Political rules R21–R24 (neutrality, race identity, versioned geography, attribution) apply to
`agent-lab` Ballot Ledger outputs; HG publishes no political copy and runs `neutrality_lint` only
if it ever drafts political text. R26 (cross-family review) applies to both repos.

## Consequences

- Two CI systems, one skill manifest per target, one handoff template, one pause flag.
- Branch protection and CODEOWNERS are required on **both** repos; HG `main` is currently
  unprotected and is fixed as part of this ADR. HG uses a repository ruleset (`protect-main`) with
  required check `tests + receipt verification`, PR required and non-fast-forward/deletion blocked;
  the repository admin role has an explicit bypass so the owner can still land a freeze commit and
  tag inside the T-10m window. Non-admin identities (bots, app tokens) cannot push or merge.
- A future merge is not forbidden but requires its own ADR and a provenance migration plan.

## Acceptance

- Both repos protect `main` (PR + required CI check) and carry `.github/CODEOWNERS`.
- `docs/plan-v3.md` names HG as the sports track and retires the `gridiron/` rehearsal repo.
- `skillctl validate` and `skillctl drift` run in CI for the skills repo.
- `gold/catalog.yaml` has one definition per `forecast.*` metric, with HG named as the owner of
  the sports realization.
