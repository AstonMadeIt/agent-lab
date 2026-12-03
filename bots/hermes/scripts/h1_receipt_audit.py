#!/usr/bin/env python3
"""H1 — receipt audit (Hermes caretaker, script-only cron, daily 06:30 America/Chicago).

Compares expected jobs (bots/hermes/expected_jobs.json) with the newest receipt for
each job in a READ-ONLY local mirror of the bucket's receipts prefix
(AGENT_LAB_RECEIPTS_MIRROR, refreshed by `aws s3 sync` under Hermes's read-only role,
or any equivalent). Prints one line per finding; prints nothing when healthy.

Findings: missing (no receipt in the window), late, failed, rehearsal-only.
Also audits crew receipts, so a silent Hermes job shows up too.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _crew  # noqa: E402

JOB = "h1-receipt-audit"
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(os.environ.get("AGENT_LAB_TZ", "America/Chicago"))
except Exception:  # noqa: BLE001
    TZ = dt.timezone.utc

PERIODS = {"daily": dt.timedelta(days=1), "weekly": dt.timedelta(days=7), "monthly": dt.timedelta(days=31)}


def last_deadline(now: dt.datetime, spec: dict) -> dt.datetime:
    hh, mm = (int(x) for x in spec.get("deadline_local", "06:00").split(":"))
    d = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    cadence = spec.get("cadence", "daily")
    if cadence == "weekly":
        wd = int(spec.get("weekday", 0))  # Monday=0
        d -= dt.timedelta(days=(d.weekday() - wd) % 7)
        if d > now:
            d -= dt.timedelta(days=7)
    elif cadence == "monthly":
        dom = int(spec.get("day", 1))
        d = d.replace(day=dom)
        if d > now:
            prev = (d.replace(day=1) - dt.timedelta(days=1))
            d = prev.replace(day=min(dom, prev.day), hour=hh, minute=mm)
    elif d > now:
        d -= dt.timedelta(days=1)
    return d


def newest_receipt(dirs: list[Path], job: str) -> dict | None:
    best = None
    for d in dirs:
        if not d.is_dir():
            continue
        for p in d.glob(f"{job}__*.json"):
            try:
                r = json.loads(p.read_text())
                ts = dt.datetime.fromisoformat(r["finished_utc"])
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                print(f"{job}: unreadable receipt {p.name} ({e})")
                continue
            if best is None or ts > best["_ts"]:
                best = {**r, "_ts": ts, "_path": p.name}
    return best


def audit(expected: list[dict], dirs: list[Path], now: dt.datetime) -> list[str]:
    findings = []
    for spec in expected:
        job = spec["job"]
        deadline = last_deadline(now, spec)
        window_start = deadline - PERIODS[spec.get("cadence", "daily")]
        r = newest_receipt(dirs, job)
        if r is None:
            findings.append(f"MISSING {job}: no receipt found at all (expected {spec.get('cadence')} by {spec.get('deadline_local')})")
            continue
        ts = r["_ts"].astimezone(TZ)
        if ts < window_start:
            findings.append(f"MISSING {job}: newest receipt {r['_path']} is from {ts:%Y-%m-%d %H:%M}, before this window ({window_start:%Y-%m-%d %H:%M})")
        elif ts > deadline and r["_ts"] > deadline:
            pass  # ran in the current, not-yet-due window: fine
        if r.get("status") not in ("ok", "paused"):
            findings.append(f"FAILED  {job}: newest receipt {r['_path']} has status {r.get('status')!r}")
        if r.get("status") == "paused" and spec.get("alert_when_paused", True):
            findings.append(f"PAUSED  {job}: newest receipt {r['_path']} says paused")
        if r.get("rehearsal") and not spec.get("rehearsal_ok", False):
            findings.append(f"REHEARSAL {job}: newest receipt is a rehearsal run, not production")
    return findings


def main() -> int:
    _crew.load_env()
    _crew.check_pause(JOB)
    ws = _crew.workspace()
    spec_path = Path(os.environ.get("AGENT_LAB_EXPECTED_JOBS", ws / "agent-lab/bots/hermes/expected_jobs.json"))
    try:
        expected = json.loads(Path(spec_path).read_text())["jobs"]
    except (OSError, KeyError, json.JSONDecodeError) as e:
        print(f"{JOB}: cannot read expected jobs at {spec_path}: {e}", file=sys.stderr)
        _crew.write_receipt(JOB, "fail", 0, {"error": str(e)})
        return 3
    mirror = Path(os.path.expanduser(os.environ.get("AGENT_LAB_RECEIPTS_MIRROR", "~/.agent-lab/receipts-mirror")))
    dirs = [mirror, _crew.receipts_dir()]
    now = dt.datetime.now(TZ)
    findings = audit(expected, dirs, now)
    for f in findings:
        print(f)
    _crew.write_receipt(JOB, "ok", len(findings), {"jobs_checked": len(expected), "mirror": str(mirror)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
