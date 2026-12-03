#!/usr/bin/env python3
"""receipt — write and verify run receipts (R3: a receipt is proof; an HTTP 200 is not).

    python3 tools/receipt.py write --job h1-receipt-audit --status ok \
        --output out.csv --input in.csv --meta findings=0 --dir receipts/local
    python3 tools/receipt.py verify receipts/local/<file>.json

A receipt records inputs and outputs with sha256 and row counts, the identity that
ran the job, the git sha, both clocks (UTC and America/Chicago), and is read back
after writing. Production jobs write receipts to the bucket; this local writer is
for rehearsals, tools and crew jobs. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("America/Chicago")
except Exception:  # noqa: BLE001 - zoneinfo data missing; fall back to UTC and say so
    LOCAL_TZ = None

SCHEMA = "agent-lab.receipt/v1"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def row_count(p: Path) -> int | str | None:
    if p.suffix.lower() == ".parquet":
        try:
            import duckdb
        except ModuleNotFoundError as exc:
            if exc.name != "duckdb":
                raise
            return "unverified: duckdb unavailable"
        with duckdb.connect() as db:
            return db.execute("SELECT count(*) FROM read_parquet(?)", [str(p)]).fetchone()[0]
    if p.suffix.lower() not in (".csv", ".tsv", ".jsonl", ".ndjson", ".txt"):
        return None
    with p.open("rb") as f:
        n = sum(1 for _ in f)
    return max(n - 1, 0) if p.suffix.lower() in (".csv", ".tsv") else n


def describe(paths: list[str]) -> list[dict]:
    out = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            out.append({"path": raw, "exists": False})
            continue
        out.append({"path": raw, "exists": True, "bytes": p.stat().st_size,
                    "sha256": sha256_file(p), "rows": row_count(p)})
    return out


def git_state() -> tuple[str | None, bool]:
    """Return HEAD and whether the worktree is dirty. A dirty sha is not proof of the code that ran."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                                check=True).stdout.strip()
        return head, bool(status)
    except Exception:  # noqa: BLE001 - not a git checkout
        return None, False


def identity() -> str:
    return os.environ.get("AGENT_LAB_IDENTITY") or os.environ.get("AGENT_LAB_BOT") or f"{getpass.getuser()}@{socket.gethostname()}"


def build(job: str, status: str, inputs: list[str], outputs: list[str], meta: dict) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    head, dirty = git_state()
    return {
        "schema": SCHEMA,
        "job": job,
        "status": status,
        "rehearsal": os.environ.get("AGENT_LAB_REHEARSAL", "0") == "1",
        "identity": identity(),
        "git_sha": None if dirty else head,
        "git_head": head,
        "git_dirty": dirty,
        "started_utc": meta.pop("started_utc", None),
        "finished_utc": now.isoformat(),
        "finished_local": now.astimezone(LOCAL_TZ).isoformat() if LOCAL_TZ else None,
        "local_tz": "America/Chicago" if LOCAL_TZ else "UTC (zoneinfo unavailable)",
        "inputs": describe(inputs),
        "outputs": describe(outputs),
        "meta": meta,
    }


def write(receipt: dict, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = receipt["finished_utc"].replace(":", "").replace("-", "")
    path = directory / f"{receipt['job']}__{stamp}.json"
    if path.exists():
        raise FileExistsError(f"{path} already exists (receipts are write-once)")
    with path.open("x") as f:
        f.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    back = json.loads(path.read_text())  # read-back (R3)
    if back != receipt:
        raise RuntimeError(f"read-back mismatch for {path}")
    return path


def verify(path: Path) -> list[str]:
    r = json.loads(path.read_text())
    problems = []
    if r.get("schema") != SCHEMA:
        problems.append(f"unexpected schema {r.get('schema')!r}")
    for o in r.get("outputs", []):
        p = Path(o["path"])
        if not o.get("exists"):
            problems.append(f"{o['path']}: recorded as missing at write time")
        elif not p.exists():
            problems.append(f"{o['path']}: missing now")
        elif sha256_file(p) != o["sha256"]:
            problems.append(f"{o['path']}: sha256 changed since the receipt")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write", help="[WRITE] write a receipt and read it back")
    w.add_argument("--job", required=True)
    w.add_argument("--status", required=True, choices=["ok", "fail", "paused", "skipped"])
    w.add_argument("--input", action="append", default=[])
    w.add_argument("--output", action="append", default=[])
    w.add_argument("--meta", action="append", default=[], help="key=value")
    w.add_argument("--dir", default="receipts/local")
    v = sub.add_parser("verify", help="re-hash outputs against a receipt")
    v.add_argument("path")
    a = ap.parse_args(argv)
    if a.cmd == "write":
        meta = {}
        for kv in a.meta:
            if "=" not in kv:
                ap.error(f"--meta expects key=value, got {kv!r}")
            k, _, val = kv.partition("=")
            meta[k] = val
        path = write(build(a.job, a.status, a.input, a.output, meta), Path(a.dir))
        print(f"[WRITE] {path}")
        return 0
    problems = verify(Path(a.path))
    for p in problems:
        print(f"FAIL {p}")
    print("verify: ok" if not problems else f"verify: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
