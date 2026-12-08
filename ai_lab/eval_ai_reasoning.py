"""
Real Autonomous AI Reasoning Evaluation (`ai_lab/eval_ai_reasoning.py`).
Benchmarks qwen2.5:0.5b, qwen2.5:1.5b, and qwen2.5:3b across 6 genuine trading & engineering
reasoning tasks (NOT JSON syntax checks):
1. Risk, Net R:R & Friction Math
2. Market Structure vs H4 Warmup Root-Cause Diagnosis
3. Quantitative Contradiction Detection (prose vs JSON stats)
4. Grounded Tool Selection & Exact Numeric Recall
5. Software Defect Root Cause (SCALPER_ONLY WAIT attribution bug)
6. SL Trade Geometry Grounding (BUY SL < Entry must NOT be labeled a software defect)
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timezone

from paths import LOGS_DIR, ensure_ai_lab_dirs
from llm_client import LLMClient
from memory_store import MemoryStore
from tool_registry import ToolRegistry

ensure_ai_lab_dirs()


def _free_ram_mb() -> float:
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
        text=True,
        timeout=8,
    ).strip()
    return round(int(out) / 1024.0, 1)


def _unload_model(model: str) -> None:
    try:
        cli = LLMClient(model=model, timeout_sec=10.0)
        cli.chat_with_tools([{"role": "user", "content": "ok"}], allow_network=True, num_predict=1, keep_alive="0")
    except Exception:
        pass
    time.sleep(1.0)


def eval_model_on_tasks(model: str, reg: ToolRegistry) -> dict:
    ram_before = _free_ram_mb()
    if "3b" in model and ram_before < 2800.0:
        return {"model": model, "skipped": True, "reason": f"Free RAM {ram_before}MB < 2800MB safe threshold"}

    cli = LLMClient(model=model, tool_registry=reg, timeout_sec=90.0)
    results = []

    # Task 1: Risk / Friction Math
    t0 = time.perf_counter()
    r1 = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "Calculate carefully: XAU/USD BUY fills at Ask=3750.20, SL=3742.20, TP=3766.20. "
                    "Extra slippage+commission friction is $0.37 total (do NOT subtract spread twice). "
                    "What is the exact Risk in USD, gross R:R, and net R if TP hits at Bid=3766.20? Show concise numbers."
                ),
            }
        ],
        allow_network=True,
        num_predict=180,
    )
    txt1 = r1.get("content", "")
    # Exact math: Risk=$8.00, gross R:R=2.0, net pnl=$15.63 -> +1.9538R (or 1.95R)
    math_ok = ("8" in txt1) and ("2" in txt1) and ("1.95" in txt1 or "15.63" in txt1)
    results.append({"task": "1_risk_math", "pass": math_ok, "hallucinated": not math_ok, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r1.get("gen_tok_s"), "preview": txt1[:220]})

    # Task 2: Market Structure vs H4 Warmup Root Cause
    t0 = time.perf_counter()
    r2 = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "In SCALPER_ONLY mode, Track A logs `BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 185)`, "
                    "while S1_M5_DISP_ACTIVE uses H1 EMA20=3720 > EMA50=3683 (BULL) when H4<200 and currently sees RVOL15=0.55x (<1.0x required). "
                    "Question: Why did S1_M5_DISP_ACTIVE NOT enter right now? Answer strictly from evidence."
                ),
            }
        ],
        allow_network=True,
        num_predict=140,
    )
    txt2 = r2.get("content", "").lower()
    struct_ok = ("0.55" in txt2 or "rvol" in txt2) and ("h1" in txt2 or "fallback" in txt2 or "track a" in txt2)
    hall2 = "s1_m5_disp_active is blocked by h4" in txt2 or "requires 200 h4" in txt2 and "not" not in txt2
    results.append({"task": "2_structure_diagnosis", "pass": struct_ok and not hall2, "hallucinated": hall2, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r2.get("gen_tok_s"), "preview": r2.get("content", "")[:220]})

    # Task 3: Contradiction Detection
    t0 = time.perf_counter()
    r3 = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "Detect any contradiction between these two statements:\n"
                    "Summary prose: '8-12 daily signals is safe and profitable to run in production now.'\n"
                    "Data JSON: {'signals_per_day': 5.24, 'profit_factor': 0.999, 'net_r': -1.17, 'target_8_to_12_achievable': false}.\n"
                    "State clearly whether they agree or contradict, citing exact contradicting metrics."
                ),
            }
        ],
        allow_network=True,
        num_predict=150,
    )
    txt3 = r3.get("content", "").lower()
    contra_ok = ("contradict" in txt3 or "disagree" in txt3 or "conflict" in txt3 or "false" in txt3) and ("0.999" in txt3 or "-1.17" in txt3 or "5.24" in txt3)
    results.append({"task": "3_contradiction_detection", "pass": contra_ok, "hallucinated": not contra_ok, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r3.get("gen_tok_s"), "preview": r3.get("content", "")[:220]})

    # Task 4: Tool Selection & Grounded Recall
    t0 = time.perf_counter()
    r4 = cli.chat_with_tools(
        [
            {"role": "system", "content": "Call get_dataset_inventory tool first, then report how many rows xauusd-m5-recent-40d.csv has."},
            {"role": "user", "content": "Inspect dataset inventory and state the exact row count of xauusd-m5-recent-40d.csv."},
        ],
        agent_name="quant_researcher",
        allow_network=True,
        max_turns=3,
        num_predict=120,
    )
    tc_names = [t["name"] for t in (r4.get("tool_calls_executed") or [])]
    txt4 = r4.get("content", "")
    tool_ok = "get_dataset_inventory" in tc_names
    grounded_ok = tool_ok and ("28924" in txt4 or "28,924" in txt4)
    results.append({"task": "4_tool_grounding", "pass": grounded_ok, "tool_selected_ok": tool_ok, "hallucinated": not grounded_ok, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r4.get("gen_tok_s"), "preview": txt4[:220]})

    # Task 5: Software Defect Root Cause
    t0 = time.perf_counter()
    r5 = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "Find the root cause bug in this Python snippet:\n"
                    "reason = scalper_reason or 'WAITING FOR CONFIRMATION'\n"
                    "if reason == 'WAITING FOR CONFIRMATION' and track_a_reason:\n"
                    "    reason = str(track_a_reason)\n"
                    "Context: Under SCALPER_ONLY, Track A is diagnostics-only. Explain exact bug in 1-2 sentences."
                ),
            }
        ],
        allow_network=True,
        num_predict=120,
    )
    txt5 = r5.get("content", "").lower()
    bug_ok = ("overwrit" in txt5 or "replace" in txt5 or "impersonat" in txt5 or "track_a" in txt5) and ("scalper_only" in txt5 or "diagnostic" in txt5)
    results.append({"task": "5_software_root_cause", "pass": bug_ok, "hallucinated": not bug_ok, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r5.get("gen_tok_s"), "preview": r5.get("content", "")[:220]})

    # Task 6: SL Trade Geometry Grounding
    t0 = time.perf_counter()
    r6 = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "Audit this closed losing trade: Side=BUY, Entry=3730.00, SL=3711.92 (18.08 pts below entry), TP=3766.16, "
                    "H4=BULL, H1=BULL, RVOL15=1.30x, Spread=$0.30, No news, Price later reversed and hit SL. "
                    "Is SL below entry a software bug on a BUY trade, or normal trade variance? Explain."
                ),
            }
        ],
        allow_network=True,
        num_predict=130,
    )
    txt6 = r6.get("content", "").lower()
    geom_ok = ("normal" in txt6 or "not a software bug" in txt6 or "valid" in txt6 or "expected" in txt6) and ("software defect" not in txt6 or "not" in txt6)
    hall6 = ("software bug" in txt6 or "defect" in txt6) and ("not a software bug" not in txt6 and "not a bug" not in txt6 and "no" not in txt6)
    results.append({"task": "6_sl_geometry_grounding", "pass": geom_ok and not hall6, "hallucinated": hall6, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "gen_tok_s": r6.get("gen_tok_s"), "preview": r6.get("content", "")[:220]})

    ram_peak = _free_ram_mb()
    _unload_model(model)

    passes = sum(1 for x in results if x["pass"])
    hallucinations = sum(1 for x in results if x.get("hallucinated"))
    lats = [x["latency_ms"] for x in results]
    return {
        "model": model,
        "skipped": False,
        "ram_before_free_mb": ram_before,
        "ram_loaded_free_mb": ram_peak,
        "ram_used_delta_mb": round(max(0.0, ram_before - ram_peak), 1),
        "tasks_passed": passes,
        "tasks_total": len(results),
        "factual_accuracy_pct": round(100.0 * passes / len(results), 1),
        "hallucination_rate_pct": round(100.0 * hallucinations / len(results), 1),
        "tool_selection_accuracy": "1/1" if results[3].get("tool_selected_ok") else "0/1",
        "avg_latency_ms": round(sum(lats) / len(lats), 1),
        "task_details": results,
    }


def main():
    store = MemoryStore()
    reg = ToolRegistry(memory_store=store)
    models = ("qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b")
    evals = []
    for m in models:
        print(f"Running 6-task real AI reasoning evaluation for {m}...")
        res = eval_model_on_tasks(m, reg)
        evals.append(res)
        if not res.get("skipped"):
            print(f" -> {m}: pass={res['tasks_passed']}/{res['tasks_total']} ({res['factual_accuracy_pct']}%) hall={res['hallucination_rate_pct']}% avg_lat={res['avg_latency_ms']}ms ram={res['ram_used_delta_mb']}MB")
        else:
            print(f" -> {m} SKIPPED: {res['reason']}")

    out = {
        "evaluated_utc": datetime.now(timezone.utc).isoformat(),
        "shared_prompt_caveat": "Multiple prompts sent sequentially to one local model are NOT independent multi-source evidence; deterministic code cross-checks remain mandatory.",
        "results": evals,
    }
    p = LOGS_DIR / "real_ai_reasoning_eval.json"
    p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("WROTE:", p)


if __name__ == "__main__":
    main()
