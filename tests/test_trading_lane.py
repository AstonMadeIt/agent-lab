"""Paper-trading lane: alignment, path allowlist, paper-only playbook and receipts."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import trading_lane  # noqa: E402


def _playbook(**overrides):
    doc = {"mode": "paper", "orders": False, "venue": "kalshi", "rules": []}
    doc.update(overrides)
    return doc


def _receipt(**overrides):
    doc = {
        "job": "paper-nightly",
        "status": "ok",
        "date": "2026-12-08",
        "orders_placed": 0,
        "change_kept": False,
        "held_back": {"n": 0, "improved": False, "drawdown_worse": False},
        "playbook_sha256": "",
        "note": "no strategy",
    }
    doc.update(overrides)
    return doc


class AlignmentTest(unittest.TestCase):
    def test_contains_main(self):
        self.assertEqual(trading_lane.alignment("aaa1111", "bbb2222", "aaa1111"), "aligned")

    def test_same_tip(self):
        self.assertEqual(trading_lane.alignment("aaa1111", "aaa1111", "aaa1111"), "aligned")

    def test_behind(self):
        self.assertEqual(trading_lane.alignment("bbb2222", "aaa1111", "aaa1111"), "behind")

    def test_diverged(self):
        self.assertEqual(trading_lane.alignment("bbb2222", "ccc3333", "aaa1111"), "diverged")

    def test_unknown(self):
        self.assertEqual(trading_lane.alignment("", "aaa1111", "aaa1111"), "unknown")


class PathTest(unittest.TestCase):
    def test_allows_playbook_log_and_receipts(self):
        self.assertTrue(trading_lane.path_allowed("bots/trading/playbook.json"))
        self.assertTrue(trading_lane.path_allowed("bots/trading/experiments/2026-12-08.md"))
        self.assertTrue(trading_lane.path_allowed("bots/trading/experiments/README.md"))
        self.assertTrue(trading_lane.path_allowed("bots/trading/receipts/2026-12-08-seed.json"))

    def test_rejects_control_plane_and_traversal(self):
        for path in (
            "bots/trading/LANE.md",
            ".github/workflows/trading-guard.yml",
            "tools/trading_lane.py",
            "pipelines/nfl_week.py",
            "bots/trading/experiments/../../pipelines/x.py",
            "bots/trading/experiments/bot.py",
            "bots/trading/receipts/nested/x.json",
            "bots/trading/receipts/note.md",
            "/bots/trading/playbook.json",
            "bots/trading/playbook.json/extra",
            "bots/trading/experiments/.env",
            "bots/trading/experiments/kalshi.pem",
        ):
            self.assertFalse(trading_lane.path_allowed(path), path)


class PlaybookTest(unittest.TestCase):
    def test_empty_paper_playbook_passes(self):
        self.assertEqual(trading_lane.validate_playbook(_playbook()), [])

    def test_orders_must_be_false(self):
        for orders in (True, "false", 0, None):
            errors = trading_lane.validate_playbook(_playbook(orders=orders))
            self.assertTrue(any("orders must be false" in item for item in errors), orders)

    def test_paper_actions_only(self):
        rule = {"id": "r1", "market": "KXEXAMPLE-26", "action": "hold", "note": "no position"}
        self.assertEqual(trading_lane.validate_playbook(_playbook(rules=[rule])), [])
        rule["action"] = "place_order"
        errors = trading_lane.validate_playbook(_playbook(rules=[rule]))
        self.assertTrue(any("action" in item for item in errors))

    def test_rejects_secret_keys(self):
        errors = trading_lane.validate_playbook(_playbook(api_key="not-a-real-key"))
        self.assertTrue(any("not allowed" in item for item in errors))


class ReceiptTest(unittest.TestCase):
    def test_seed_shape_passes(self):
        self.assertEqual(trading_lane.validate_receipt(_receipt()), [])

    def test_kept_change_needs_held_back_evidence(self):
        errors = trading_lane.validate_receipt(_receipt(change_kept=True))
        self.assertTrue(any("kept change" in item for item in errors))

    def test_kept_change_binds_hash(self):
        raw = b'{"mode":"paper"}\n'
        digest = trading_lane.hashlib.sha256(raw).hexdigest()
        doc = _receipt(
            change_kept=True,
            held_back={"n": 12, "improved": True, "drawdown_worse": False},
            playbook_sha256=digest,
        )
        self.assertEqual(trading_lane.validate_receipt(doc, playbook_bytes=raw, bind_hash=True), [])
        doc["playbook_sha256"] = "a" * 64
        errors = trading_lane.validate_receipt(doc, playbook_bytes=raw, bind_hash=True)
        self.assertTrue(any("does not match" in item for item in errors))

    def test_orders_placed_must_be_zero(self):
        errors = trading_lane.validate_receipt(_receipt(orders_placed=1))
        self.assertTrue(any("orders_placed" in item for item in errors))


class RulesetSpecTest(unittest.TestCase):
    def test_lane_stays_pushable_and_not_a_second_main(self):
        spec = json.loads((REPO / "docs/github/trading-ruleset.json").read_text())
        self.assertEqual(spec["conditions"]["ref_name"]["include"], [trading_lane.LANE_REF])
        self.assertEqual(spec["enforcement"], "active")
        kinds = [rule["type"] for rule in spec["rules"]]
        self.assertIn("non_fast_forward", kinds)
        self.assertIn("deletion", kinds)
        self.assertIn("file_path_restriction", kinds)
        self.assertNotIn("pull_request", kinds)
        self.assertNotIn("required_linear_history", kinds)
        actors = {(item["actor_type"], item["actor_id"]) for item in spec["bypass_actors"]}
        self.assertIn(("RepositoryRole", 5), actors)
        self.assertIn(("Integration", 15368), actors)

    def test_workflows_name_the_lane(self):
        align = (REPO / ".github/workflows/trading-align.yml").read_text()
        guard = (REPO / ".github/workflows/trading-guard.yml").read_text()
        self.assertIn(trading_lane.LANE_BRANCH, align)
        self.assertIn(trading_lane.LANE_BRANCH, guard)
        self.assertNotIn("pull_request", align)


class DiffGateTest(unittest.TestCase):
    def test_playbook_edit_requires_a_bound_receipt(self):
        with self._repo() as repo:
            errors = trading_lane.check_repo(repo, require_playbook=True, against="HEAD~1")
        self.assertTrue(any("change_kept is not true" in item or "without a new receipt" in item for item in errors), errors)

    def _repo(self):
        import tempfile

        class _Ctx:
            def __enter__(self_inner):
                self_inner.tmp = tempfile.TemporaryDirectory()
                root = Path(self_inner.tmp.name)
                subprocess.run(["git", "init", "-q"], cwd=root, check=True)
                self_inner.commit = [
                    "git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q",
                ]
                lane = root / "bots" / "trading"
                (lane / "receipts").mkdir(parents=True)
                (lane / "experiments").mkdir()
                playbook = lane / "playbook.json"
                playbook.write_text(json.dumps(_playbook()) + "\n")
                (lane / "receipts" / "2026-12-08-seed.json").write_text(json.dumps(_receipt()) + "\n")
                subprocess.run(["git", "add", "."], cwd=root, check=True)
                subprocess.run([*self_inner.commit, "-m", "seed"], cwd=root, check=True)
                playbook.write_text(json.dumps(_playbook(rules=[
                    {"id": "r1", "market": "KXEXAMPLE-26", "action": "hold", "note": "watch"}
                ])) + "\n")
                subprocess.run(["git", "add", "bots/trading/playbook.json"], cwd=root, check=True)
                subprocess.run([*self_inner.commit, "-m", "edit"], cwd=root, check=True)
                self_inner.root = root
                return root

            def __exit__(self_inner, *args):
                self_inner.tmp.cleanup()

        return _Ctx()


if __name__ == "__main__":
    unittest.main()
