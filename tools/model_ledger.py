#!/usr/bin/env python3
"""Ingest the model call ledger JSONL into DuckDB and print a spend/usage report.

    python3 tools/model_ledger.py [--ledger PATH] [--db PATH]

The ledger is append-only JSONL written by tools/gateway.py; this tool only reads it and
rebuilds a queryable ``model_calls`` table (rebuild is idempotent).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER = REPO / "data" / "agent" / "model_calls.jsonl"
DEFAULT_DB = REPO / "data" / "agent" / "model_calls.duckdb"

EMPTY_SCHEMA = """
CREATE TABLE model_calls (
  schema VARCHAR, call_id VARCHAR, created_utc TIMESTAMP, request_id VARCHAR, run_id VARCHAR,
  role VARCHAR, model VARCHAR, provider VARCHAR, model_id VARCHAR, prompt_sha256 VARCHAR,
  prompt_version VARCHAR, status VARCHAR, usage STRUCT(input_tokens BIGINT, output_tokens BIGINT),
  cost_usd DOUBLE, cache_hit BOOLEAN, latency_ms DOUBLE, error VARCHAR
)
"""


def ingest(ledger_path: Path, db_path: Path) -> int:
    import duckdb

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as con:
        con.execute("DROP TABLE IF EXISTS model_calls")
        has_rows = ledger_path.exists() and bool(ledger_path.read_text(encoding="utf-8").strip())
        if has_rows:
            con.execute("CREATE TABLE model_calls AS SELECT * FROM read_json_auto(?, format='newline_delimited')",
                        [str(ledger_path)])
        else:
            con.execute(EMPTY_SCHEMA)
        return int(con.execute("SELECT count(*) FROM model_calls").fetchone()[0])


def report(db_path: Path) -> dict[str, Any]:
    import duckdb

    with duckdb.connect(str(db_path), read_only=True) as con:
        row = con.execute("""
            SELECT count(*) AS calls,
                   count(*) FILTER (WHERE status = 'ok') AS ok_calls,
                   coalesce(sum(cost_usd), 0) AS spend_usd,
                   coalesce(sum(CASE WHEN status = 'ok' THEN usage.input_tokens ELSE 0 END), 0) AS input_tokens,
                   coalesce(sum(CASE WHEN status = 'ok' THEN usage.output_tokens ELSE 0 END), 0) AS output_tokens,
                   count(*) FILTER (WHERE cache_hit) AS cache_hits,
                   count(*) FILTER (WHERE status = 'error') AS errors,
                   count(*) FILTER (WHERE status = 'budget_exceeded') AS budget_stops
            FROM model_calls
        """).fetchone()
        cols = ["calls", "ok_calls", "spend_usd", "input_tokens", "output_tokens", "cache_hits", "errors",
                "budget_stops"]
        totals = dict(zip(cols, row, strict=True))
        cursor = con.execute("""
            SELECT substr(CAST(created_utc AS VARCHAR), 1, 10) AS day, role, model,
                   count(*) AS calls,
                   count(*) FILTER (WHERE status = 'ok') AS ok_calls,
                   coalesce(sum(cost_usd), 0) AS spend_usd
            FROM model_calls
            GROUP BY 1, 2, 3
            ORDER BY 1, 2, 3
        """)
        names = [d[0] for d in cursor.description]
        by_day_role = [dict(zip(names, r, strict=True)) for r in cursor.fetchall()]
    return {"totals": totals, "by_day_role": by_day_role}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)
    count = ingest(args.ledger, args.db)
    payload = {"db": str(args.db), "rows": count, **report(args.db)}
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
