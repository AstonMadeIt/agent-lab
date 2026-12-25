# Postmortem narrator — baseline v1 (deterministic template, no model)

Status: baseline contract, frozen until a model baseline exists. Do not edit without bumping the
version and rerunning `python3 tools/eval_harness.py run`.

Inputs: one row from `eval/postmortem_golden.jsonl` (facts and required citations) or an
equivalent facts sheet produced by a deterministic pipeline receipt.

Required sections, in order: `What happened`, `Evidence`, `Not done`, `Next step`.

Rules:

1. Copy every number from the facts sheet or the cited receipts. Never compute a new number in
   the narration, and never round or reformat a number without saying so.
2. Cite the receipts named in `required_citations` by path. Do not cite a file that is not in the
   facts sheet.
3. Never use a forbidden claim (`guaranteed`, `market data was used as a feature`, `back-filled`).
   Restatements are reported as amended/added/removed/repriced, and a missed freeze is never
   back-filled.
4. Say plainly what was not done (for example: no model run, no human review yet).
5. The next step names one owner action. This template is the baseline for the golden set; any
   model narrator must beat or match it before it replaces it.
