"""
AST-based Capability Audit of Existing 25 Agents, Engines, Risk, Orderflow,
Registry, and Learning Modules in gold-fix/ (strictly read-only).
"""
from __future__ import annotations

import ast
import json
import os
from datetime import datetime, timezone

from paths import GOLD_FIX_DIR as _GF_PATH, LOGS_DIR as _LOGS_PATH

GOLD_FIX_DIR = str(_GF_PATH)
LOGS_DIR = str(_LOGS_PATH)
os.makedirs(LOGS_DIR, exist_ok=True)

TARGET_MODULES = [
    "advanced_desk_engine.py",
    "agent_1_session_news.py",
    "agent_2_usd_gate.py",
    "agent_3_smc_structure.py",
    "agent_4_quant_risk.py",
    "agent_bus.py",
    "agent_correlation.py",
    "agent_flow.py",
    "agent_ict_strategy.py",
    "agent_inspector.py",
    "agent_liquidity.py",
    "agent_scalper.py",
    "agent_scout.py",
    "agent_sniper.py",
    "footprint_engine.py",
    "gold_coordinator.py",
    "heatmap_engine.py",
    "lesson_learning.py",
    "lessons_guard.py",
    "missed_opportunity_tracker.py",
    "orderflow.py",
    "performance_tracker.py",
    "strategy_families.py",
    "strategy_registry.py",
    "test_production_strategy_audit.py",
]

LLM_PATTERNS = ("ollama", "openai", "anthropic", "genai", "gemini", "11434", "chat/completions", "tool_calls")


def audit_module(path: str) -> dict:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    lines = src.splitlines()
    tree = ast.parse(src, filename=path)
    doc = ast.get_docstring(tree) or ""
    funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    imports = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imports.extend(alias.name for alias in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            imports.append(n.module)
    low = src.lower()
    llm_hits = [p for p in LLM_PATTERNS if p in low]
    return {
        "module": os.path.basename(path),
        "lines": len(lines),
        "classes": classes,
        "top_level_functions": funcs,
        "function_count": len(funcs),
        "imports_unique": sorted(set(imports)),
        "docstring_first_line": doc.splitlines()[0].strip() if doc else "",
        "uses_real_llm_or_ai_runtime": bool(llm_hits),
        "llm_keyword_hits": llm_hits,
        "runtime_paradigm": "LLM_HYBRID" if llm_hits else "DETERMINISTIC_RULES_PYTHON",
    }


def main():
    modules_report = []
    missing = []
    for name in TARGET_MODULES:
        p = os.path.join(GOLD_FIX_DIR, name)
        if not os.path.exists(p):
            missing.append(name)
            continue
        modules_report.append(audit_module(p))

    total_lines = sum(m["lines"] for m in modules_report)
    total_funcs = sum(m["function_count"] for m in modules_report)
    llm_modules = [m["module"] for m in modules_report if m["uses_real_llm_or_ai_runtime"]]

    ten_role_mapping = [
        {"role_num": 1, "role": "Market Regime Agent", "existing_coverage": "Partial (agent_3_smc_structure EMA/ADX/7-tier, strategy_families ADX check)", "gap": "No LLM contextual regime thesis or shadow regime shift journaling"},
        {"role_num": 2, "role": "SMC & Multi-Timeframe Structure Agent", "existing_coverage": "Strong deterministic (agent_3_smc_structure 1955L, agent_ict_strategy 165L, strategy_families 555L)", "gap": "Blocked on Track A when H4<200; no shadow early-entry confluence grading"},
        {"role_num": 3, "role": "Liquidity & Orderflow Agent", "existing_coverage": "Partial (agent_liquidity 186L, orderflow 179L, footprint_engine 122L, heatmap_engine 1041L)", "gap": "Biquote supplies tickVolume=1/tick (not COMEX futures depth/delta); needs explicit tick-vol proxy discipline"},
        {"role_num": 4, "role": "Session & Macro/News Agent", "existing_coverage": "Deterministic calendar + session gate (agent_1_session_news 278L, agent_2_usd_gate 223L, agent_correlation 74L)", "gap": "Needs dynamic JSON calendar staleness healing & structured risk annotation"},
        {"role_num": 5, "role": "Early Entry Intelligence Agent", "existing_coverage": "Partial (agent_scalper 328L, agent_sniper 63L, agent_scout 138L)", "gap": "No shadow 1m/5m confirmation latency scoring vs late chase detection"},
        {"role_num": 6, "role": "Execution Feasibility & Spread/Slippage Agent", "existing_coverage": "Deterministic (advanced_desk_engine 1022L, biquote_client quote age/spread)", "gap": "No persistent provider degradation root-cause classification"},
        {"role_num": 7, "role": "Risk & Position Sizing Agent", "existing_coverage": "Strong deterministic (agent_4_quant_risk 296L, advanced_desk_engine)", "gap": "Needs immutable pre-trade shadow invariant check + veto audit trail"},
        {"role_num": 8, "role": "Lesson-Memory & Mistake-Prevention Agent", "existing_coverage": "File/JSON rules (lesson_learning 161L, lessons_guard 74L, performance_tracker 421L)", "gap": "No queryable SQLite episodic/semantic memory DB linking errors -> code/market state -> QA verdicts"},
        {"role_num": 9, "role": "Pre-Signal Devil's Advocate / Contrarian Agent", "existing_coverage": "Missing", "gap": "Zero dedicated adversarial bear/bull invalidation challenge agent before emission"},
        {"role_num": 10, "role": "Independent Supervisor & QA Gatekeeper Agent", "existing_coverage": "Minimal (agent_inspector 171L health checks)", "gap": "No independent pre/post-signal QA gate, incident self-healing proposal engine, or shadow A/B ledger"},
    ]

    summary = {
        "audit_utc": datetime.now(timezone.utc).isoformat(),
        "modules_audited": len(modules_report),
        "missing_modules": missing,
        "total_lines": total_lines,
        "total_top_level_functions": total_funcs,
        "real_llm_modules_count": len(llm_modules),
        "real_llm_modules": llm_modules,
        "modules": modules_report,
        "ten_role_gap_matrix": ten_role_mapping,
    }

    out_json = os.path.join(LOGS_DIR, "existing_agents_audit.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("AUDITED:", len(modules_report), "MISSING:", missing)
    print("TOTAL_LINES:", total_lines, "TOTAL_FUNCTIONS:", total_funcs, "LLM_MODULES:", len(llm_modules))


if __name__ == "__main__":
    main()
