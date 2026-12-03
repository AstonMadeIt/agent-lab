import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import receipt

try:
    import duckdb
except ImportError:
    duckdb = None


class ParquetReceipt(unittest.TestCase):
    def test_explicitly_unverified_without_duckdb(self):
        with patch.dict(sys.modules, duckdb=None):
            self.assertIn("unverified", receipt.row_count(Path("missing.parquet")))

    @unittest.skipUnless(duckdb, "install DuckDB for read-back")
    def test_counts_real_parquet_and_rejects_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "games.parquet"
            with duckdb.connect() as db:
                db.execute("copy (from range(7)) to ? (format parquet)", [str(path)])
            self.assertEqual(receipt.row_count(path), 7)
            path.write_bytes(b"not parquet")
            with self.assertRaises(duckdb.Error):
                receipt.row_count(path)


@unittest.skipUnless(duckdb, "install DuckDB for snapshot rehearsal")
class Week(unittest.TestCase):
    def test_all_change_types(self):
        from pipelines.nfl_week import restatement
        row = {"home_score": 1, "away_score": 2, "home_moneyline": -100}
        before = dict.fromkeys("abcd", row)
        after = {"b": row, "c": {**row, "home_score": 2}, "d": {**row, "home_moneyline": None}, "e": row}
        report = restatement(before, after)
        self.assertEqual(set(report["counts"].values()), {1})
        self.assertEqual((report["as_reported"]["points"], report["net"]["points"]), (12, 13))

    def test_schema_change_is_not_a_reprice_and_null_scores_are_not_zero(self):
        from pipelines.nfl_week import restatement
        row = {"home_score": 1, "away_score": 2, "home_moneyline": -100}
        report = restatement({"a": row}, {"a": {**row, "new_col": 1}})
        self.assertEqual((report["counts"]["amended"], report["counts"]["repriced"]), (1, 0))
        missing = restatement({"a": {**row, "home_score": None}}, {"a": row})
        self.assertIsNone(missing["as_reported"]["points"])

    def test_two_fresh_catalogs_reproduce_and_time_travel_holds(self):
        from pipelines.nfl_week import replay
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "week.csv"
            raw.write_text("game_id,home_team,away_team,home_score,away_score,home_moneyline,season,week,game_type\n"
                           + "".join(f"{i},A,B,1,2,,2024,1,REG\n" for i in range(16)))
            hashes = []
            for run in ("first", "second"):
                out = root / run
                out.mkdir()
                with duckdb.connect() as db:
                    db.execute(f"attach 'ducklake:{out}/catalog.duckdb' as lake")
                    replay(db, raw, {"game_id": "0", "home_score_as_reported": 1, "home_score_fixture": 2}, out)
                hashes.append([receipt.sha256_file(out / name) for name in ("as_reported.parquet", "net.parquet", "restatement.json")])
                self.assertEqual(json.loads((out / "restatement.json").read_text())["counts"]["unchanged"], 15)
            self.assertEqual(*hashes)
            with duckdb.connect() as db:
                db.execute(f"attach 'ducklake:{root}/first/catalog.duckdb' as lake")
                self.assertEqual(db.execute("select home_score, value_origin from lake.games at (version => 1) where game_id='0'").fetchone(), (1, "source"))
                self.assertEqual(db.execute("select home_score, value_origin from lake.games at (version => 2) where game_id='0'").fetchone(), (2, "rehearsal-fixture"))
