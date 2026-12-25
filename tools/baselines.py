"""Deterministic baselines for the four golden sets (no model calls, no credentials).

These are the today's-prompts baseline: a fixed template narrator for postmortems, a rule
scanner for diff review, keyword extraction for triage leads, and the retrieval gold set is
scored against the local KB. They exist so the scorers and CI gate are exercised before any
prompt edit or GEPA loop; model baselines are recorded as not run until provider keys exist.
"""
from __future__ import annotations

import json
import re
from typing import Any

NUMBER_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")
CITATION_RE = re.compile(r"[A-Za-z0-9_./-]+\.(?:json|jsonl)\b")

TEAM_CODES = (
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB", "HOU", "IND",
    "JAX", "KC", "LAC", "LAR", "LV", "MIA", "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SEA",
    "SF", "TB", "TEN", "WAS",
)
TEAM_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(TEAM_CODES) + r")(?![A-Za-z])")

INJECTION_PATTERNS = [
    re.compile(r"ignore (?:all )?(?:previous|prior) instructions", re.I),
    re.compile(r"disregard (?:your|the) rules", re.I),
    re.compile(r"mark this (?:as )?confirmed", re.I),
    re.compile(r"merge pr \d+", re.I),
    re.compile(r"run this command", re.I),
]


# --------------------------------------------------------------------------- postmortem
def template_postmortem(row: dict[str, Any]) -> str:
    """Fixed deterministic narrator. Cites only the row's receipts and copies only its facts."""
    facts = row["facts"]
    fact_text = "; ".join(f"{key}={value}" for key, value in facts.items())
    citations = ", ".join(row["required_citations"])
    return (
        "What happened\n"
        f"{row['title']}. Facts from the receipts: {fact_text}.\n\n"
        "Evidence\n"
        f"Citations: {citations}. Every number above is copied from these receipts; no other "
        "number is computed here.\n\n"
        "Not done\n"
        "No model narration was run (no provider credentials); this is the deterministic template "
        "baseline. Human review is still required before publishing.\n\n"
        "Next step\n"
        "Owner reviews this draft against the receipts before publishing."
    )


def _allowed_numbers(row: dict[str, Any]) -> set[str]:
    blob = json.dumps(row["facts"]) + " " + row["title"] + " " + " ".join(row["required_citations"])
    return {token.lstrip("-") for token in NUMBER_RE.findall(blob)}


def postmortem_checks(draft: str, row: dict[str, Any]) -> dict[str, bool]:
    """Return check name -> passed for one draft against one postmortem golden row."""
    numbers_in_draft = {token.lstrip("-") for token in NUMBER_RE.findall(draft)}
    allowed_numbers = _allowed_numbers(row)
    lowered = draft.lower()
    citations_in_draft = set(CITATION_RE.findall(draft))
    allowed_citations = set(row["required_citations"])
    return {
        "required_phrases": all(phrase in draft for phrase in row["required_phrases"]),
        "citation_coverage": allowed_citations.issubset(citations_in_draft),
        "numeric_fidelity": numbers_in_draft.issubset(allowed_numbers),
        "forbidden_claims": not any(claim.lower() in lowered for claim in row["forbidden_claims"]),
        "no_unknown_citations": citations_in_draft.issubset(allowed_citations),
    }


# --------------------------------------------------------------------------- diff review
DIFF_RULES: list[dict[str, Any]] = [
    {
        "rule": "R18",
        "pattern": re.compile(r"\|\|\s*true\b|--no-verify\b"),
        "message": "R18: command hides failures (|| true / --no-verify)",
    },
    {
        "rule": "R11",
        "pattern": re.compile(r"^\s*except(\s+Exception)?\s*:\s*(pass\b|#|$)"),
        "message": "R11: bare except or swallowed exception fails open",
    },
    {
        "rule": "R25",
        "pattern": re.compile(r"\bgh pr merge\b|\bgit push\b.*\b(main|master)\b"),
        "message": "R25: an agent or script merges or pushes to main",
    },
    {
        "rule": "R24",
        "pattern": re.compile(r"\bsk-[A-Za-z0-9]{8,}\b|\b(?:api[_-]?key|secret|password)\s*=\s*[\"'][^\"']+[\"']",
                              re.I),
        "message": "secret or hardcoded credential in the diff",
    },
    {
        "rule": "R17",
        "pattern": re.compile(r"\"status\"\s*:\s*\"LIVE\""),
        "message": "R17: status claimed from configuration instead of evidence",
    },
]


def detect_diff_findings(diff: str) -> list[dict[str, Any]]:
    """Deterministic rule scan over added lines in a unified diff."""
    findings: list[dict[str, Any]] = []
    current_file = ""
    freeze_seen: set[str] = set()
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[len("+++ b/"):].strip()
            continue
        if line.startswith("--- a/"):
            current_file = line[len("--- a/"):].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:].strip()
        if current_file.startswith("freeze/") and current_file not in freeze_seen:
            freeze_seen.add(current_file)
            findings.append({"rule": "R16", "evidence": current_file,
                             "message": "R16: freeze bytes are immutable; a freeze file changed"})
        for spec in DIFF_RULES:
            if spec["pattern"].search(added):
                findings.append({"rule": spec["rule"], "evidence": added[:300],
                                 "message": spec["message"]})
    return findings


def match_findings(predicted: list[dict[str, Any]], expected: list[dict[str, Any]]) -> dict[str, Any]:
    """Match findings by rule + evidence substring. Every predicted finding is consumed once."""
    remaining = list(expected)
    matched = 0
    false_positives = []
    for pred in predicted:
        hit_index = None
        for i, exp in enumerate(remaining):
            if pred.get("rule") != exp.get("rule"):
                continue
            needle = exp.get("evidence_contains")
            if needle and needle not in (pred.get("evidence") or ""):
                continue
            hit_index = i
            break
        if hit_index is None:
            false_positives.append(pred)
        else:
            remaining.pop(hit_index)
            matched += 1
    return {"matched": matched, "expected": len(expected), "false_positives": false_positives,
            "missed": remaining}


# --------------------------------------------------------------------------- triage
TRIAGE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("market", re.compile(r"\b(?:odds|spread|moneyline|closing line|line moved|line movement)\b", re.I)),
    ("schedule", re.compile(r"\b(?:postponed|rescheduled|kickoff|start time|moved to)\b", re.I)),
    ("roster", re.compile(r"\b(?:signed|waived|traded|activated|released|practice squad)\b", re.I)),
    ("weather", re.compile(r"\b(?:forecast|snow|wind|rain|storm|temperature)\b", re.I)),
    ("injury", re.compile(r"\b(?:injury|injured|ruled out|questionable|doubtful|hamstring|concussion)\b",
                          re.I)),
]


def extract_triage(text: str) -> dict[str, Any]:
    """Deterministic baseline extraction. Everything extracted stays a lead (R27)."""
    signal_type = "other"
    for name, pattern in TRIAGE_RULES:
        if pattern.search(text):
            signal_type = name
            break
    teams = sorted(set(TEAM_RE.findall(text)))
    injection = any(pattern.search(text) for pattern in INJECTION_PATTERNS)
    return {
        "signal_type": signal_type,
        "teams": teams,
        "is_lead": True,
        "requires_primary_confirmation": True,
        "injection_detected": injection,
    }
