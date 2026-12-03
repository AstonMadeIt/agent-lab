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
        elif all(old[k] == new[k] for k in old if k != "home_moneyline"):
            kind = "repriced"
        else:
            kind = "amended"  # Includes a simultaneous score and price change.
        counts[kind] += 1
        changes.append({"game_id": key, "kind": kind, "as_reported": old, "net": new})

    def totals(rows):
        return {"games": len(rows), "points": sum(r["home_score"] + r["away_score"] for r in rows.values())}

    return {"counts": counts, "as_reported": totals(before), "net": totals(after), "changes": changes}


def replay(db, raw, fixture, out):
    db.execute("""create temp table staged as select game_id, home_team, away_team,
        home_score::integer as home_score, away_score::integer as away_score,
        home_moneyline::integer as home_moneyline, 'nflverse' as attribution,
        'unverified' as license from read_csv(?, all_varchar=true)
        where season='2024' and week='1' and game_type='REG'""", [str(raw)])
    valid = db.execute("""select count(*)=16 and count(distinct game_id)=16
        and count(home_score)=16 and count(away_score)=16 from staged""").fetchone()[0]
    if not valid:
        raise ValueError("Expected 16 unique completed games in 2024 REG week 1")
    # This catalog is dedicated to the pinned rehearsal. CTAS atomically commits
    # the baseline at v1; restarting after that commit resumes the correction.
    db.execute("create table if not exists lake.games as select * from staged order by game_id")
    mismatch = db.execute("""select count(*) from (
        select * from staged except all select * from lake.games at (version => 1)
        union all by name (select * from lake.games at (version => 1) except all select * from staged)
    )""").fetchone()[0]
    if mismatch:
        raise ValueError("Original catalog snapshot differs from the pinned week")
    baseline = read_games(db, 1)
    key = fixture["game_id"]
    if baseline[key]["home_score"] != fixture["home_score_as_reported"]:
        raise ValueError("Correction precondition failed")
    if snapshot(db) == 1:
        db.execute("update lake.games set home_score=? where game_id=?", [fixture["home_score_fixture"], key])
    net_version = snapshot(db)
    corrected = read_games(db, net_version)
    expected = {**baseline, key: {**baseline[key], "home_score": fixture["home_score_fixture"]}}
    if corrected != expected or net_version != 2:
        raise ValueError("Unexpected catalog state: correction must change exactly the fixture game")
    report = restatement(baseline, corrected)
    report.update(label="REHEARSAL: synthetic score correction", snapshots={"as_reported": 1, "net": net_version})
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
            db.execute("attach 'ducklake:data/rehearsal/week.duckdb' as lake (data_path 'data/rehearsal/lake-files', data_inlining_row_limit 0)")
            replay(db, raw, json.loads(FIXTURE.read_text()), out)
        record = receipt.build(JOB, "ok", inputs, [str(p) for p in sorted(out.iterdir())], meta.copy())
        if [p["rows"] for p in record["outputs"] if p["path"].endswith(".parquet")] != [16, 16]:
            raise ValueError("Parquet read-back did not verify 16 games at both versions")
    except Exception as exc:
        receipt.write(receipt.build(JOB, "fail", inputs, [], {**meta, "error": str(exc)}), ROOT / "receipts")
        raise
    print(receipt.write(record, ROOT / "receipts"))


if __name__ == "__main__":
    main()
