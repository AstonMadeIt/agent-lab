#!/usr/bin/env python3
"""Paper-trading lane checks.

The Grok app may push playbook state to refs/heads/bot/grok/trading.
It may not place orders. This tool fails closed on a live-order playbook,
a kept change without held-back evidence, or a secret-shaped value.

    python3 tools/trading_lane.py check [--require-playbook] [--against SHA]
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANE_BRANCH = "bot/grok/trading"
LANE_REF = f"refs/heads/{LANE_BRANCH}"
PLAYBOOK_REL = "bots/trading/playbook.json"
PAPER_ACTIONS = frozenset({"hold", "paper_buy", "paper_sell"})
SENSITIVE_KEYS = frozenset({
    "api_key", "apikey", "secret", "token", "password", "private_key",
    "authorization", "kalshi_key", "credential", "credentials",
})
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ZERO_SHA = "0" * 40


def alignment(main_sha: str, trading_sha: str, merge_base: str) -> str:
    """aligned: the lane contains main. behind: fast-forward onto main. diverged: needs a merge."""
    shas = (main_sha, trading_sha, merge_base)
    if not all(isinstance(sha, str) and len(sha) >= 7 for sha in shas):
        return "unknown"
    if trading_sha == main_sha or merge_base == main_sha:
        return "aligned"
    if merge_base == trading_sha:
        return "behind"
    return "diverged"


def path_allowed(path: str) -> bool:
    """Paths the paper bot may commit. The guard, workflows, and executor stay off this list."""
    text = path.replace("\\", "/").strip()
    if text.startswith("./"):
        text = text[2:]
    if text.startswith("/") or not text:
        return False
    parts = [part for part in text.split("/") if part != ""]
    if ".." in parts or any(part in {".", ""} for part in parts):
        return False
    name = parts[-1].lower()
    if name.startswith(".env") or name.endswith((".pem", ".key", ".p8", ".p12")):
        return False
    if "secret" in name or "credential" in name:
        return False
    rel = "/".join(parts)
    if rel == PLAYBOOK_REL:
        return True
    if rel.startswith("bots/trading/experiments/"):
        return Path(rel).suffix.lower() in {".md", ".json"}
    if rel.startswith("bots/trading/receipts/"):
        rest = rel[len("bots/trading/receipts/"):]
        return "/" not in rest and rest.endswith(".json") and len(rest) > len(".json")
    return False


def _sensitive(doc: object, where: str) -> list[str]:
    errors: list[str] = []

    def walk(node: object, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                norm = str(key).lower().replace("-", "_")
                if norm in SENSITIVE_KEYS:
                    errors.append(f"{path}.{key} is not allowed in the trading lane")
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")
        elif isinstance(node, str):
            if "ghp_" in node or "github_pat_" in node or "BEGIN PRIVATE KEY" in node or "BEGIN RSA PRIVATE KEY" in node:
                errors.append(f"{path} looks like a secret")

    walk(doc, where)
    return errors


def validate_playbook(doc: object) -> list[str]:
    if not isinstance(doc, dict):
        return ["playbook must be a JSON object"]
    errors = _sensitive(doc, "playbook")
    if doc.get("mode") != "paper":
        errors.append("playbook.mode must be paper")
    if doc.get("orders") is not False:
        errors.append("playbook.orders must be false")
    if doc.get("venue") != "kalshi":
        errors.append("playbook.venue must be kalshi")
    rules = doc.get("rules")
    if not isinstance(rules, list):
        errors.append("playbook.rules must be a list")
    else:
        seen: set[str] = set()
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                errors.append(f"playbook.rules[{index}] must be an object")
                continue
            extra = set(rule) - {"id", "market", "action", "note"}
            if extra:
                errors.append(f"playbook.rules[{index}] has unknown keys {sorted(extra)}")
            rule_id = rule.get("id")
            if not isinstance(rule_id, str) or not rule_id.strip():
                errors.append(f"playbook.rules[{index}].id is required")
            elif rule_id in seen:
                errors.append(f"playbook.rules[{index}].id is duplicated")
            else:
                seen.add(rule_id)
            if rule.get("action") not in PAPER_ACTIONS:
                errors.append(
                    f"playbook.rules[{index}].action must be one of {', '.join(sorted(PAPER_ACTIONS))}"
                )
            if not isinstance(rule.get("market"), str) or not str(rule.get("market")).strip():
                errors.append(f"playbook.rules[{index}].market is required")
            if not isinstance(rule.get("note"), str):
                errors.append(f"playbook.rules[{index}].note is required")
    extra = set(doc) - {"mode", "orders", "venue", "rules"}
    if extra:
        errors.append(f"playbook has unknown keys {sorted(extra)}")
    return errors


def validate_receipt(doc: object, *, playbook_bytes: bytes | None = None, bind_hash: bool = False) -> list[str]:
    if not isinstance(doc, dict):
        return ["receipt must be a JSON object"]
    errors = _sensitive(doc, "receipt")
    if doc.get("job") != "paper-nightly":
        errors.append("receipt.job must be paper-nightly")
    if doc.get("status") not in {"ok", "paused", "refused"}:
        errors.append("receipt.status must be ok, paused, or refused")
    if not isinstance(doc.get("date"), str) or not DATE_RE.match(doc.get("date", "")):
        errors.append("receipt.date must be YYYY-MM-DD")
    if doc.get("orders_placed") != 0:
        errors.append("receipt.orders_placed must be 0")
    kept = doc.get("change_kept")
    if not isinstance(kept, bool):
        errors.append("receipt.change_kept must be a boolean")
        kept = False
    held = doc.get("held_back")
    n = 0
    improved = False
    worse = True
    if not isinstance(held, dict):
        errors.append("receipt.held_back must be an object")
    else:
        extra = set(held) - {"n", "improved", "drawdown_worse"}
        if extra:
            errors.append(f"receipt.held_back has unknown keys {sorted(extra)}")
        n = held.get("n")
        improved = held.get("improved")
        worse = held.get("drawdown_worse")
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            errors.append("receipt.held_back.n must be a non-negative integer")
            n = 0
        if not isinstance(improved, bool):
            errors.append("receipt.held_back.improved must be a boolean")
            improved = False
        if not isinstance(worse, bool):
            errors.append("receipt.held_back.drawdown_worse must be a boolean")
            worse = True
    sha = doc.get("playbook_sha256")
    if not isinstance(sha, str) or (sha and not SHA_RE.match(sha)):
        errors.append("receipt.playbook_sha256 must be empty or 64 hex characters")
        sha = ""
    if kept:
        if not isinstance(n, int) or n < 1 or not improved or worse:
            errors.append("a kept change needs held-back n >= 1, improved true, and drawdown_worse false")
        if not SHA_RE.match(sha):
            errors.append("a kept change needs playbook_sha256")
        elif bind_hash and playbook_bytes is not None and hashlib.sha256(playbook_bytes).hexdigest() != sha:
            errors.append("receipt.playbook_sha256 does not match the playbook")
    if not isinstance(doc.get("note"), str) or not doc.get("note", "").strip():
        errors.append("receipt.note is required")
    extra = set(doc) - {
        "job", "status", "date", "orders_placed", "change_kept", "held_back", "playbook_sha256", "note",
    }
    if extra:
        errors.append(f"receipt has unknown keys {sorted(extra)}")
    return errors


def _load_json(path: Path) -> tuple[object | None, list[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), []
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, [f"{path.name}: {exc.__class__.__name__}: unreadable JSON"]


def _git_changes(repo: Path, against: str) -> tuple[list[str], list[str]]:
    """Changed and added paths between `against` and the worktree, including untracked files."""
    diff = subprocess.run(
        ["git", "diff", "--name-status", "--find-renames", against],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if diff.returncode != 0:
        raise RuntimeError(diff.stderr.strip() or "git diff failed")
    changed: list[str] = []
    added: list[str] = []
    for line in diff.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status, path = parts[0], parts[-1].strip().replace("\\", "/")
        if not path:
            continue
        changed.append(path)
        if status.startswith("A"):
            added.append(path)
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if untracked.returncode != 0:
        raise RuntimeError(untracked.stderr.strip() or "git ls-files failed")
    for path in untracked.stdout.splitlines():
        path = path.strip().replace("\\", "/")
        if path and path not in changed:
            changed.append(path)
            added.append(path)
    return changed, added


def check_repo(repo: Path, *, require_playbook: bool = False, against: str | None = None) -> list[str]:
    errors: list[str] = []
    playbook_path = repo / PLAYBOOK_REL
    playbook_bytes: bytes | None = None
    if playbook_path.is_file():
        playbook_bytes = playbook_path.read_bytes()
        doc, load_errors = _load_json(playbook_path)
        errors.extend(load_errors)
        if doc is not None:
            errors.extend(validate_playbook(doc))
    elif require_playbook:
        errors.append(f"missing {PLAYBOOK_REL}")

    receipts = sorted((repo / "bots" / "trading" / "receipts").glob("*.json")) if (repo / "bots" / "trading" / "receipts").is_dir() else []
    for path in receipts:
        doc, load_errors = _load_json(path)
        errors.extend(f"{path.name}: {item}" for item in load_errors)
        if doc is not None:
            errors.extend(f"{path.name}: {item}" for item in validate_receipt(doc))

    if against and against != ZERO_SHA and set(against) != {"0"}:
        try:
            changed, added = _git_changes(repo, against)
        except RuntimeError as exc:
            return errors + [str(exc)]
        playbook_changed = PLAYBOOK_REL in changed
        new_receipts = [path for path in added if path.startswith("bots/trading/receipts/") and path.endswith(".json")]
        if playbook_changed:
            if not new_receipts:
                errors.append("playbook changed without a new receipt under bots/trading/receipts/")
            elif playbook_bytes is not None:
                for rel in new_receipts:
                    doc, _ = _load_json(repo / rel)
                    if isinstance(doc, dict):
                        errors.extend(
                            f"{rel}: {item}"
                            for item in validate_receipt(doc, playbook_bytes=playbook_bytes, bind_hash=True)
                            if "playbook_sha256" in item or "kept change" in item
                        )
                        if doc.get("change_kept") is not True:
                            errors.append(f"{rel}: playbook changed but change_kept is not true")
        for rel in changed:
            if not path_allowed(rel):
                errors.append(f"path not allowed on the trading lane: {rel}")
    return errors


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(__doc__.strip())
        return 0 if args else 2
    if args[0] != "check":
        print("usage: trading_lane.py check [--require-playbook] [--against SHA]", file=sys.stderr)
        return 2
    against = None
    if "--against" in args:
        index = args.index("--against")
        if index + 1 >= len(args):
            print("--against needs a SHA", file=sys.stderr)
            return 2
        against = args[index + 1]
    errors = check_repo(
        ROOT,
        require_playbook="--require-playbook" in args,
        against=against,
    )
    if errors:
        for item in errors:
            print(item, file=sys.stderr)
        return 1
    print("trading lane ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
