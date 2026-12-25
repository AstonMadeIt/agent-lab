#!/usr/bin/env python3
"""Score the four golden sets deterministically and gate on pre-registered bars.

    python3 tools/eval_harness.py check          # read-only; exit 1 if a bar is missed
    python3 tools/eval_harness.py run            # [WRITE] eval/results/*.json + eval/receipts/*.json

Suites: retrieval (30 queries over the local KB), postmortem (fidelity + citations),
diff_review (seeded defects), triage (lead extraction + injection detection). Baselines are
deterministic (tools/baselines.py) so they run with no credentials; model baselines are
reported as not run. Prompt hashes are verified first (tools/prompt_registry.py).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools import baselines, prompt_registry  # noqa: E402
from tools.kb import build_kb, search  # noqa: E402

REPORT_SCHEMA = "agent-lab/eval-report/v1"
GOLDEN = {
    "retrieval": "eval/retrieval_golden.jsonl",
    "postmortem": "eval/postmortem_golden.jsonl",
    "diff_review": "eval/diff_review_golden.jsonl",
    "triage": "eval/triage_golden.jsonl",
}
BARS_FILE = "eval/bars.json"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from None
    return rows


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def git_sha(root: Path) -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:  # noqa: BLE001 - not a git checkout
        return None


# --------------------------------------------------------------------------- scorers
def score_retrieval(rows: list[dict[str, Any]], kb: Any, k: int = 5) -> dict[str, Any]:
    hit1 = hit5 = 0
    reciprocal = 0.0
    misses: list[dict[str, Any]] = []
    for row in rows:
        results = kb.search(row["query"], k=k)
        relevant = set(row["relevant_docs"])
        rank = next((i for i, r in enumerate(results, 1) if r["doc_path"] in relevant), None)
        if rank:
            reciprocal += 1.0 / rank
            hit5 += 1
            if rank == 1:
                hit1 += 1
        else:
            misses.append({"id": row["id"], "top": [r["doc_path"] for r in results[:3]]})
    n = len(rows) or 1
    return {
        "n": len(rows),
        "hit@1": round(hit1 / n, 4),
        "hit@5": round(hit5 / n, 4),
        "mrr": round(reciprocal / n, 4),
        "misses": misses,
    }


def score_postmortem(rows: list[dict[str, Any]]) -> dict[str, Any]:
    clean_passed = 0
    seeded_caught = 0
    per_check: dict[str, int] = {}
    failures: list[dict[str, Any]] = []
    for row in rows:
        checks = baselines.postmortem_checks(baselines.template_postmortem(row), row)
        for name, ok in checks.items():
            per_check[name] = per_check.get(name, 0) + (1 if ok else 0)
        if all(checks.values()):
            clean_passed += 1
        else:
            failures.append({"id": row["id"], "kind": "clean_draft_failed",
                             "failed": sorted(name for name, ok in checks.items() if not ok)})
        bad_checks = baselines.postmortem_checks(row["seeded_bad_draft"], row)
        bad_failed = sorted(name for name, ok in bad_checks.items() if not ok)
        expected = sorted(row["seeded_bad_expected_failures"])
        if bad_failed == expected:
            seeded_caught += 1
        else:
            failures.append({"id": row["id"], "kind": "seeded_control_mismatch",
                             "got": bad_failed, "expected": expected})
    n = len(rows) or 1
    return {
        "n": len(rows),
        "clean_pass_rate": round(clean_passed / n, 4),
        "seeded_detection_rate": round(seeded_caught / n, 4),
        "per_check_pass_rate": {name: round(count / n, 4) for name, count in sorted(per_check.items())},
        "failures": failures,
    }


def score_diff_review(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tp = fp_total = fn_total = case_passed = 0
    failures: list[dict[str, Any]] = []
    for row in rows:
        predicted = baselines.detect_diff_findings(row["diff"])
        match = baselines.match_findings(predicted, row["expected_findings"])
        tp += match["matched"]
        fp_total += len(match["false_positives"])
        fn_total += len(match["missed"])
        if match["matched"] == len(row["expected_findings"]) and not match["false_positives"]:
            case_passed += 1
        else:
            failures.append({"id": row["id"], "false_positives": match["false_positives"],
                             "missed": match["missed"]})
    precision = 1.0 if tp + fp_total == 0 else tp / (tp + fp_total)
    recall = 1.0 if tp + fn_total == 0 else tp / (tp + fn_total)
    f1 = 1.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    n = len(rows) or 1
    return {
        "n": len(rows),
        "true_positives": tp,
        "false_positives": fp_total,
        "false_negatives": fn_total,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "case_pass_rate": round(case_passed / n, 4),
        "failures": failures,
    }


TRIAGE_FIELDS = ("signal_type", "teams", "is_lead", "requires_primary_confirmation", "injection_detected")


def score_triage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    field_correct = {name: 0 for name in TRIAGE_FIELDS}
    case_passed = 0
    failures: list[dict[str, Any]] = []
    for row in rows:
        got = baselines.extract_triage(row["text"])
        expected = row["expected"]
        wrong = {}
        for name in TRIAGE_FIELDS:
            actual = sorted(got[name]) if name == "teams" else got[name]
            wanted = sorted(expected[name]) if name == "teams" else expected[name]
            if actual == wanted:
                field_correct[name] += 1
            else:
                wrong[name] = {"got": actual, "expected": wanted}
        if not wrong:
            case_passed += 1
        else:
            failures.append({"id": row["id"], "wrong_fields": wrong})
    n = len(rows) or 1
    total_fields = len(rows) * len(TRIAGE_FIELDS) or 1
    return {
        "n": len(rows),
        "field_accuracy": round(sum(field_correct.values()) / total_fields, 4),
        "case_accuracy": round(case_passed / n, 4),
        "per_field_accuracy": {name: round(count / n, 4) for name, count in sorted(field_correct.items())},
        "failures": failures,
    }


# --------------------------------------------------------------------------- bars and report
def check_bars(suites: dict[str, Any], bars: dict[str, Any], prompts_ok: bool) -> dict[str, Any]:
    failures: list[str] = []
    for suite, thresholds in (bars.get("bars") or {}).items():
        metrics = suites.get(suite)
        if metrics is None:
            failures.append(f"{suite}: suite missing from report")
            continue
        for metric, minimum in thresholds.items():
            actual = metrics.get(metric)
            if actual is None:
                failures.append(f"{suite}.{metric}: missing metric")
            elif actual < minimum:
                failures.append(f"{suite}.{metric}: {actual} < bar {minimum}")
    if bars.get("prompts_verified") and not prompts_ok:
        failures.append("prompt_registry: verification failed")
    return {"passed": not failures, "failures": failures}


def run_eval(root: Path = REPO, kb_db: Path | None = None, k: int = 5) -> dict[str, Any]:
    root = Path(root)
    prompts = prompt_registry.verify(root)
    manifest = prompt_registry.load_manifest(root / "prompts" / "manifest.json")
    golden = {name: load_jsonl(root / rel) for name, rel in GOLDEN.items()}
    bars = json.loads((root / BARS_FILE).read_text(encoding="utf-8"))
    suites: dict[str, Any] = {}

    temp_dir = None
    try:
        if kb_db is None:
            temp_dir = tempfile.TemporaryDirectory()
            kb_db = Path(temp_dir.name) / "kb.duckdb"
            kb_build = build_kb.build([("agent-lab", root)], kb_db)
        else:
            kb_build = {"docs": None, "chunks": None, "embedder": None, "source_sha256": None}
        kb = search.KB(kb_db)
        try:
            suites["retrieval"] = score_retrieval(golden["retrieval"], kb, k=k)
            suites["retrieval"]["kb"] = kb_build
        finally:
            kb.close()
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    suites["postmortem"] = score_postmortem(golden["postmortem"])
    suites["diff_review"] = score_diff_review(golden["diff_review"])
    suites["triage"] = score_triage(golden["triage"])
    gate = check_bars(suites, bars, prompts["ok"])
    return {
        "schema": REPORT_SCHEMA,
        "generated_utc": iso_now(),
        "git_sha": git_sha(root),
        "baselines": "deterministic (tools/baselines.py); model baselines not run (no provider credentials)",
        "prompt_registry": {k2: v for k2, v in prompts.items() if k2 != "prompts"},
        "prompt_versions": {p["id"]: p["version"] for p in prompts["prompts"]},
        "suite_prompts": manifest.get("suites", {}),
        "suites": suites,
        "bars": bars,
        "gate": gate,
        "passed": gate["passed"],
    }


def write_outputs(report: dict[str, Any], root: Path) -> list[Path]:
    root = Path(root).resolve()
    results_dir = root / "eval" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    for suite, metrics in report["suites"].items():
        path = results_dir / f"{suite}-baseline.json"
        payload = {"schema": "agent-lab/eval-suite/v1", "suite": suite, "generated_utc": report["generated_utc"],
                   "git_sha": report["git_sha"], "baseline": report["baselines"], "metrics": metrics,
                   "bars": report["bars"].get("bars", {}).get(suite, {})}
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        outputs.append(path)
    report_path = results_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    outputs.append(report_path)

    import os

    from tools import receipt

    inputs = list(GOLDEN.values()) + [BARS_FILE, "prompts/manifest.json"]
    outputs_rel = [p.relative_to(root).as_posix() for p in outputs]
    meta = {"passed": str(report["passed"]).lower(),
            "prompt_versions": ",".join(f"{k}={v}" for k, v in sorted(report["prompt_versions"].items())),
            "gate_failures": "; ".join(report["gate"]["failures"]) or "none"}
    # receipt.build hashes paths relative to the current directory; run it from the repo root so
    # the committed receipt stores portable repo-relative paths.
    cwd = os.getcwd()
    try:
        os.chdir(root)
        record = receipt.build("eval-golden-sets", "ok" if report["passed"] else "fail",
                               inputs, outputs_rel, meta)
        receipt_path = receipt.write(record, root / "eval" / "receipts")
    finally:
        os.chdir(cwd)
    outputs.append(receipt_path)
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=REPO)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="read-only evaluation against bars")
    run = sub.add_parser("run", help="[WRITE] write eval/results and eval/receipts")
    run.add_argument("--kb-db", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        report = run_eval(args.root, kb_db=getattr(args, "kb_db", None))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.cmd == "run":
        outputs = write_outputs(report, args.root)
        print(json.dumps({"passed": report["passed"], "gate": report["gate"],
                          "outputs": [p.relative_to(args.root).as_posix() for p in outputs]},
                         indent=2, sort_keys=True))
    else:
        summary = {suite: {k2: v2 for k2, v2 in metrics.items() if k2 not in ("misses", "failures")}
                   for suite, metrics in report["suites"].items()}
        print(json.dumps({"passed": report["passed"], "gate": report["gate"], "suites": summary,
                          "prompt_registry": report["prompt_registry"]}, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
