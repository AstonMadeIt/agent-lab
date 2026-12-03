#!/usr/bin/env python3
"""H5 — source terms age (Hermes caretaker, script-only cron, monthly on the 1st).

Lists source cards in agent-lab/contracts/sources/*.json whose terms were never
verified or were verified more than AGENT_LAB_TERMS_MAX_DAYS (default 90) ago.
An LLM job (H5 follow-up) re-reads only the flagged terms pages. Prints nothing
when every card is fresh. R24.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _crew  # noqa: E402

JOB = "h5-terms-age"


def stale_cards(card_dir: Path, today: dt.date, max_days: int) -> list[str]:
    out = []
    for p in sorted(card_dir.glob("*.json")):
        try:
            card = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            out.append(f"UNREADABLE {p.name}: {e}")
            continue
        when = card.get("terms_verified_at")
        if not when:
            out.append(f"UNVERIFIED {card.get('source_id', p.stem)}: terms never verified ({card.get('terms_url') or 'no terms_url yet'})")
            continue
        try:
            age = (today - dt.date.fromisoformat(when[:10])).days
        except ValueError:
            out.append(f"BAD-DATE {card.get('source_id', p.stem)}: terms_verified_at={when!r}")
            continue
        if age > max_days:
            out.append(f"STALE {card.get('source_id', p.stem)}: verified {age} days ago ({card.get('terms_url')})")
    return out


def main() -> int:
    _crew.load_env()
    _crew.check_pause(JOB)
    card_dir = _crew.workspace() / "agent-lab" / "contracts" / "sources"
    if not card_dir.is_dir():
        print(f"{JOB}: {card_dir} missing", file=sys.stderr)
        _crew.write_receipt(JOB, "fail", 0, {"error": "card dir missing"})
        return 3
    findings = stale_cards(card_dir, dt.date.today(), int(os.environ.get("AGENT_LAB_TERMS_MAX_DAYS", "90")))
    for f in findings:
        print(f)
    _crew.write_receipt(JOB, "ok", len(findings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
