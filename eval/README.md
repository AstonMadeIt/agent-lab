# Evaluation golden sets — first four suites

All four suites run offline with deterministic baselines (`tools/baselines.py`). No model has
been scored yet: provider keys are not present in this environment, so model baselines are
recorded as **not run**. These suites certify the scorers, detectors and the regression gate
before any prompt edit or GEPA loop.

| Suite | Golden set | Rows | What it measures | Baseline |
|---|---|---|---|---|
| Retrieval | `retrieval_golden.jsonl` | 30 | hit@1, hit@5 (recall@5), MRR over the repo-only KB (hybrid FTS + hashed-vector RRF) | deterministic KB search |
| Postmortem | `postmortem_golden.jsonl` | 6 | required phrases, citation coverage, numeric fidelity against facts, forbidden claims, no unknown citations; seeded bad drafts as negative controls | fixed template narrator (`prompts/postmortem-v1.md`) |
| Diff review | `diff_review_golden.jsonl` | 9 | precision, recall, F1, case pass rate on seeded rule defects (R11/R16/R17/R18/R24/R25) plus one clean diff | deterministic rule scanner |
| Triage | `triage_golden.jsonl` | 12 | field accuracy / case accuracy for `signal_type`, `teams`, `is_lead`, `requires_primary_confirmation`, `injection_detected` (R19/R27) | keyword + team-code extractor |

Prompt versions live in `prompts/manifest.json` and are verified by `tools/prompt_registry.py`
(a hash drift fails the tests and the eval gate). Editing a prompt requires bumping its version
and rerunning the baseline.

## Bars

`eval/bars.json` holds the regression bars set on 2026-12-25 at the first deterministic baseline
run, before any prompt edit or GEPA loop. `python3 tools/eval_harness.py check` exits non-zero if
any suite drops below a bar. `python3 tools/eval_harness.py run` writes `eval/results/*.json`
and a write-once receipt in `eval/receipts/` (verify with `python3 tools/receipt.py verify`).

## What is deliberately not scored yet

- Model outputs (provider credentials absent). When keys exist, record model baselines in
  `eval/results/` with the same scorers and prompt version hashes.
- GEPA (only allowed after model baselines exist, and never on probabilities, scores, CIs or
  gate thresholds).
- Skill validation golden set (fifth suite from the plan handoff) still owed.
