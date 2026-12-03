"""Replay one pinned week into a dedicated local DuckLake. Run from the repo root."""
import datetime as dt
import json
import os
from pathlib import Path
from tempfile import mkdtemp

import duckdb
from tools import receipt

ROOT = Path("data/rehearsal")
SOURCE = "https://raw.githubusercontent.com/nflverse/nfldata/93649e1ed75abfe9b8459693a43880ad486c0a3a/data/games.csv"
SHA = "546a16014fd12ef69bc0bcf8dc07e266741a42646b6c3fc1ae243e7e0009b0c1"
FIXTURE = Path("tests/fixtures/score-correction.json")
JOB = "nfl-week-slice"


def snapshot(db):
    return db.execute("select max(snapshot_id) from lake.snapshots()").fetchone()[0]


def read_games(db, version):
    cursor = db.execute(f"select * from lake.games at (version => {int(version)}) order by game_id")
    fields = [c[0] for c in cursor.description]
    return {r[0]: dict(zip(fields, r)) for r in cursor.fetchall()}


def restatement(before, after):
    counts = dict.fromkeys(["added", "removed", "amended", "repriced", "unchanged"], 0)
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old is None:
            kind = "added"
        elif new is None:
            kind = "removed"
        elif new == old:
            counts["unchanged"] += 1
            continue
        elif set(old) != set(new) or any(old[k] != new[k] for k in old if k != "home_moneyline"):
            kind = "amended"  # A new or removed column is not a reprice.
        else:
            kind = "repriced"
        counts[kind] += 1
        changes.append({"game_id": key, "kind": kind, "as_reported": old, "net": new})

    def totals(rows):
        scores = [(r.get("home_score"), r.get("away_score")) for r in rows.values()]
        complete = all(home is not None and away is not None for home, away in scores)
        return {"games": len(rows), "points": sum(h + a for h, a in scores) if complete else None}

    return {"counts": counts, "as_reported": totals(before), "net": totals(after), "changes": changes}


def replay(db, raw, fixture, out):
    db.execute("""create temp table staged as select game_id, home_team, away_team,
        home_score::integer as home_score, away_score::integer as away_score,
        home_moneyline::integer as home_moneyline, 'nflverse' as attribution,
        'unverified' as license, 'source' as value_origin from read_csv(?, all_varchar=true)
        where season='2024' and week='1' and game_type='REG'""", [str(raw)])
    valid = db.execute("""select count(*)=16 and count(distinct game_id)=16
        and count(home_score)=16 and count(away_score)=16 from staged""").fetchone()[0]
    if not valid:
        raise ValueError("Expected 16 unique completed games in 2024 REG week 1")
    # Caller attaches a new catalog. Snapshot 0 is the empty attach; snapshot 1
    # must be this baseline, never a table left by an earlier invocation.
    db.execute("create table lake.games as select * from staged order by game_id")
    if snapshot(db) != 1:
        raise ValueError("Expected a fresh catalog whose first commit is the baseline")
    baseline = read_games(db, 1)
    key = fixture["game_id"]
    if baseline[key]["home_score"] != fixture["home_score_as_reported"]:
        raise ValueError("Correction precondition failed")
    db.execute("""update lake.games set home_score=?, value_origin='rehearsal-fixture'
               where game_id=?""", [fixture["home_score_fixture"], key])
    net_version = snapshot(db)
    corrected = read_games(db, net_version)
    expected = {**baseline, key: {**baseline[key], "home_score": fixture["home_score_fixture"],
                                  "value_origin": "rehearsal-fixture"}}
    if corrected != expected or net_version != 2:
        raise ValueError("Unexpected catalog state: correction must change exactly the fixture game")
    report = restatement(baseline, corrected)
    report.update(label="REHEARSAL: synthetic score correction — home_score is a fixture, not a source value",
                  snapshots={"as_reported": 1, "net": net_version})
    for label, version in report["snapshots"].items():
        db.execute(f"copy (select * from lake.games at (version => {version}) order by game_id) to ? (format parquet)",
                   [str(out / f"{label}.parquet")])
    (out / "restatement.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    if os.environ.get("AGENT_LAB_REHEARSAL") != "1":
        raise SystemExit("Requires AGENT_LAB_REHEARSAL=1")
    ROOT.mkdir(parents=True, exist_ok=True)
    raw = ROOT / "raw/games.csv"
    out = Path(mkdtemp(prefix="run-", dir=ROOT))
    meta = {"source_url": SOURCE, "started_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    inputs = list(map(str, [raw, FIXTURE]))
    try:
        if receipt.sha256_file(raw) != SHA:
            raise ValueError("Source hash differs from the pinned capture")
        with duckdb.connect() as db:
            db.execute(f"attach 'ducklake:{out / 'catalog.duckdb'}' as lake (data_path '{out / 'files'}', data_inlining_row_limit 0)")
            replay(db, raw, json.loads(FIXTURE.read_text()), out)
            meta["duckdb"] = duckdb.__version__
            meta["ducklake_extension"] = db.execute("select extension_version from duckdb_extensions() where extension_name='ducklake'").fetchone()[0]
            meta["ducklake_catalog"] = db.execute("select value from __ducklake_metadata_lake.ducklake_metadata where key='version'").fetchone()[0]
        artifacts = [out / name for name in ("as_reported.parquet", "net.parquet", "restatement.json")]
        record = receipt.build(JOB, "ok", inputs, [str(p.relative_to(Path.cwd())) for p in artifacts], meta.copy())
        if [p["rows"] for p in record["outputs"] if p["path"].endswith(".parquet")] != [16, 16]:
            raise ValueError("Parquet read-back did not verify 16 games at both versions")
    except Exception as exc:
        receipt.write(receipt.build(JOB, "fail", inputs, [], {**meta, "error": str(exc)}), ROOT / "receipts")
        raise
    print(receipt.write(record, ROOT / "receipts"))


if __name__ == "__main__":
    main()
