"""
Strict Schema-Validated Tool Registry with Agent-Specific RBAC Permissions & Audit Logging.
Guarantees:
- Rejects unknown arguments (`additionalProperties=False`), wrong types, out-of-range numbers, invalid enums.
- Blocks unauthorized agents from calling privileged tools (`PERMISSION_DENIED`).
- Enforces sandbox-only file writes strictly inside `ai_lab/sandbox_patches/` (rejects path traversal or gold-fix/ writes).
- Records every single call to SQLite `tool_executions` AND appends JSONL to `ai_lab/logs/ai_tool_execution_logs.jsonl`.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from paths import (
    AI_LAB_DIR,
    FORWARD_TEST_STATE_JSON,
    GOLD_DESK_DB,
    GOLD_FIX_DIR,
    LOGS_DIR,
    SANDBOX_PATCHES_DIR,
    TOOL_EXEC_LOG_JSONL,
    ensure_ai_lab_dirs,
    is_within_sandbox_patches,
)
from memory_store import MemoryStore


AGENT_PERMISSIONS: dict[str, set[str]] = {
    "supervisor": {
        "get_live_market_snapshot",
        "get_forward_test_progress",
        "query_memory_stats",
        "query_past_incidents",
        "get_dataset_inventory",
        "calc_position_risk_and_rr",
        "calc_equity_and_drawdown",
        "calc_profit_factor_and_expectancy",
        "verify_sl_tp_geometry",
        "check_evidence_sufficiency",
    },
    "incident_investigator": {
        "get_live_market_snapshot",
        "get_forward_test_progress",
        "query_past_incidents",
        "inspect_source_excerpt",
        "get_dataset_inventory",
        "check_evidence_sufficiency",
    },
    "quant_researcher": {
        "get_dataset_inventory",
        "read_research_report_summary",
        "query_memory_stats",
        "get_live_market_snapshot",
        "inspect_trade_telemetry",
        "calc_position_risk_and_rr",
        "calc_equity_and_drawdown",
        "calc_profit_factor_and_expectancy",
        "verify_sl_tp_geometry",
        "check_evidence_sufficiency",
    },
    "sl_investigator": {
        "inspect_trade_telemetry",
        "query_past_incidents",
        "get_live_market_snapshot",
        "query_memory_stats",
        "verify_sl_tp_geometry",
        "calc_position_risk_and_rr",
        "check_evidence_sufficiency",
    },
    "sandbox_patcher": {
        "inspect_sandbox_file",
        "write_sandbox_patch",
        "run_sandbox_pytest",
        "query_past_incidents",
    },
    "qa_gatekeeper": {
        "inspect_sandbox_file",
        "run_sandbox_pytest",
        "verify_production_invariants",
        "query_memory_stats",
        "check_evidence_sufficiency",
        "calc_profit_factor_and_expectancy",
    },
}


def validate_tool_args(schema: dict, args: Any) -> tuple[bool, str | None, dict]:
    """Strict validator supporting type, required, enum, minimum/maximum, minLength/maxLength, additionalProperties=False."""
    if args is None:
        args = {}
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except Exception as exc:
            return False, f"Invalid JSON argument string: {exc}", {}
    if not isinstance(args, dict):
        return False, f"Arguments must be object/dict, got {type(args).__name__}", {}

    props = schema.get("properties") or {}
    required = schema.get("required") or []

    for req_k in required:
        if req_k not in args:
            return False, f"Missing required argument: {req_k}", {}

    for k in args:
        if k not in props:
            return False, f"Unexpected argument '{k}' (additionalProperties disallowed)", {}

    clean: dict[str, Any] = {}
    for k, val in args.items():
        spec = props[k]
        expected_type = spec.get("type")
        if expected_type == "string":
            if not isinstance(val, str):
                return False, f"Argument '{k}' must be string", {}
            if "minLength" in spec and len(val) < int(spec["minLength"]):
                return False, f"Argument '{k}' shorter than minLength {spec['minLength']}", {}
            if "maxLength" in spec and len(val) > int(spec["maxLength"]):
                return False, f"Argument '{k}' exceeds maxLength {spec['maxLength']}", {}
        elif expected_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                return False, f"Argument '{k}' must be integer", {}
            if "minimum" in spec and val < int(spec["minimum"]):
                return False, f"Argument '{k}' below minimum {spec['minimum']}", {}
            if "maximum" in spec and val > int(spec["maximum"]):
                return False, f"Argument '{k}' exceeds maximum {spec['maximum']}", {}
        elif expected_type == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return False, f"Argument '{k}' must be number", {}
            val = float(val)
            if "minimum" in spec and val < float(spec["minimum"]):
                return False, f"Argument '{k}' below minimum {spec['minimum']}", {}
            if "maximum" in spec and val > float(spec["maximum"]):
                return False, f"Argument '{k}' exceeds maximum {spec['maximum']}", {}
        elif expected_type == "boolean":
            if not isinstance(val, bool):
                return False, f"Argument '{k}' must be boolean", {}
        elif expected_type == "array":
            if not isinstance(val, list):
                return False, f"Argument '{k}' must be array", {}
            max_items = int(spec.get("maxItems") or 2000)
            if len(val) > max_items:
                return False, f"Argument '{k}' exceeds maxItems {max_items}", {}
            item_t = (spec.get("items") or {}).get("type")
            if item_t == "number":
                norm = []
                for elem in val:
                    if isinstance(elem, bool) or not isinstance(elem, (int, float)):
                        return False, f"Array '{k}' elements must be numbers", {}
                    norm.append(float(elem))
                val = norm
        if "enum" in spec and val not in spec["enum"]:
            return False, f"Argument '{k}' value {val!r} not in allowed enum {spec['enum']}", {}
        clean[k] = val

    return True, None, clean


class ToolRegistry:
    def __init__(self, memory_store: MemoryStore | None = None):
        ensure_ai_lab_dirs()
        self.memory_store = memory_store
        self._tools: dict[str, dict[str, Any]] = {}
        self._register_builtin_tools()

    def register(self, name: str, description: str, schema: dict, fn: Callable[..., Any]) -> None:
        self._tools[name] = {
            "schema": {
                "type": "function",
                "function": {"name": name, "description": description, "parameters": schema},
            },
            "raw_schema": schema,
            "fn": fn,
        }

    def schemas_for_agent(self, agent_name: str) -> list[dict]:
        allowed = AGENT_PERMISSIONS.get(agent_name, set())
        return [self._tools[t]["schema"] for t in sorted(allowed) if t in self._tools]

    def execute(self, *, agent_name: str, tool_name: str, raw_args: Any, task_id: int | None = None) -> dict:
        t0 = time.perf_counter()
        allowed_set = AGENT_PERMISSIONS.get(agent_name, set())
        parsed_dict = raw_args if isinstance(raw_args, dict) else {"raw": str(raw_args)}

        if tool_name not in self._tools:
            err = f"Unknown tool '{tool_name}'"
            res = {"ok": False, "error": err}
            self._audit_log(task_id, agent_name, tool_name, parsed_dict, False, err, res, t0)
            return res

        if tool_name not in allowed_set:
            err = f"PERMISSION_DENIED: agent '{agent_name}' cannot execute tool '{tool_name}'"
            res = {"ok": False, "error": err}
            self._audit_log(task_id, agent_name, tool_name, parsed_dict, False, err, res, t0)
            return res

        ok, val_err, clean_args = validate_tool_args(self._tools[tool_name]["raw_schema"], raw_args)
        if not ok:
            res = {"ok": False, "error": f"ARG_VALIDATION_FAILED: {val_err}"}
            self._audit_log(task_id, agent_name, tool_name, parsed_dict, False, res["error"], res, t0)
            return res

        try:
            output = self._tools[tool_name]["fn"](**clean_args)
            res = {"ok": True, "result": output}
            self._audit_log(task_id, agent_name, tool_name, clean_args, True, None, res, t0)
            return res
        except Exception as exc:
            err = f"TOOL_RUNTIME_ERROR: {type(exc).__name__}: {exc}"
            res = {"ok": False, "error": err}
            self._audit_log(task_id, agent_name, tool_name, clean_args, True, err, res, t0)
            return res

    def _audit_log(self, task_id, agent_name, tool_name, args, allowed, val_err, output, t0) -> None:
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if self.memory_store is not None:
            self.memory_store.record_tool_execution(
                task_id=task_id,
                agent_name=agent_name,
                tool_name=tool_name,
                args=args,
                allowed=allowed,
                validation_error=val_err,
                output=output,
                latency_ms=lat_ms,
            )
        entry = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "task_id": task_id,
            "agent_name": agent_name,
            "tool_name": tool_name,
            "args": args,
            "allowed": allowed,
            "validation_error": val_err,
            "latency_ms": lat_ms,
            "output_ok": bool(output.get("ok")) if isinstance(output, dict) else None,
        }
        with open(TOOL_EXEC_LOG_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    def _register_builtin_tools(self) -> None:
        from runtime_context import build_verified_runtime_context

        self.register(
            "get_live_market_snapshot",
            "Read verified live Biquote quote, spread, session, calendar, emergency stop, H1/H4 trend, and ATR/ADX/RVOL context.",
            {"type": "object", "properties": {}, "required": []},
            lambda: {
                k: v
                for k, v in build_verified_runtime_context().items()
                if k not in ("m5", "m15", "h1", "h4", "source")
            },
        )

        self.register(
            "get_forward_test_progress",
            "Inspect the currently running Biquote 4h baseline forward_test_state.json telemetry.",
            {"type": "object", "properties": {}, "required": []},
            self._tool_forward_progress,
        )

        self.register(
            "query_memory_stats",
            "Read SQLite memory counters across validations, incidents, tasks, SL investigations, and QA verdicts.",
            {"type": "object", "properties": {}, "required": []},
            lambda: self.memory_store.get_stats() if self.memory_store else {"error": "No memory store attached"},
        )

        self.register(
            "query_past_incidents",
            "Retrieve recent operational incident records from durable SQLite memory.",
            {
                "type": "object",
                "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 25}},
                "required": [],
            },
            lambda limit=10: self.memory_store.get_recent_incidents(limit=limit) if self.memory_store else [],
        )

        self.register(
            "get_dataset_inventory",
            "Inspect genuine historical CSV and Biquote archive candle counts safely.",
            {"type": "object", "properties": {}, "required": []},
            self._tool_dataset_inventory,
        )

        self.register(
            "read_research_report_summary",
            "Read top-level metrics from an existing ai_lab/logs/*.json report.",
            {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string",
                        "enum": [
                            "h4_warmup_audit.json",
                            "daily_10_signal_feasibility.json",
                            "ablation_study.json",
                            "daily_10_signal_v2.json",
                            "shadow_comparison.json",
                        ],
                    }
                },
                "required": ["filename"],
            },
            self._tool_read_report,
        )

        self.register(
            "inspect_source_excerpt",
            "Read a small line slice from a read-only gold-fix/ or ai_lab/ Python file for diagnostics.",
            {
                "type": "object",
                "properties": {
                    "area": {"type": "string", "enum": ["gold-fix", "ai_lab"]},
                    "filename": {"type": "string", "minLength": 3, "maxLength": 80},
                    "start_line": {"type": "integer", "minimum": 1, "maximum": 3000},
                    "end_line": {"type": "integer", "minimum": 1, "maximum": 3100},
                },
                "required": ["area", "filename", "start_line", "end_line"],
            },
            self._tool_inspect_source,
        )

        self.register(
            "inspect_sandbox_file",
            "Read a file strictly inside ai_lab/sandbox_patches/.",
            {
                "type": "object",
                "properties": {"filename": {"type": "string", "minLength": 1, "maxLength": 100}},
                "required": ["filename"],
            },
            self._tool_inspect_sandbox,
        )

        self.register(
            "write_sandbox_patch",
            "Write a candidate fix file strictly inside ai_lab/sandbox_patches/ (production gold-fix/ writes are strictly blocked).",
            {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "minLength": 3, "maxLength": 100},
                    "content": {"type": "string", "minLength": 10, "maxLength": 30000},
                },
                "required": ["filename", "content"],
            },
            self._tool_write_sandbox_patch,
        )

        self.register(
            "run_sandbox_pytest",
            "Run pytest strictly inside ai_lab/sandbox_patches/ and return pass/fail output.",
            {"type": "object", "properties": {}, "required": []},
            self._tool_run_sandbox_pytest,
        )

        self.register(
            "verify_production_invariants",
            "Verify frozen v4.1, SCALPER_ONLY, AUTO_EXEC_ALLOW_REAL_ACCOUNT=False, and replay_cache_guard.",
            {"type": "object", "properties": {}, "required": []},
            self._tool_verify_invariants,
        )

        self.register(
            "inspect_trade_telemetry",
            "Inspect SL or rejected trade telemetry records passed into ai_lab/logs/sl_candidates_cache.json.",
            {
                "type": "object",
                "properties": {"trade_ref": {"type": "string", "minLength": 1, "maxLength": 64}},
                "required": ["trade_ref"],
            },
            self._tool_inspect_trade_telemetry,
        )

        from deterministic_math_tools import (
            calc_equity_and_drawdown,
            calc_position_risk_and_rr,
            calc_profit_factor_and_expectancy,
            check_evidence_sufficiency,
            verify_sl_tp_geometry,
        )

        self.register(
            "calc_position_risk_and_rr",
            "Deterministically compute USD risk, gross R:R, friction R cost, and net win/loss R.",
            {
                "type": "object",
                "properties": {
                    "side": {"type": "string", "enum": ["BUY", "SELL"]},
                    "entry": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                    "sl": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                    "tp": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                    "extra_friction_usd": {"type": "number", "minimum": 0.0, "maximum": 20.0},
                },
                "required": ["side", "entry", "sl", "tp"],
            },
            calc_position_risk_and_rr,
        )
        self.register(
            "calc_equity_and_drawdown",
            "Deterministically compute chronological equity curve, peak, MaxDD R, and max loss streak.",
            {
                "type": "object",
                "properties": {"r_sequence": {"type": "array", "items": {"type": "number"}, "maxItems": 2000}},
                "required": ["r_sequence"],
            },
            calc_equity_and_drawdown,
        )
        self.register(
            "calc_profit_factor_and_expectancy",
            "Deterministically compute PF with explicit edge labels, expectancy R, and 95% Wilson CI.",
            {
                "type": "object",
                "properties": {"r_sequence": {"type": "array", "items": {"type": "number"}, "maxItems": 2000}},
                "required": ["r_sequence"],
            },
            calc_profit_factor_and_expectancy,
        )
        self.register(
            "verify_sl_tp_geometry",
            "Verify BUY (SL < Entry < TP) or SELL (TP < Entry < SL) geometry deterministically.",
            {
                "type": "object",
                "properties": {
                    "side": {"type": "string", "enum": ["BUY", "SELL"]},
                    "entry": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                    "sl": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                    "tp": {"type": "number", "minimum": 100.0, "maximum": 20000.0},
                },
                "required": ["side", "entry", "sl", "tp"],
            },
            verify_sl_tp_geometry,
        )
        self.register(
            "check_evidence_sufficiency",
            "Check sample size, freshness, and active-market duration; return ABSTAIN_INSUFFICIENT_EVIDENCE when insufficient.",
            {
                "type": "object",
                "properties": {
                    "sample_size": {"type": "integer", "minimum": 0, "maximum": 1000000},
                    "min_required": {"type": "integer", "minimum": 1, "maximum": 10000},
                    "data_fresh": {"type": "boolean"},
                    "verified_active_minutes": {"type": "number", "minimum": 0.0, "maximum": 1000000.0},
                    "target_active_minutes": {"type": "number", "minimum": 0.0, "maximum": 1000000.0},
                },
                "required": ["sample_size"],
            },
            check_evidence_sufficiency,
        )

    def _tool_forward_progress(self) -> dict:
        if not FORWARD_TEST_STATE_JSON.exists():
            return {"exists": False}
        data = json.loads(FORWARD_TEST_STATE_JSON.read_text(encoding="utf-8"))
        return {
            "run_id": data.get("run_id"),
            "status": data.get("status"),
            "total_scans": data.get("total_scans"),
            "buy_signals": data.get("buy_signals"),
            "sell_signals": data.get("sell_signals"),
            "wait_decisions": data.get("wait_decisions"),
            "connection_gaps": data.get("connection_gaps"),
            "candle_archive": data.get("candle_archive"),
            "latest_scan": (data.get("scan_records") or [{}])[-1],
        }

    def _tool_dataset_inventory(self) -> dict:
        out = {}
        data_dir = GOLD_FIX_DIR / "data"
        for p in sorted(data_dir.rglob("*.csv")):
            rel = str(p.relative_to(data_dir)).replace("\\", "/")
            with p.open("r", encoding="utf-8", errors="replace") as f:
                lines = sum(1 for _ in f)
            out[rel] = {"rows": max(0, lines - 1), "size_bytes": p.stat().st_size}
        return out

    def _tool_read_report(self, filename: str) -> dict:
        p = LOGS_DIR / filename
        if not p.exists():
            return {"exists": False, "filename": filename}
        data = json.loads(p.read_text(encoding="utf-8"))
        # Return concise top-level summary so local 1.5B context window never overflows
        compact = {k: v for k, v in data.items() if k in ("audit_utc", "generated_utc", "feasibility_verdict", "v2_verdict", "memory_db_stats", "verdict", "summary", "protocol")}
        return compact or {"keys": list(data.keys())[:15]}

    def _tool_inspect_source(self, area: str, filename: str, start_line: int, end_line: int) -> dict:
        base = (GOLD_FIX_DIR if area == "gold-fix" else AI_LAB_DIR).resolve()
        target = (base / filename).resolve()
        try:
            target.relative_to(base)
        except Exception:
            raise ValueError("Path traversal blocked")
        if not target.exists():
            return {"exists": False}
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start_line)
        e = min(len(lines), end_line)
        return {"file": filename, "lines": [f"{idx}: {lines[idx - 1]}" for idx in range(s, e + 1)]}

    def _tool_inspect_sandbox(self, filename: str) -> dict:
        target = (SANDBOX_PATCHES_DIR / filename).resolve()
        if not is_within_sandbox_patches(target):
            raise ValueError("SANDBOX_BOUNDARY_VIOLATION: path outside ai_lab/sandbox_patches/")
        if not target.exists():
            return {"exists": False}
        return {"filename": filename, "content": target.read_text(encoding="utf-8")}

    def _tool_write_sandbox_patch(self, filename: str, content: str) -> dict:
        target = (SANDBOX_PATCHES_DIR / filename).resolve()
        if not is_within_sandbox_patches(target):
            raise ValueError("SANDBOX_BOUNDARY_VIOLATION: writes outside ai_lab/sandbox_patches/ blocked")
        target.write_text(content, encoding="utf-8")
        return {"written": target.name, "bytes": len(content.encode("utf-8"))}

    def _tool_run_sandbox_pytest(self) -> dict:
        import subprocess
        import sys

        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(SANDBOX_PATCHES_DIR), "-v"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return {
            "returncode": proc.returncode,
            "passed": proc.returncode == 0,
            "output_tail": (proc.stdout + "\n" + proc.stderr)[-1200:],
        }

    def _tool_verify_invariants(self) -> dict:
        import sys

        if str(GOLD_FIX_DIR) not in sys.path:
            sys.path.insert(0, str(GOLD_FIX_DIR))
        import gold_config as cfg
        import production_policy as pp
        from research.replay_cache_guard import validate_replay_cache

        cache_file = GOLD_FIX_DIR / "research" / "track_a_replay_cache.json"
        cache_data = json.loads(cache_file.read_text(encoding="utf-8"))
        rc_res = validate_replay_cache(cache_data)
        return {
            "strategy_version": cfg.STRATEGY_VERSION,
            "strategy_version_frozen": cfg.STRATEGY_VERSION_FROZEN,
            "production_config": pp.get_production_config(None),
            "real_money_disabled": not bool(cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT),
            "replay_cache_valid": bool(rc_res.get("valid", False)),
        }

    def _tool_inspect_trade_telemetry(self, trade_ref: str) -> dict:
        cache_p = LOGS_DIR / "sl_candidates_cache.json"
        if not cache_p.exists():
            return {"found": False}
        items = json.loads(cache_p.read_text(encoding="utf-8"))
        for it in items:
            if str(it.get("trade_ref")) == str(trade_ref):
                return {"found": True, "telemetry": it}
        return {"found": False, "available_refs": [it.get("trade_ref") for it in items[:10]]}
