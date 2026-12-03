#!/usr/bin/env python3
"""secret_scan — block commits that contain credentials.

    python3 tools/secret_scan.py --staged        # pre-commit: scan staged files
    python3 tools/secret_scan.py PATH [PATH...]  # scan files or directories

Exit 1 when anything matches. Allowlist exact false positives in
tools/secret_scan_allow.txt as `path:line` entries. Standard library only.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERNS = [
    (r"AKIA[0-9A-Z]{16}", "AWS access key id"),
    (r"(?i)aws_secret_access_key\s*[=:]\s*['\"]?[A-Za-z0-9/+=]{40}", "AWS secret key"),
    (r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", "private key"),
    (r"\bghp_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{30,}", "GitHub fine-grained token"),
    (r"\bxai-[A-Za-z0-9]{20,}", "xAI API key"),
    (r"\bsk-[A-Za-z0-9_-]{20,}", "API secret key"),
    (r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b", "Telegram bot token"),
    (r"(?i)\b(api[_-]?key|secret|token|password)\b\s*[=:]\s*['\"][^'\"\s]{16,}['\"]", "hardcoded credential"),
]
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".parquet", ".duckdb", ".ico"}
ALLOW = Path(__file__).with_name("secret_scan_allow.txt")


def allowlist() -> set[str]:
    if not ALLOW.exists():
        return set()
    return {l.strip() for l in ALLOW.read_text().splitlines() if l.strip() and not l.startswith("#")}


def staged_files() -> list[Path]:
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
                         capture_output=True, text=True, check=True).stdout
    return [Path(p) for p in out.splitlines() if p]


def expand(paths: list[str]) -> list[Path]:
    files = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            files += [f for f in p.rglob("*") if f.is_file() and ".git" not in f.parts]
        elif p.is_file():
            files.append(p)
    return files


def scan(files: list[Path]) -> list[str]:
    allow = allowlist()
    hits = []
    compiled = [(re.compile(p), label) for p, label in PATTERNS]
    for f in files:
        if f.suffix.lower() in SKIP_SUFFIXES or not f.is_file() or f.resolve() == Path(__file__).resolve():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for rx, label in compiled:
                if rx.search(line) and f"{f}:{n}" not in allow:
                    hits.append(f"{f}:{n}: possible {label}")
    return hits


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    files = staged_files() if args == ["--staged"] else expand(args or ["."])
    hits = scan(files)
    for h in hits:
        print(f"SECRET {h}")
    print(f"secret_scan: {len(files)} file(s), {len(hits)} finding(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
