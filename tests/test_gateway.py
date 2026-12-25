"""Tests for the local model gateway, budgets, ledger and registry (stdlib + pyyaml + duckdb)."""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import gateway  # noqa: E402
import model_ledger  # noqa: E402

NOW = datetime(2026, 12, 25, 19, 0, tzinfo=UTC)


def write_configs(d: Path, *, daily_budget: float = 5.0, role_budget: float = 2.0,
                  run_budget: float = 1.0) -> tuple[Path, Path]:
    models = {
        "schema": "agent-lab/models/v1",
        "defaults": {"max_output_tokens": 100, "temperature": 0, "timeout_seconds": 5, "max_retries": 1,
                     "retry_backoff_seconds": 0, "daily_budget_usd": daily_budget},
        "providers": {
            "fake-a": {"kind": "openai-compatible", "base_url": "https://a.invalid/v1", "api_key_env": "FAKE_A_KEY"},
            "fake-b": {"kind": "openai-compatible", "base_url": "https://b.invalid/v1", "api_key_env": "FAKE_B_KEY"},
        },
        "models": [
            {"id": "cheap-a", "provider": "fake-a", "model_id": "m-cheap-a", "tier": "cheap",
             "price_per_mtok_in": 0.20, "price_per_mtok_out": 0.80, "roles": ["triage", "reviewer"],
             "fallbacks": ["cheap-b"]},
            {"id": "cheap-b", "provider": "fake-b", "model_id": "m-cheap-b", "tier": "cheap",
             "price_per_mtok_in": 0.40, "price_per_mtok_out": 1.60, "roles": ["triage"]},
            {"id": "frontier-a", "provider": "fake-a", "model_id": "m-frontier-a", "tier": "frontier",
             "price_per_mtok_in": 2.00, "price_per_mtok_out": 8.00, "roles": ["reviewer", "builder"]},
        ],
    }
    policy = {
        "schema": "agent-lab/policy/v1",
        "owner_only": ["merge_main"],
        "roles": {
            "triage": {"tiers": ["cheap"], "daily_budget_usd": role_budget, "run_budget_usd": run_budget,
                       "can_write": ["vault_inbox"], "cannot_write": ["scores", "freeze", "main"]},
            "reviewer": {"tiers": ["cheap", "frontier"], "daily_budget_usd": role_budget,
                         "run_budget_usd": run_budget, "can_write": ["issues", "pull_request_comments"],
                         "cannot_write": ["any_code", "main", "scores", "freeze"]},
            "builder": {"tiers": ["frontier"], "daily_budget_usd": role_budget, "run_budget_usd": run_budget,
                        "can_write": ["branch_only", "docs", "tests", "tools", "ops", "prompts"],
                        "cannot_write": ["freeze", "scores", "main", "publish", "skills_canonical"]},
        },
    }
    mp, pp = d / "models.yaml", d / "policy.yaml"
    mp.write_text(yaml.safe_dump(models), encoding="utf-8")
    pp.write_text(yaml.safe_dump(policy), encoding="utf-8")
    return mp, pp


class FakeTransport:
    def __init__(self, fail_models: set[str] | None = None, fail_providers: set[str] | None = None,
                 content: str = "ok", usage: dict | None = None):
        self.calls: list[dict] = []
        self.fail_models = fail_models or set()
        self.fail_providers = fail_providers or set()
        self.content = content
        self.usage = usage or {"input_tokens": 100, "output_tokens": 50}

    def __call__(self, provider_cfg, api_key, request):
        self.calls.append({"provider": provider_cfg["base_url"], "api_key": api_key, "request": request})
        if request["model_id"] in self.fail_models:
            raise gateway.ProviderError(f"boom for {request['model_id']}")
        return {"content": f"{self.content}:{request['model_id']}", "usage": self.usage}


