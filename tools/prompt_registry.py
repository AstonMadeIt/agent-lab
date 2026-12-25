#!/usr/bin/env python3
"""Prompt registry: verify prompt files against prompts/manifest.json (sha256 + version).

    python3 tools/prompt_registry.py verify

A prompt edit must bump its version and update the manifest hash in the same commit; the eval
gate and tests fail on drift. This is the guard that lets golden baselines stay meaningful.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO / "prompts" / "manifest.json"
SCHEMA = "agent-lab/prompts/v1"


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"{path}: expected schema {SCHEMA}")
    return data


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root: Path = REPO, manifest_path: Path | None = None) -> dict[str, Any]:
    """Return {'ok': bool, 'checked': n, 'problems': [...], 'prompts': [...]}."""
    manifest_path = manifest_path or root / "prompts" / "manifest.json"
    manifest = load_manifest(manifest_path)
    problems: list[str] = []
    seen: set[str] = set()
    prompts = manifest.get("prompts") or []
    if not prompts:
        problems.append("manifest has no prompts")
    for entry in prompts:
        pid = entry.get("id")
        if not pid or pid in seen:
            problems.append(f"duplicate or missing prompt id: {pid!r}")
            continue
        seen.add(pid)
        rel = entry.get("path", "")
        target = (root / rel).resolve()
        root_resolved = root.resolve()
        if root_resolved not in target.parents:
            problems.append(f"{pid}: path escapes repository: {rel}")
            continue
        if not target.exists():
            problems.append(f"{pid}: missing file {rel}")
            continue
        actual = sha256_file(target)
        if actual != entry.get("sha256"):
            problems.append(f"{pid}: sha256 drift for {rel} (manifest {entry.get('sha256', '')[:12]}, "
                            f"file {actual[:12]}); bump the prompt version and manifest")
        if not entry.get("version"):
            problems.append(f"{pid}: version is required")
    return {"ok": not problems, "checked": len(prompts), "problems": problems,
            "prompts": [{"id": p.get("id"), "version": p.get("version"), "role": p.get("role"),
                         "path": p.get("path")} for p in prompts]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--root", type=Path, default=REPO)
    args = parser.parse_args(argv)
    try:
        result = verify(args.root)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
