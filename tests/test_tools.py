"""Tests for agent-lab tools and crew scripts. Run: python3 -m unittest discover -s tests -v"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "bots" / "hermes" / "scripts"))

import neutrality_lint  # noqa: E402
import receipt  # noqa: E402
import secret_scan  # noqa: E402
import vault_lint  # noqa: E402


class ReceiptTest(unittest.TestCase):
    def test_write_read_back_and_verify(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out.csv"
            out.write_text("a,b\n1,2\n3,4\n")
            r = receipt.build("demo-job", "ok", [], [str(out)], {"k": "v"})
            self.assertEqual(r["outputs"][0]["rows"], 2)
            path = receipt.write(r, Path(d) / "receipts")
            self.assertEqual(receipt.verify(path), [])
            out.write_text("tampered\n")
            self.assertTrue(any("sha256 changed" in p for p in receipt.verify(path)))

    def test_receipts_are_write_once(self):
        with tempfile.TemporaryDirectory() as d:
            r = receipt.build("demo-job", "ok", [], [], {})
            receipt.write(r, Path(d))
            with self.assertRaises(FileExistsError):
                receipt.write(r, Path(d))


class NeutralityTest(unittest.TestCase):
    rules = neutrality_lint.load_rules()

    def lint(self, text):
        return neutrality_lint.lint_text(text, self.rules)

    def test_clean_copy_passes(self):
        text = ("Final polling averages understated the Democratic margin by about 4 points (margin = D − R). "
                "Error history, both directions: in 2020 polls understated Republicans by a similar amount.")
        errors, _ = self.lint(text)
        self.assertEqual(errors, [])

    def test_loaded_words_and_exhortations_fail(self):
        errors, _ = self.lint("Republicans were crushed. Vote for change.")
        self.assertTrue(any("crushed" in e for e in errors))
        self.assertTrue(any("vote for" in e for e in errors))

    def test_margin_without_sign_convention_fails(self):
        errors, _ = self.lint("The Democrat won by a margin of 6 points.")
        self.assertTrue(any("sign convention" in e for e in errors))

    def test_one_directional_error_fails(self):
        errors, _ = self.lint("Polls overstated Republicans this year (margin = D − R).")
        self.assertTrue(any("both-direction" in e for e in errors))

    def test_quote_ok_marker_allows_attributed_quote(self):
        errors, _ = self.lint('A headline called it a "blue wave". <!-- quote-ok -->')
        self.assertEqual(errors, [])

    def test_code_blocks_are_ignored(self):
        errors, _ = self.lint("```\nrigged = True\n```\nNothing political here.")
        self.assertEqual(errors, [])


class SecretScanTest(unittest.TestCase):
    def test_detects_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "config.py"
            f.write_text('token = "ghp_' + "a" * 36 + '"\n')
            self.assertTrue(secret_scan.scan([f]))

    def test_clean_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ok.py"
            f.write_text("key = os.environ['XAI_API_KEY']\n")
            self.assertEqual(secret_scan.scan([f]), [])


class VaultLintTest(unittest.TestCase):
    def test_frontmatter_links_and_staleness(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "10-labs").mkdir()
            (root / "00-inbox").mkdir()
            (root / "10-labs" / "lab-0.md").write_text(
                "---\ntype: lab\nstatus: open\nowner: owner\nupdated: 2026-12-01\n---\nSee [[lab-1]] and [[missing-note]].\n")
            (root / "10-labs" / "lab-1.md").write_text("no frontmatter\n")
            (root / "00-inbox" / "old.md").write_text(
                "---\ntype: inbox\nstatus: inbox\nowner: hermes\nupdated: 2026-11-01\n---\nold\n")
            errors, warns = vault_lint.lint(root, dt.date(2026, 12, 2))
            self.assertTrue(any("missing-note" in e for e in errors))
            self.assertTrue(any("lab-1.md: missing frontmatter" in e for e in errors))
            self.assertTrue(any("inbox note" in w for w in warns))


class CrewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state"
        self.state.mkdir()
        self.env = dict(os.environ, AGENT_LAB_STATE=str(self.state),
                        AGENT_LAB_CREW_RECEIPTS=str(self.state / "crew-receipts"),
                        AGENT_LAB_WORKSPACE=str(REPO.parent))

    def tearDown(self):
        self.tmp.cleanup()

    def gate(self):
        return subprocess.run([sys.executable, str(REPO / "bots/hermes/scripts/_crew.py"), "gate", "test-job"],
                              env=self.env, capture_output=True, text=True)

    def test_gate_runs_when_not_paused(self):
        self.assertEqual(self.gate().returncode, 0)

    def test_gate_pauses_and_writes_receipt(self):
        (self.state / "bots.paused").write_text("x")
        r = self.gate()
        self.assertEqual(r.returncode, 10)
        receipts = list((self.state / "crew-receipts").glob("test-job__*.json"))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(json.loads(receipts[0].read_text())["status"], "paused")

    def test_gate_fails_closed_without_state(self):
        self.env["AGENT_LAB_STATE"] = str(Path(self.tmp.name) / "nope")
        self.assertEqual(self.gate().returncode, 3)


class H1AuditTest(unittest.TestCase):
    def setUp(self):
        import h1_receipt_audit as h1
        self.h1 = h1
        self.tz = h1.TZ

    def write(self, d: Path, job, when, status="ok", rehearsal=False):
        rec = {"job": job, "status": status, "finished_utc": when.astimezone(dt.timezone.utc).isoformat(), "rehearsal": rehearsal}
        (d / f"{job}__{when.strftime('%Y%m%dT%H%M%S')}.json").write_text(json.dumps(rec))

    def test_missing_failed_and_ok(self):
        now = dt.datetime(2026, 12, 2, 7, 0, tzinfo=self.tz)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.write(d, "ok-job", now - dt.timedelta(hours=3))
            self.write(d, "old-job", now - dt.timedelta(days=3))
            self.write(d, "bad-job", now - dt.timedelta(hours=2), status="fail")
            self.write(d, "rehearsal-job", now - dt.timedelta(hours=2), rehearsal=True)
            spec = [{"job": j, "cadence": "daily", "deadline_local": "06:00"} for j in
                    ("ok-job", "old-job", "bad-job", "rehearsal-job", "never-job")]
            findings = "\n".join(self.h1.audit(spec, [d], now))
            self.assertNotIn("ok-job", findings)
            self.assertIn("MISSING old-job", findings)
            self.assertIn("FAILED  bad-job", findings)
            self.assertIn("REHEARSAL rehearsal-job", findings)
            self.assertIn("MISSING never-job", findings)

    def test_weekly_deadline(self):
        now = dt.datetime(2026, 12, 2, 7, 0, tzinfo=self.tz)  # a Wednesday
        last = self.h1.last_deadline(now, {"cadence": "weekly", "weekday": 4, "deadline_local": "17:00"})
        self.assertEqual(last.weekday(), 4)
        self.assertLess(last, now)


class H5TermsTest(unittest.TestCase):
    def test_seed_cards_are_all_unverified(self):
        import h5_terms_age as h5
        findings = h5.stale_cards(REPO / "contracts" / "sources", dt.date(2026, 12, 2), 90)
        self.assertTrue(findings)
        self.assertTrue(all(f.startswith("UNVERIFIED") for f in findings))


class SourceCardsTest(unittest.TestCase):
    def test_cards_have_required_fields(self):
        for f in (REPO / "contracts" / "sources").glob("*.json"):
            card = json.loads(f.read_text())
            for k in ("source_id", "redistribution", "terms_verified_at", "attribution_text", "pii"):
                self.assertIn(k, card, f.name)
            self.assertEqual(card["source_id"], f.stem)


if __name__ == "__main__":
    unittest.main()


class ControlPlaneTest(unittest.TestCase):
    """Step 1 of the 2026-12-25 plan: HG stays separate, one control plane (ADR-0005)."""

    def test_plan_names_holiday_gauntlet_as_sports_track(self):
        plan = (REPO / "docs" / "plan-v3.md").read_text()
        self.assertIn("holiday-gauntlet", plan)
        self.assertIn("ADR-0005-control-plane", plan)

    def test_control_plane_adr_maps_every_invariant_to_rules(self):
        adr = (REPO / "docs" / "decisions" / "ADR-0005-control-plane.md").read_text()
        for inv in range(1, 8):
            self.assertIn(f"| I{inv} ", adr)
        self.assertIn("R26", adr)

    def test_catalog_has_one_definition_per_metric_and_names_sports_realization(self):
        import re
        catalog = (REPO / "gold" / "catalog.yaml").read_text()
        ids = re.findall(r"^  - id: (\S+)", catalog, re.M)
        self.assertEqual(len(ids), len(set(ids)), "duplicate metric id in gold/catalog.yaml")
        blocks = {m.group(1): m.group(0) for m in re.finditer(
            r"^  - id: (\S+)\n(?:    .*\n?)*", catalog, re.M)}
        for mid in ("forecast.brier", "forecast.log_loss", "forecast.calibration_bin",
                    "forecast.directional_accuracy", "nfl.brier_vs_close"):
            self.assertIn("holiday-gauntlet", blocks[mid], f"{mid} must name its HG realization")
            self.assertEqual(blocks[mid].count("definition:"), 1, f"{mid} must have one definition")