class RegistryTest(unittest.TestCase):
    def test_real_registry_and_policy_validate(self):
        models = gateway.load_models(REPO / "models.yaml")
        policy = gateway.load_policy(REPO / "ops" / "policy.yaml")
        summary = gateway.validate_registry(models, policy)
        self.assertGreaterEqual(summary["roles"], 6)
        self.assertGreaterEqual(summary["models"], 2)
        text = (REPO / "models.yaml").read_text(encoding="utf-8")
        self.assertNotIn("sk-", text)
        self.assertNotIn("api_key:", text)

    def test_validation_rejects_secret_and_bad_references(self):
        with tempfile.TemporaryDirectory() as d:
            mp, pp = write_configs(Path(d))
            models = gateway.load_models(mp)
            models["providers"]["fake-a"]["api_key"] = "hardcoded"
            models["models"][0]["fallbacks"] = ["missing-model"]
            policy = gateway.load_policy(pp)
            with self.assertRaises(gateway.ConfigError) as ctx:
                gateway.validate_registry(models, policy)
            self.assertIn("never in models.yaml", str(ctx.exception))
            self.assertIn("missing-model", str(ctx.exception))


class GatewayTest(unittest.TestCase):
    def make(self, d: Path, transport: FakeTransport, env: dict | None = None, **cfg):
        mp, pp = write_configs(d, **cfg)
        return gateway.Gateway(mp, pp, transport=transport, env=env if env is not None else {"FAKE_A_KEY": "a-secret"},
                               ledger_path=d / "calls.jsonl", cache_dir=d / "cache",
                               sleep_fn=lambda _: None, now_fn=lambda: NOW)

    def test_call_records_ledger_cost_and_usage(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport)
            result = gw.complete("triage", "hello world", run_id="run-1", prompt_version="triage/v1")
            self.assertFalse(result["cached"])
            self.assertEqual(result["model"], "cheap-a")
            self.assertEqual(result["usage"], {"input_tokens": 100, "output_tokens": 50})
            expected = round(100 / 1e6 * 0.20 + 50 / 1e6 * 0.80, 8)
            self.assertEqual(result["cost_usd"], expected)
            rows = [json.loads(line) for line in (Path(d) / "calls.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["run_id"], "run-1")
            self.assertEqual(row["prompt_version"], "triage/v1")
            self.assertEqual(row["cost_usd"], expected)
            self.assertEqual(len(row["prompt_sha256"]), 64)
            self.assertNotIn("hello world", json.dumps(row))
            self.assertEqual(len(transport.calls), 1)

    def test_role_daily_budget_blocks_before_the_provider_call(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport, role_budget=0.000001, run_budget=1.0)
            with self.assertRaises(gateway.BudgetExceeded):
                gw.complete("triage", "a long enough prompt to cost something")
            self.assertEqual(transport.calls, [])
            rows = [json.loads(line) for line in (Path(d) / "calls.jsonl").read_text().splitlines()]
            self.assertEqual(rows[-1]["status"], "budget_exceeded")
            self.assertIn("daily budget", rows[-1]["error"])

    def test_run_budget_blocks_second_call_in_same_run(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport(usage={"input_tokens": 1000, "output_tokens": 1000})
            gw = self.make(Path(d), transport, role_budget=10.0, run_budget=0.001)
            gw.complete("triage", "first", run_id="run-b", run_budget_usd=0.001)
            with self.assertRaises(gateway.BudgetExceeded) as ctx:
                gw.complete("triage", "second", run_id="run-b", run_budget_usd=0.001)
            self.assertIn("run run-b budget", str(ctx.exception))
            self.assertEqual(len(transport.calls), 1)

    def test_cache_hit_avoids_second_provider_call(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport)
            first = gw.complete("triage", "same prompt")
            second = gw.complete("triage", "same prompt")
            self.assertFalse(first["cached"])
            self.assertTrue(second["cached"])
            self.assertEqual(second["cost_usd"], 0.0)
            self.assertEqual(len(transport.calls), 1)
            rows = [json.loads(line) for line in (Path(d) / "calls.jsonl").read_text().splitlines()]
            self.assertEqual([r["cache_hit"] for r in rows], [False, True])

    def test_fallback_after_provider_error_and_error_is_logged(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport(fail_models={"m-cheap-a"}, content="fallback")
            gw = self.make(Path(d), transport, env={"FAKE_A_KEY": "a", "FAKE_B_KEY": "b"})
            result = gw.complete("triage", "hello")
            self.assertEqual(result["model"], "cheap-b")
            self.assertTrue(result["content"].startswith("fallback:"))
            rows = [json.loads(line) for line in (Path(d) / "calls.jsonl").read_text().splitlines()]
            self.assertEqual([r["status"] for r in rows], ["error", "error", "ok"])
            self.assertTrue(all(r["request_id"] == rows[0]["request_id"] for r in rows))

    def test_missing_credentials_fail_closed_without_calling_transport(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport, env={})
            with self.assertRaises(gateway.ProviderError) as ctx:
                gw.complete("triage", "hello")
            self.assertIn("missing credential env var FAKE_A_KEY", str(ctx.exception))
            self.assertEqual(transport.calls, [])
            rows = [json.loads(line) for line in (Path(d) / "calls.jsonl").read_text().splitlines()]
            self.assertTrue(all(r["status"] == "error" for r in rows))
            self.assertIn("FAKE_B_KEY", rows[-1]["error"])

    def test_missing_primary_key_falls_back_to_provider_with_key(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport, env={"FAKE_B_KEY": "b"})
            result = gw.complete("triage", "hello")
            self.assertEqual(result["model"], "cheap-b")
            self.assertEqual(transport.calls[0]["api_key"], "b")

    def test_tier_policy_is_enforced(self):
        with tempfile.TemporaryDirectory() as d:
            gw = self.make(Path(d), FakeTransport())
            with self.assertRaises(gateway.ConfigError):
                gw.complete("triage", "hello", model="frontier-a")
            with self.assertRaises(gateway.ConfigError):
                gw.complete("nobody", "hello")

    def test_ledger_report_ingests_into_duckdb(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            transport = FakeTransport(fail_models={"m-cheap-a"}, usage={"input_tokens": 100, "output_tokens": 50})
            gw = self.make(d, transport, env={"FAKE_A_KEY": "a", "FAKE_B_KEY": "b"})
            gw.complete("triage", "hello")
            count = model_ledger.ingest(d / "calls.jsonl", d / "ledger.duckdb")
            self.assertEqual(count, 3)
            rep = model_ledger.report(d / "ledger.duckdb")
            self.assertEqual(rep["totals"]["calls"], 3)
            self.assertEqual(rep["totals"]["ok_calls"], 1)
            self.assertEqual(rep["totals"]["errors"], 2)
            ok_cost = round(100 / 1e6 * 0.40 + 50 / 1e6 * 1.60, 8)
            err_est = gateway.compute_cost({"input_tokens": gateway.token_estimate("hello"), "output_tokens": 100},
                                           {"price_per_mtok_in": 0.20, "price_per_mtok_out": 0.80})
            self.assertAlmostEqual(rep["totals"]["spend_usd"], round(ok_cost + 2 * err_est, 8))
            self.assertEqual(rep["by_day_role"][0]["day"], "2026-12-25")

    def test_run_budget_override_cannot_raise_the_role_cap(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport, role_budget=10.0, run_budget=0.001)
            with self.assertRaises(gateway.ConfigError) as ctx:
                gw.complete("triage", "hello", run_id="run-cap", run_budget_usd=5.0)
            self.assertIn("exceeds", str(ctx.exception))
            self.assertEqual(transport.calls, [])
            with self.assertRaises(gateway.ConfigError):
                gw.complete("triage", "hello", run_budget_usd=0.0)

    def test_failed_calls_count_their_estimate_against_budget(self):
        with tempfile.TemporaryDirectory() as d:
            transport = FakeTransport()
            gw = self.make(Path(d), transport, env={}, role_budget=0.00030, run_budget=1.0)
            with self.assertRaises(gateway.ProviderError):
                gw.complete("triage", "hello", run_id="run-err")
            day = NOW.date().isoformat()
            spent = gw.ledger.spend(day=day, role="triage")
            self.assertGreater(spent, 0.0)
            rows = gw.ledger.records()
            self.assertTrue(all(r["status"] == "error" and r["cost_usd"] > 0 for r in rows))
            # Repeated failures cannot run the budget forever: once the estimates add up, calls stop.
            with self.assertRaises(gateway.BudgetExceeded):
                for _ in range(20):
                    gw.complete("triage", "hello", run_id="run-loop")
            self.assertEqual(transport.calls, [])

    def test_concurrent_calls_are_serialized_by_the_ledger_lock(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            transport = FakeTransport()
            gw = self.make(d, transport, role_budget=10.0, run_budget=1.0)
            gw.lock_timeout_seconds = 0.1
            lock_path = d / "calls.jsonl.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(gateway.LockTimeout):
                    gw.complete("triage", "blocked")
                self.assertEqual(transport.calls, [])
            # Releasing the lock lets the next call run and the lock is released afterwards.
            self.assertEqual(gw.complete("triage", "first")["model"], "cheap-a")
            self.assertEqual(gw.complete("triage", "second")["model"], "cheap-a")

    def test_can_write_policy_is_enforced_on_targets_and_complete(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            transport = FakeTransport()
            gw = self.make(d, transport)
            self.assertEqual(gw.authorize_write("builder", "docs/note.md"), "docs")
            self.assertEqual(gw.authorize_write("builder", "ops/tool.py"), "ops")
            for role, target in [
                ("builder", "freeze/g.json"),
                ("builder", "scores/results.csv"),
                ("builder", "skills/canonical/SKILL.md"),
                ("builder", "site/data/dashboard.json"),
                ("builder", "unknown/dir/file.txt"),
                ("triage", "tools/gateway.py"),
                ("triage", "incoming/proposal/SKILL.md"),
                ("reviewer", "tools/gateway.py"),
                ("reviewer", "main"),
                ("builder", "merge_main"),
            ]:
                with self.assertRaises(gateway.WriteDenied, msg=f"{role} -> {target}"):
                    gw.authorize_write(role, target)
            self.assertEqual(gw.authorize_write("triage", "vault_inbox/note.md"), "vault_inbox")
            self.assertEqual(gw.authorize_write("reviewer", "issues"), "issues")
            with self.assertRaises(gateway.WriteDenied):
                gw.complete("builder", "draft", write_targets=["docs/ok.md", "freeze/bad.json"])
            self.assertEqual(transport.calls, [], "denied write scope must fail before any provider call")
            gw.complete("builder", "draft", write_targets=["docs/ok.md"])
            self.assertEqual(len(transport.calls), 1)

    def test_cli_validate_and_missing_key_exit_codes(self):
        validate = subprocess.run([sys.executable, str(REPO / "tools" / "gateway.py"), "validate"],
                                  capture_output=True, text=True)
        self.assertEqual(validate.returncode, 0, validate.stderr)
        self.assertIn('"ok": true', validate.stdout)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            mp, pp = write_configs(d)
            models = yaml.safe_load(mp.read_text(encoding="utf-8"))
            models["defaults"]["ledger"] = str(d / "calls.jsonl")
            models["defaults"]["cache_dir"] = str(d / "cache")
            mp.write_text(yaml.safe_dump(models), encoding="utf-8")
            env = {k: v for k, v in os.environ.items()
                   if k not in ("FIREWORKS_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY")}
            call = subprocess.run([sys.executable, str(REPO / "tools" / "gateway.py"),
                                   "--models", str(mp), "--policy", str(pp),
                                   "call", "--role", "triage", "--prompt", "hi"],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(call.returncode, 1)
            self.assertIn("missing credential env var", call.stderr)
            rows = [json.loads(line) for line in (d / "calls.jsonl").read_text().splitlines()]
            self.assertTrue(rows and all(r["status"] == "error" for r in rows))
            # The CLI refuses a ledger path override (it could point at an empty ledger).
            override = subprocess.run([sys.executable, str(REPO / "tools" / "gateway.py"), "call", "--role",
                                       "triage", "--prompt", "hi", "--ledger", str(d / "fresh.jsonl")],
                                      capture_output=True, text=True, env=env)
            self.assertNotEqual(override.returncode, 0)
            self.assertNotIn("fresh", override.stdout)
            self.assertFalse((d / "fresh.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
