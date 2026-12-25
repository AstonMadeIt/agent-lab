#!/usr/bin/env python3
"""Local model gateway: one place where agent model calls go through policy, budgets and a ledger.

    python3 tools/gateway.py validate
    python3 tools/gateway.py call --role reviewer --prompt-file draft.md [--run-id R-1]

What it enforces, in code (never in a prompt):
  * the role exists in ops/policy.yaml and may only use models whose tier is allowed for it;
  * providers are OpenAI-compatible endpoints from models.yaml; API keys come from env vars and a
    missing key fails closed with a clear error (never a silent local substitute);
  * daily budgets per role and globally, plus a per-run budget, checked against the append-only
    call ledger (data/agent/model_calls.jsonl by default) BEFORE the call using a conservative
    token estimate, and again after the call with actual usage;
  * exact-result cache for temperature 0 calls (key = hash of model + messages + params);
  * fallback chain from the registry, with retries for transient provider errors;
  * one ledger line per attempt, fsynced and read back, with prompt SHA-256 (never prompt text),
    token usage, computed cost, latency, status and cache flag.

Budget breaches and missing credentials are failures with a ledger record, not quiet skips.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

REPO = Path(__file__).resolve().parent.parent
LEDGER_SCHEMA = "agent-lab/model-call/v1"


class ConfigError(ValueError):
    """Registry or policy is invalid; the gateway refuses to run."""


class ProviderError(RuntimeError):
    """A provider call failed (network, HTTP status, malformed response)."""


class MissingCredential(RuntimeError):
    """The provider's API key env var is absent or empty."""


class BudgetExceeded(RuntimeError):
    """A hard budget stop was hit; no provider call was made for this record."""


class LockTimeout(RuntimeError):
    """Another gateway call held the ledger lock past the timeout (fail closed)."""


class WriteDenied(PermissionError):
    """The role is not allowed to write the requested target (policy can_write/cannot_write)."""


# Policy write tokens grouped by how a write target maps onto them. A role may write a target only
# when the mapped token is in its can_write list and neither it nor a listed blocker is forbidden.
WRITE_TOKEN_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("freeze/", "freeze"),
    ("scores/", "scores"),
    ("gold/", "dashboard_metrics"),
    ("site/data/", "dashboard_metrics"),
    ("skills/", "skills_canonical"),
    ("incoming/", "skills_incoming"),
    ("docs/", "docs"),
    ("tests/", "tests"),
    ("tools/", "tools"),
    ("ops/", "ops"),
    ("prompts/", "prompts"),
    ("vault/inbox", "vault_inbox"),
    ("vault/", "vault_canonical"),
)
ACTION_TOKENS = frozenset({"branch_only", "issues", "pull_request_comments", "publish_drafts", "vault_inbox",
                           "skills_incoming", "merge_main", "publish", "skill_promote", "freeze_tag",
                           "model_change", "gate_threshold"})
CODE_TOKENS = frozenset({"branch_only", "docs", "tests", "tools", "ops", "prompts", "freeze", "scores",
                         "dashboard_metrics", "skills_canonical", "vault_canonical", "any_code"})


def map_write_target(target: str) -> str:
    """Map a repo path or action name to a policy write token. Unknown paths map to 'unclassified'."""
    text = str(target).strip().replace("\\", "/").lstrip("./")
    if text in ACTION_TOKENS:
        return text
    first = text.split("/", 1)[0]
    if first in ACTION_TOKENS:
        return first
    for prefix, token in WRITE_TOKEN_BY_PREFIX:
        if text == prefix.rstrip("/") or text.startswith(prefix):
            return token
    if text in ("main", "refs/heads/main"):
        return "main"
    return "unclassified"


