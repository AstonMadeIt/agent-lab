#!/usr/bin/env python3
"""neutrality_lint — R21 checks for Ballot Ledger copy (drafts, captions, release notes).

    python3 tools/neutrality_lint.py publish/drafts/*.md

Errors (exit 1):
  - banned loaded word (unless the line carries <!-- quote-ok -->)
  - exhortation ("vote for", "should win")
  - a margin is discussed next to party terms but the sign convention (D − R) is never stated
  - a polling/forecast error is discussed next to party terms but no both-direction context exists
Warnings:
  - only one party is named in a document that discusses errors

This is a floor, not a judge: the Grok Bot Red Team and the owner still review.
Standard library only.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

RULES_PATH = Path(__file__).with_name("neutrality_rules.json")


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text())


def _any(patterns, text, regex=False) -> bool:
    for p in patterns:
        if regex:
            if re.search(p, text, flags=re.I):
                return True
        elif re.search(r"(?<![A-Za-z])" + re.escape(p) + r"(?![A-Za-z])", text, flags=re.I):
            return True
    return False


def lint_text(text: str, rules: dict) -> tuple[list[str], list[str]]:
    errors, warns = [], []
    # ignore fenced code blocks
    body = re.sub(r"```.*?```", "", text, flags=re.S)
    lines = body.splitlines()
    for i, line in enumerate(lines, 1):
        if "<!-- quote-ok -->" in line:
            continue
        for w in rules["banned_words"]:
            if re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", line, flags=re.I):
                errors.append(f"line {i}: loaded word '{w}'")
        for e in rules["exhortations"]:
            if re.search(re.escape(e), line, flags=re.I):
                errors.append(f"line {i}: exhortation '{e}'")

    party_patterns = rules["party_terms"]
    mentions_party = any(re.search(p if p.startswith("\\b") else r"(?<![A-Za-z])" + p + r"(?![A-Za-z])", body, flags=re.I)
                         for p in party_patterns)
    if mentions_party and _any(rules["margin_terms"], body) and not _any(rules["sign_convention_patterns"], body, regex=True):
        errors.append("margins are discussed with party terms, but the sign convention (margin = D − R) is never stated")
    if mentions_party and _any(rules["error_terms"], body) and not _any(rules["both_directions_markers"], body):
        errors.append("an error is discussed with party terms, but there is no both-direction context (add an error history or a 'both directions' note)")
    if _any(rules["error_terms"], body):
        dem = re.search(r"democrat", body, flags=re.I)
        rep = re.search(r"republican|\bgop\b", body, flags=re.I)
        if bool(dem) != bool(rep):
            warns.append("only one party is named in a document that discusses errors; check for one-sided selection")
    return errors, warns


def main(argv=None) -> int:
    files = (argv if argv is not None else sys.argv[1:])
    if not files:
        print("usage: neutrality_lint.py FILE [FILE...]", file=sys.stderr)
        return 2
    rules = load_rules()
    total = 0
    for f in files:
        p = Path(f)
        if not p.is_file():
            print(f"ERROR {f}: not a file")
            total += 1
            continue
        errors, warns = lint_text(p.read_text(encoding="utf-8"), rules)
        for w in warns:
            print(f"WARN  {f}: {w}")
        for e in errors:
            print(f"ERROR {f}: {e}")
        total += len(errors)
    print(f"neutrality_lint: {len(files)} file(s), {total} error(s)")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
