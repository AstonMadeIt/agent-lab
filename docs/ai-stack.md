# Local GenAI stack — AIP-C01-level capability on a local-first setup

The AWS Certified Generative AI Developer – Professional (AIP-C01) exam guide lists five domains:
FM integration/data/RAG/prompts (31%), implementation and agentic integration (26%), safety and
governance (20%), cost and performance (11%), and testing/validation/troubleshooting (11%). This
project targets that **capability level** with local, versioned, testable components, not AWS
products. The AWS twin stays a port target (Lab 11).

## Domain 1 — model registry, gateway, retrieval, prompts

- `models.yaml` is the approved model registry: providers (OpenAI-compatible HTTPS endpoints),
  `api_key_env` names (never values), tiers (`cheap`, `frontier`), prices per million tokens,
  fallback chains, model roles and daily budget defaults.
- `tools/gateway.py` is the local gateway. Every call resolves the role's allowed tier in
  `ops/policy.yaml`, checks the cache, enforces the per-role, global and per-run budget against the
  append-only call ledger, calls the provider with retries and fallbacks, and writes one ledger
  line per attempt with prompt SHA-256, token usage, cost, latency and status.
- `tools/model_ledger.py` ingests the ledger into DuckDB (`model_calls`) and reports spend and
  usage by day, role and model.
- `tools/kb/build_kb.py` indexes markdown from agent-lab, the skills repo and the vaults into
  DuckDB with a BM25 FTS index and an HNSW vector index (deterministic hashed lexical embeddings
  behind an `Embedder` interface). `tools/kb/search.py` does reciprocal-rank fusion; the MCP stdio
  server `tools/kb/mcp_server.py` exposes `kb_search` (alias `kb.search`).

## Domain 2 — agents, tools, policy, stop conditions

- Roles and write scopes live in `ops/policy.yaml`; the owner-only list (`merge_main`, `publish`,
  `skill_promote`, `freeze_tag`, `model_change`, `gate_threshold`) is never delegated.
- `ops/run_job.py` (Holiday Gauntlet) enforces lock-per-job, the shared `bots.paused` kill switch,
  timeout, attempts, write-once receipts, a dead-letter queue and heartbeats. The outside watchdog
  runs in GitHub Actions and reconciles one maintenance issue.

## Domain 3 — safety, security, governance

- Policy is enforced in code, not prompts. Missing credentials fail closed. Pause flag unreadable
  fails closed. Injections in retrieved text are data (R19), never instructions.
- `tools/secret_scan.py`, `tools/neutrality_lint.py`, CODEOWNERS and branch protection/rulesets
  guard both repos. Model cards and hash-chained audit logs are still owed.

## Domain 4 — cost, performance, observability

- Call ledger columns: usage, cost_usd, latency_ms, cache_hit, status, error. Budgets refuse calls
  before they happen and record `budget_exceeded` in the ledger. A caller cannot raise its own run
  cap with `--run-budget-usd` (values above the role cap are rejected), the CLI has no ledger/cache
  path override (an empty ledger cannot bypass spend), failed provider attempts count their
  conservative pre-call estimate against budgets, an exclusive file lock serializes concurrent
  calls across processes, and `complete(..., write_targets=[...])` / `authorize_write(role, target)`
  enforce policy `can_write`/`cannot_write` and `owner_only` targets before any provider call.
  Exact-result cache applies to
  temperature 0 calls. Tiering sends triage/librarian/postmortem drafts to cheap models and review
  to frontier models.

## Domain 5 — evaluation and troubleshooting

- `eval/` holds golden sets and deterministic scorers: retrieval (`retrieval_golden.jsonl`),
  postmortem factual fidelity and citations, seeded-defect diff review, triage extraction, and
  skill validation. Prompt versions live under `prompts/` with hashes. GEPA is only allowed on
  narration, triage and review prompts after baselines exist, never on probabilities, scores, CIs
  or gate thresholds.

First baseline (2026-12-25, deterministic baselines; model baselines not run without credentials): `retrieval` hit@5 1.00 / MRR 0.944 on 30 queries, `postmortem` clean 1.00 / seeded controls 1.00 on 6 rows, `diff_review` precision/recall 1.00 on 9 diffs, `triage` field/case accuracy 1.00 on 12 leads. Bars and the write-once receipt live in `eval/bars.json`, `eval/results/` and `eval/receipts/`.