def write_decision(policy: dict[str, Any], role: str, target: str) -> tuple[bool, str, str]:
    """Return (allowed, token, reason). Owner-only targets are never writable by any role."""
    roles = policy.get("roles") or {}
    if role not in roles:
        raise ConfigError(f"unknown role: {role}")
    cfg = roles[role]
    token = map_write_target(target)
    owner_only = set(policy.get("owner_only") or [])
    if token in owner_only:
        return False, token, f"target {target} is owner-only ({token})"
    allowed_tokens = set(cfg.get("can_write") or [])
    denied_tokens = set(cfg.get("cannot_write") or [])
    if token == "main" or "main" in denied_tokens and token in ("branch_only", "main"):
        return False, token, f"role {role} may never write main"
    if "any_code" in denied_tokens and token in CODE_TOKENS:
        return False, token, f"role {role} cannot write code ({token})"
    if token in denied_tokens:
        return False, token, f"role {role} cannot write {token}"
    if token not in allowed_tokens:
        return False, token, f"role {role} has no write scope for {token} ({target})"
    return True, token, "allowed"


def load_models(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "agent-lab/models/v1":
        raise ConfigError(f"{path}: expected schema agent-lab/models/v1")
    return data


def load_policy(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "agent-lab/policy/v1":
        raise ConfigError(f"{path}: expected schema agent-lab/policy/v1")
    return data


def validate_registry(models: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    """Raise ConfigError on any structural problem; return a small summary."""
    problems: list[str] = []
    defaults = models.get("defaults") or {}
    providers = models.get("providers") or {}
    entries = models.get("models") or []
    roles = policy.get("roles") or {}
    if not isinstance(providers, dict) or not providers:
        problems.append("models.yaml: providers must be a non-empty mapping")
    if not isinstance(entries, list) or not entries:
        problems.append("models.yaml: models must be a non-empty list")
    if not isinstance(roles, dict) or not roles:
        problems.append("policy.yaml: roles must be a non-empty mapping")
    if float(defaults.get("daily_budget_usd", 0) or 0) <= 0:
        problems.append("models.yaml: defaults.daily_budget_usd must be > 0")
    for name, cfg in (providers or {}).items():
        if cfg.get("kind") != "openai-compatible":
            problems.append(f"provider {name}: kind must be openai-compatible")
        if not cfg.get("base_url") or not str(cfg.get("base_url")).startswith("https://"):
            problems.append(f"provider {name}: base_url must be https")
        env = cfg.get("api_key_env")
        if not env or not isinstance(env, str):
            problems.append(f"provider {name}: api_key_env is required (a name, never a value)")
        if "api_key" in cfg:
            problems.append(f"provider {name}: put the key in an env var, never in models.yaml")
    seen: set[str] = set()
    for entry in entries or []:
        mid = entry.get("id")
        if not mid:
            problems.append("model entry missing id")
            continue
        if mid in seen:
            problems.append(f"duplicate model id {mid}")
        seen.add(mid)
        if entry.get("provider") not in (providers or {}):
            problems.append(f"model {mid}: unknown provider {entry.get('provider')}")
        if not entry.get("model_id"):
            problems.append(f"model {mid}: model_id is required")
        if entry.get("tier") not in ("cheap", "frontier"):
            problems.append(f"model {mid}: tier must be cheap or frontier")
        for price_key in ("price_per_mtok_in", "price_per_mtok_out"):
            price = entry.get(price_key)
            if not isinstance(price, (int, float)) or price < 0:
                problems.append(f"model {mid}: {price_key} must be a non-negative number")
        for role in entry.get("roles") or []:
            if role not in roles:
                problems.append(f"model {mid}: role {role} is not in policy.yaml")
        for fallback in entry.get("fallbacks") or []:
            if fallback not in seen and fallback not in {e.get("id") for e in entries or []}:
                problems.append(f"model {mid}: fallback {fallback} is not a registered model")
    for name, cfg in (roles or {}).items():
        if float(cfg.get("daily_budget_usd", 0) or 0) <= 0:
            problems.append(f"role {name}: daily_budget_usd must be > 0")
        if float(cfg.get("run_budget_usd", 0) or 0) <= 0:
            problems.append(f"role {name}: run_budget_usd must be > 0")
        if not cfg.get("tiers"):
            problems.append(f"role {name}: tiers must be a non-empty list")
        if not cfg.get("can_write"):
            problems.append(f"role {name}: can_write must be a non-empty list")
    if problems:
        raise ConfigError("; ".join(problems))
    return {"models": len(entries), "providers": len(providers), "roles": len(roles)}


def token_estimate(text: str) -> int:
    return max(1, math.ceil(len(text or "") / 4))


def seclamp(seconds: float) -> float:
    return max(0.0, seconds)


def compute_cost(usage: dict[str, int], model_cfg: dict[str, Any]) -> float:
    return round(
        usage.get("input_tokens", 0) / 1_000_000 * float(model_cfg.get("price_per_mtok_in", 0))
        + usage.get("output_tokens", 0) / 1_000_000 * float(model_cfg.get("price_per_mtok_out", 0)),
        8,
    )


def iso_now(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z")


def openai_compatible_transport(provider_cfg: dict[str, Any], api_key: str, request: dict[str, Any]) -> dict[str, Any]:
    url = provider_cfg["base_url"].rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": request["model_id"],
        "messages": request["messages"],
        "max_tokens": request["max_tokens"],
        "temperature": request["temperature"],
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=request["timeout_seconds"]) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", errors="replace") if exc.fp else ""
        raise ProviderError(f"HTTP {exc.code}: {detail}") from None
    except Exception as exc:  # noqa: BLE001 - network errors become provider errors
        raise ProviderError(f"{exc.__class__.__name__}: {exc}") from None
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError(f"malformed provider response: {exc}") from None
    usage = data.get("usage") or {}
    return {
        "content": content if isinstance(content, str) else json.dumps(content),
        "usage": {"input_tokens": int(usage.get("prompt_tokens", 0)),
                  "output_tokens": int(usage.get("completion_tokens", 0))},
    }


class Ledger:
    def __init__(self, path: Path):
        self.path = path

    def records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for lineno, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ConfigError(f"corrupt ledger {self.path}:{lineno}: {exc}") from None
            if row.get("schema") != LEDGER_SCHEMA:
                raise ConfigError(f"unexpected ledger schema at {self.path}:{lineno}")
            out.append(row)
        return out

    def append(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, sort_keys=True) + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        last = self.path.read_text(encoding="utf-8").splitlines()[-1]
        if json.loads(last) != record:
            raise RuntimeError(f"ledger read-back mismatch at {self.path}")

    def spend(self, day: str | None = None, role: str | None = None,
              run_id: str | None = None) -> float:
        total = 0.0
        for row in self.records():
            # Failed attempts that may have been billed (status=error) count the conservative estimate;
            # only budget_exceeded / cached rows are free.
            if row.get("status") not in ("ok", "error"):
                continue
            if day and not str(row.get("created_utc", "")).startswith(day):
                continue
            if role and row.get("role") != role:
                continue
            if run_id and row.get("run_id") != run_id:
                continue
            total += float(row.get("cost_usd", 0.0))
        return round(total, 8)


Transport = Callable[[dict[str, Any], str, dict[str, Any]], dict[str, Any]]


class Gateway:
    def __init__(self, models_path: Path | None = None, policy_path: Path | None = None,
                 transport: Transport | None = None, env: dict[str, str] | None = None,
                 ledger_path: Path | None = None, cache_dir: Path | None = None,
                 sleep_fn: Callable[[float], None] = time.sleep,
                 now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
                 lock_timeout_seconds: float | None = None):
        self.models_path = models_path or REPO / "models.yaml"
        self.policy_path = policy_path or REPO / "ops" / "policy.yaml"
        self.models = load_models(self.models_path)
        self.policy = load_policy(self.policy_path)
        validate_registry(self.models, self.policy)
        self.defaults = self.models.get("defaults") or {}
        self.providers = self.models["providers"]
        self.models_by_id = {m["id"]: m for m in self.models["models"]}
        self.roles = self.policy["roles"]
        self.transport: Transport = transport or openai_compatible_transport
        self.env = os.environ if env is None else env
        self.ledger = Ledger(ledger_path or REPO / str(self.defaults.get("ledger", "data/agent/model_calls.jsonl")))
        self.cache_dir = cache_dir or REPO / str(self.defaults.get("cache_dir", "data/agent/cache"))
        self.sleep = sleep_fn
        self.now_fn = now_fn
        self.lock_timeout_seconds = float(lock_timeout_seconds if lock_timeout_seconds is not None
                                          else self.defaults.get("lock_timeout_seconds", 120))

    @contextlib.contextmanager
    def _ledger_lock(self):
        """Exclusive cross-process lock so concurrent calls cannot both pass the budget check."""
        lock_path = self.ledger.path.with_name(self.ledger.path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = lock_path.open("a+", encoding="utf-8")
        deadline = time.monotonic() + seclamp(self.lock_timeout_seconds)
        try:
            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise LockTimeout(f"ledger lock busy longer than {self.lock_timeout_seconds:.1f}s: {lock_path}") from None
                    time.sleep(0.05)
            yield
        finally:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()

    def authorize_write(self, role: str, target: str) -> str:
        """Raise WriteDenied unless the role's policy allows writing ``target``; return the token."""
        allowed, token, reason = write_decision(self.policy, role, target)
        if not allowed:
            raise WriteDenied(reason)
        return token

    def candidates(self, role: str, model: str | None) -> list[dict[str, Any]]:
        if role not in self.roles:
            raise ConfigError(f"unknown role: {role}")
        allowed = list(self.roles[role].get("tiers", []))
        ordered = []
        if model:
            if model not in self.models_by_id:
                raise ConfigError(f"unknown model: {model}")
            if self.models_by_id[model]["tier"] not in allowed:
                raise ConfigError(f"role {role} may not use tier {self.models_by_id[model]['tier']}")
            ordered.append(self.models_by_id[model])
        else:
            for tier in allowed:
                for entry in self.models["models"]:
                    if entry["tier"] == tier and role in (entry.get("roles") or []):
                        ordered.append(entry)
        seen = {m["id"] for m in ordered}
        index = 0
        while index < len(ordered):
            for fallback in ordered[index].get("fallbacks") or []:
                fb = self.models_by_id[fallback]
                if fb["id"] not in seen and fb["tier"] in allowed:
                    ordered.append(fb)
                    seen.add(fb["id"])
            index += 1
        if not ordered:
            raise ConfigError(f"no registered model allows role {role}")
        return ordered

    def _record(self, **fields: Any) -> dict[str, Any]:
        record = {"schema": LEDGER_SCHEMA, "call_id": str(uuid.uuid4()), "created_utc": iso_now(self.now_fn()), **fields}
        self.ledger.append(record)
        return record

    def _check_budgets(self, role: str, model_cfg: dict[str, Any], estimate_usd: float,
                       run_id: str, run_budget_usd: float | None, day: str) -> None:
        role_budget = float(self.roles[role]["daily_budget_usd"])
        global_budget = float(self.defaults.get("daily_budget_usd", 0))
        configured_run_budget = float(self.roles[role]["run_budget_usd"])
        if run_budget_usd is not None:
            if run_budget_usd <= 0:
                raise ConfigError("run_budget_usd must be > 0")
            if run_budget_usd > configured_run_budget:
                raise ConfigError(
                    f"run_budget_usd {run_budget_usd:.4f} exceeds role {role} configured run_budget_usd "
                    f"{configured_run_budget:.4f}; a caller cannot raise its own cap")
        run_budget = configured_run_budget
        role_spent = self.ledger.spend(day=day, role=role)
        if role_spent + estimate_usd > role_budget:
            raise BudgetExceeded(f"role {role} daily budget {role_budget:.2f} exhausted (spent {role_spent:.4f}, "
                                 f"next call est. {estimate_usd:.4f})")
        global_spent = self.ledger.spend(day=day)
        if global_spent + estimate_usd > global_budget:
            raise BudgetExceeded(f"global daily budget {global_budget:.2f} exhausted (spent {global_spent:.4f}, "
                                 f"next call est. {estimate_usd:.4f})")
        run_spent = self.ledger.spend(run_id=run_id)
        if run_spent + estimate_usd > run_budget:
            raise BudgetExceeded(f"run {run_id} budget {run_budget:.4f} exhausted (spent {run_spent:.4f}, "
                                 f"next call est. {estimate_usd:.4f})")

    def complete(self, role: str, prompt: str, *, model: str | None = None, run_id: str | None = None,
                 run_budget_usd: float | None = None, temperature: float | None = None,
                 max_output_tokens: int | None = None, prompt_version: str | None = None,
                 system: str | None = None, write_targets: list[str] | None = None) -> dict[str, Any]:
        if not prompt or not prompt.strip():
            raise ConfigError("prompt must be non-empty")
        candidates = self.candidates(role, model)
        if run_budget_usd is not None and run_budget_usd > float(self.roles[role]["run_budget_usd"]):
            raise ConfigError("run_budget_usd exceeds the role configured cap")
        for target in write_targets or []:
            self.authorize_write(role, target)
        with self._ledger_lock():
            return self._complete_locked(role, prompt, candidates, model=model, run_id=run_id,
                                         run_budget_usd=run_budget_usd, temperature=temperature,
                                         max_output_tokens=max_output_tokens, prompt_version=prompt_version,
                                         system=system)

    def _complete_locked(self, role: str, prompt: str, candidates: list[dict[str, Any]], *,
                         model: str | None, run_id: str | None, run_budget_usd: float | None,
                         temperature: float | None, max_output_tokens: int | None,
                         prompt_version: str | None, system: str | None) -> dict[str, Any]:
        run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
        temp = float(self.defaults.get("temperature", 0) if temperature is None else temperature)
        prompt_sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        request_id = uuid.uuid4().hex
        day = self.now_fn().astimezone(UTC).date().isoformat()
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        errors: list[str] = []

        for model_cfg in candidates:
            max_out = int(max_output_tokens or model_cfg.get("max_output_tokens")
                          or self.defaults.get("max_output_tokens", 1200))
            estimate = compute_cost({"input_tokens": token_estimate(prompt + (system or "")),
                                     "output_tokens": max_out}, model_cfg)
            cache_key = hashlib.sha256(json.dumps({
                "model": model_cfg["id"], "messages": messages, "temperature": temp, "max_tokens": max_out,
            }, sort_keys=True).encode()).hexdigest()
            cache_path = self.cache_dir / f"{cache_key}.json"
            base = {"request_id": request_id, "run_id": run_id, "role": role, "model": model_cfg["id"],
                    "provider": model_cfg["provider"], "model_id": model_cfg["model_id"],
                    "prompt_sha256": prompt_sha, "prompt_version": prompt_version}

            if temp == 0 and cache_path.exists():
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                self._record(**base, status="ok", usage={"input_tokens": 0, "output_tokens": 0},
                             cost_usd=0.0, cache_hit=True, latency_ms=0.0, error=None)
                return {"content": cached["content"], "model": model_cfg["id"], "usage": cached.get("usage", {}),
                        "cost_usd": 0.0, "cached": True, "run_id": run_id}

            try:
                self._check_budgets(role, model_cfg, estimate, run_id, run_budget_usd, day)
            except BudgetExceeded as exc:
                self._record(**base, status="budget_exceeded", usage={"input_tokens": 0, "output_tokens": 0},
                             cost_usd=0.0, cache_hit=False, latency_ms=0.0, error=str(exc))
                raise

            provider_cfg = self.providers[model_cfg["provider"]]
            api_key = self.env.get(provider_cfg["api_key_env"], "")
            attempt = 0
            max_attempts = 1 + int(self.defaults.get("max_retries", 0))
            while attempt < max_attempts:
                attempt += 1
                started = time.monotonic()
                try:
                    if not api_key:
                        raise MissingCredential(f"missing credential env var {provider_cfg['api_key_env']} "
                                                f"for provider {model_cfg['provider']}")
                    request = {"model_id": model_cfg["model_id"], "messages": messages,
                               "max_tokens": max_out, "temperature": temp,
                               "timeout_seconds": float(self.defaults.get("timeout_seconds", 60))}
                    response = self.transport(provider_cfg, api_key, request)
                    content = response.get("content")
                    usage = response.get("usage") or {}
                    if not isinstance(content, str) or content == "":
                        raise ProviderError("empty content from provider")
                    usage = {"input_tokens": int(usage.get("input_tokens", 0)),
                             "output_tokens": int(usage.get("output_tokens", 0))}
                except (ProviderError, MissingCredential) as exc:
                    latency = round((time.monotonic() - started) * 1000, 1)
                    errors.append(str(exc))
                    # A failed attempt may still be billed; count the conservative pre-call estimate so
                    # error paths cannot be used to spend past the budget.
                    self._record(**base, status="error", usage={"input_tokens": 0, "output_tokens": 0},
                                 cost_usd=estimate, cache_hit=False, latency_ms=latency, error=str(exc))
                    if isinstance(exc, MissingCredential):
                        break
                    if attempt < max_attempts:
                        self.sleep(float(self.defaults.get("retry_backoff_seconds", 0)))
                    continue

                latency = round((time.monotonic() - started) * 1000, 1)
                cost = compute_cost(usage, model_cfg)
                self._record(**base, status="ok", usage=usage, cost_usd=cost, cache_hit=False,
                             latency_ms=latency, error=None)
                if temp == 0:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    tmp = cache_path.with_name(f".{cache_path.name}.{uuid.uuid4().hex}.tmp")
                    tmp.write_text(json.dumps({"content": content, "usage": usage}), encoding="utf-8")
                    os.replace(tmp, cache_path)
                return {"content": content, "model": model_cfg["id"], "usage": usage, "cost_usd": cost,
                        "cached": False, "run_id": run_id}
        detail = "; ".join(dict.fromkeys(errors))
        raise ProviderError(detail or f"all models failed for role {role}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", type=Path, default=None)
    parser.add_argument("--policy", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    call = sub.add_parser("call")
    call.add_argument("--role", required=True)
    group = call.add_mutually_exclusive_group(required=True)
    group.add_argument("--prompt")
    group.add_argument("--prompt-file", type=Path)
    call.add_argument("--model")
    call.add_argument("--run-id")
    call.add_argument("--run-budget-usd", type=float)
    call.add_argument("--temperature", type=float)
    call.add_argument("--max-output-tokens", type=int)
    call.add_argument("--prompt-version")
    call.add_argument("--system")
    call.add_argument("--write-target", action="append", default=[],
                      help="target path/action the output will be written to; checked against policy can_write")
    args = parser.parse_args(argv)
    try:
        # The CLI never accepts a ledger/cache path override: budgets must be checked against the
        # configured ledger (models.yaml defaults.ledger), never a fresh empty one.
        gateway = Gateway(args.models, args.policy)
        if args.cmd == "validate":
            print(json.dumps({"ok": True, **validate_registry(gateway.models, gateway.policy)},
                             indent=2, sort_keys=True))
            return 0
        prompt = args.prompt if args.prompt is not None else args.prompt_file.read_text(encoding="utf-8")
        result = gateway.complete(
            args.role, prompt, model=args.model, run_id=args.run_id, run_budget_usd=args.run_budget_usd,
            temperature=args.temperature, max_output_tokens=args.max_output_tokens,
            prompt_version=args.prompt_version, system=args.system, write_targets=args.write_target)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (ConfigError, BudgetExceeded, ProviderError, LockTimeout, WriteDenied, OSError) as exc:
        print(f"gateway error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
