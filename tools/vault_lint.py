#!/usr/bin/env python3
"""vault_lint — keep the Obsidian vault usable by people and agents.

    python3 tools/vault_lint.py ../agent-lab-vault [--today 2026-12-02] [--json]

Errors (exit 1): missing/invalid frontmatter keys, broken [[wikilinks]].
Warnings: inbox notes older than 7 days, open handoffs older than 14 days,
          notes with `updated` older than 90 days in 10-labs/ and 20-sources/.
Templates (90-templates/) and .obsidian/ are skipped. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

REQUIRED = ("type", "status", "owner", "updated")
SKIP_DIRS = {".obsidian", ".git", ".trash", "90-templates"}
LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


def frontmatter(text: str) -> dict | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    data = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, _, v = line.partition(":")
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def notes(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.md") if not (set(p.relative_to(root).parts) & SKIP_DIRS))


def parse_date(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(s[:10])
    except (ValueError, TypeError):
        return None


def lint(root: Path, today: dt.date) -> tuple[list[str], list[str]]:
    errors, warns = [], []
    all_md = notes(root)
    names = {p.stem.lower() for p in root.rglob("*.md") if ".git" not in p.parts}
    for p in all_md:
        rel = p.relative_to(root)
        if rel.name in ("README.md", "AGENTS.md"):
            continue
        text = p.read_text(encoding="utf-8")
        fm = frontmatter(text)
        if fm is None:
            errors.append(f"{rel}: missing frontmatter")
            continue
        for k in REQUIRED:
            if not fm.get(k):
                errors.append(f"{rel}: frontmatter '{k}' missing")
        updated = parse_date(fm.get("updated", ""))
        if fm.get("updated") and updated is None:
            errors.append(f"{rel}: 'updated' must be an ISO date (YYYY-MM-DD)")
        for target in LINK_RE.findall(text):
            stem = Path(target.strip()).stem.lower()
            if stem not in names:
                errors.append(f"{rel}: broken link [[{target.strip()}]]")
        if updated:
            age = (today - updated).days
            top = rel.parts[0]
            if top == "00-inbox" and age > 7:
                warns.append(f"{rel}: inbox note is {age} days old; file it or archive it")
            if top == "40-handoffs" and fm.get("status") == "open" and age > 14:
                warns.append(f"{rel}: open handoff is {age} days old")
            if top in ("10-labs", "20-sources") and age > 90:
                warns.append(f"{rel}: not updated in {age} days")
    return errors, warns


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vault")
    ap.add_argument("--today", help="override today's date (YYYY-MM-DD) for tests")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.vault)
    if not root.is_dir():
        print(f"vault_lint: {root} is not a directory", file=sys.stderr)
        return 2
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    errors, warns = lint(root, today)
    if a.json:
        print(json.dumps({"errors": errors, "warnings": warns}, indent=2))
    else:
        for w in warns:
            print(f"WARN  {w}")
        for e in errors:
            print(f"ERROR {e}")
        print(f"vault_lint: {len(notes(root))} note(s), {len(errors)} error(s), {len(warns)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
