"""Shared helpers for Hermes crew scripts (R11 fail closed, R29 off switch, R3 receipts).

Hermes runs script-only cron jobs from $HERMES_HOME/scripts/. The install script
symlinks this folder's files there. Configuration comes from the environment, or
from ~/.agent-lab/crew.env (KEY=VALUE lines) when Hermes does not pass it through.

Contract for every crew script:
  - print findings only; empty stdout means healthy (Hermes treats it as a silent tick)
  - exit 0 when the check ran (with or without findings), non-zero when the check
    itself could not run (Hermes sends an error alert)
  - write a crew receipt for every run, including paused runs
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import socket
import sys
from pathlib import Path

STATE_DIR = Path(os.path.expanduser(os.environ.get("AGENT_LAB_STATE", "~/.agent-lab")))
PAUSE_FLAG = STATE_DIR / "bots.paused"
ENV_FILE = STATE_DIR / "crew.env"


def load_env() -> None:
    """Fill os.environ from ~/.agent-lab/crew.env for keys not already set."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), os.path.expanduser(v.strip().strip('"')))


def workspace() -> Path:
    return Path(os.path.expanduser(os.environ.get("AGENT_LAB_WORKSPACE", "~/agent-lab-workspace")))


def receipts_dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("AGENT_LAB_CREW_RECEIPTS", str(STATE_DIR / "crew-receipts"))))


def check_pause(job: str) -> None:
    """Exit quietly (with a 'paused' receipt) when paused; fail closed when the state is unreadable."""
    try:
        if not STATE_DIR.is_dir():
            print(f"{job}: state dir {STATE_DIR} missing; run bootstrap.sh crew setup (failing closed, R11)", file=sys.stderr)
            sys.exit(3)
        paused = PAUSE_FLAG.exists()
    except OSError as e:
        print(f"{job}: cannot read pause flag ({e}); failing closed (R11)", file=sys.stderr)
        sys.exit(3)
    if paused:
        write_receipt(job, "paused", 0, {"reason": "bots.paused flag present"})
        sys.exit(0)


def write_receipt(job: str, status: str, findings: int, meta: dict | None = None) -> Path:
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    rec = {
        "schema": "agent-lab.crew-receipt/v1",
        "job": job,
        "status": status,
        "findings": findings,
        "identity": os.environ.get("AGENT_LAB_BOT") or f"{getpass.getuser()}@{socket.gethostname()}",
        "finished_utc": now.isoformat(),
        "meta": meta or {},
    }
    d = receipts_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{job}__{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    n = 1
    while path.exists():
        path = d / f"{job}__{now.strftime('%Y%m%dT%H%M%SZ')}_{n}.json"
        n += 1
    path.write_text(json.dumps(rec, indent=2) + "\n")
    if json.loads(path.read_text()) != rec:  # read-back (R3)
        print(f"{job}: receipt read-back mismatch at {path}", file=sys.stderr)
        sys.exit(4)
    return path


def _cli(argv: list[str]) -> int:
    """Shell entry points.

    python3 _crew.py gate JOB            exit 0 = run, 10 = paused (receipt written), 3 = fail closed
    python3 _crew.py receipt JOB STATUS N
    python3 _crew.py workspace           print the workspace path
    """
    load_env()
    if len(argv) >= 2 and argv[0] == "gate":
        try:
            check_pause(argv[1])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            # check_pause exits 0 only when it wrote a paused receipt
            return 10 if code == 0 else code
        return 0
    if len(argv) == 4 and argv[0] == "receipt":
        write_receipt(argv[1], argv[2], int(argv[3]))
        return 0
    if argv == ["workspace"]:
        print(workspace())
        return 0
    print(_cli.__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
