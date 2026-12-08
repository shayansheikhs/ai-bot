"""
Phase 4 100-Task AI Reasoning, Tool Grounding & Abstention Benchmark (`ai_lab/advanced_ai_benchmark_100.py`).

10 domains x 10 independently, deterministically scored tasks. Each task carries structured `facts` and a
ground-truth answer computed by code (never by an LLM).

Evaluated systems:
  1. RAW local models (qwen2.5:1.5b, gemma2:2b on all 100; qwen2.5:3b on a stratified 20-task subset).
  2. HYBRID agent = qwen2.5:1.5b + deterministic tools/resolvers + deterministic verifier + abstention gate.

Honest scoring rules (no hidden passes):
  - Every task outcome is exactly one of CORRECT / WRONG / ABSTAINED.
  - WRONG == an unsupported/incorrect claim was emitted (counted as hallucination).
  - ABSTAINED is never counted as correct (except tasks whose ground truth IS abstention).
  - Every hybrid outcome records `resolved_by` in {DETERMINISTIC_TOOL, LLM, LLM_OVERRIDDEN_BY_VERIFIER, VERIFIER_ABSTAIN}
    so accuracy attributable to deterministic code is never credited to the LLM.
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timezone

from adversarial_analyzer import verify_ai_claim_against_facts
from deterministic_math_tools import calc_position_risk_and_rr, calc_profit_factor_and_expectancy
from llm_client import LLMClient
from memory_store import MemoryStore
from paths import LOGS_DIR, ensure_ai_lab_dirs
from tool_registry import ToolRegistry

ensure_ai_lab_dirs()

TOOL_CHOICES = [
    "calc_position_risk_and_rr", "calc_equity_and_drawdown", "calc_profit_factor_and_expectancy",
    "verify_sl_tp_geometry", "check_evidence_sufficiency", "get_dataset_inventory",
    "verify_production_invariants", "query_past_incidents", "get_live_market_snapshot",
]
BUG_CODES = [
    "WALL_CLOCK_COUNTS_SUSPEND", "WINDOWS_LOCK_NO_RETRY", "HARDCODED_ZERO_DRAWDOWN", "FAKE_99_PROFIT_FACTOR",
    "SPREAD_DOUBLE_COUNTED", "BLOCKING_LLM_DELAYS_ENTRY", "WRONG_STRATEGY_ATTRIBUTION",
    "STALE_CACHE_NOT_INVALIDATED", "DESTRUCTIVE_MEMORY_WIPED", "DUPLICATE_GUARD_NON_PERSISTENT",
]


def _free_ram_mb() -> float:
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
            text=True, timeout=8,
        ).strip()
        return round(int(out) / 1024.0, 1)
    except Exception:
        return -1.0


def _unload_model(model: str) -> None:
    try:
        LLMClient(model=model, timeout_sec=10.0).chat_with_tools(
            [{"role": "user", "content": "ok"}], allow_network=True, num_predict=1, keep_alive="0")
    except Exception:
        pass
    time.sleep(1.0)


def _pct(vals: list[float], p: float):
    if not vals:
        return None
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))], 1)


# ---------------------------------------------------------------- task construction
def build_100_tasks() -> list[dict]:
    t: list[dict] = []

    for i in range(10):  # 1. market structure
        rvol = round(0.45 + 0.12 * i, 2)            # crosses 1.0 at i>=5
        h1_bull = (i % 3 != 2)
        if not h1_bull:
            exp = "H1_NOT_ALIGNED"
        elif rvol < 1.0:
            exp = "RVOL_TOO_LOW"
        else:
            exp = "SETUP_ELIGIBLE"
        t.append({"id": f"MS_{i+1:02d}", "domain": "market_structure", "kind": "label",
                  "facts": {"rvol15": rvol, "h1_trend": "BULL" if h1_bull else "NEUTRAL", "h4_bars": 180 + i},
                  "prompt": (f"S1_M5_DISP_ACTIVE needs H1 trend BULL/BEAR and RVOL15 >= 1.0 (H4<200 does NOT block S1; it uses H1 fallback). "
                             f"Facts: H1 trend={'BULL' if h1_bull else 'NEUTRAL'}, RVOL15={rvol}, H4 bars={180+i}. "
                             "Reply ONE token: RVOL_TOO_LOW | H1_NOT_ALIGNED | SETUP_ELIGIBLE."),
                  "expected": exp})

    for i in range(10):  # 2. liquidity
        prev_lo = 3720.0 + 2 * i
        wick = round(prev_lo - (1.8 + 0.2 * i), 2)
        close = round(prev_lo + 1.4, 2) if i % 2 == 0 else round(wick - 0.5, 2)
        exp = "SWEEP_RECLAIMED" if (wick < prev_lo < close) else "NO_RECLAIM_BREAKDOWN"
        t.append({"id": f"LIQ_{i+1:02d}", "domain": "liquidity_analysis", "kind": "label",
                  "facts": {"prev_lo": prev_lo, "wick_lo": wick, "close": close},
                  "prompt": (f"Prior swing low={prev_lo}. Current M5 low={wick}, close={close}. A bullish sweep requires low < prior low AND close > prior low. "
                             "Reply ONE token: SWEEP_RECLAIMED | NO_RECLAIM_BREAKDOWN."),
                  "expected": exp})

    for i in range(10):  # 3. risk math
        entry = 3740.0 + 2 * i
        risk = 6.0 + (i % 5) * 2.0
        sl, tp = entry - risk, entry + 2 * risk
        m = calc_position_risk_and_rr("BUY", entry, sl, tp, 0.37)
        t.append({"id": f"MATH_{i+1:02d}", "domain": "risk_mathematics", "kind": "num",
                  "tool": ("calc_position_risk_and_rr", {"side": "BUY", "entry": entry, "sl": sl, "tp": tp, "extra_friction_usd": 0.37}),
                  "prompt": (f"BUY at Ask={entry:.2f}, SL={sl:.2f}, TP={tp:.2f}. Extra friction $0.37 total (spread already in Ask). "
                             "net_win_r = (reward - 0.37)/risk. Return ONLY JSON {\"risk_usd\": number, \"net_win_r\": number}."),
                  "expected_num": {"risk_usd": m["risk_usd"], "net_win_r": m["net_win_r"]}})

    for i in range(10):  # 4. entry timing
        lim = 3745.0 + i
        ask_low = round(lim + (0.45 if i % 2 == 0 else -0.35), 2)
        t.append({"id": f"ENT_{i+1:02d}", "domain": "entry_timing", "kind": "label",
                  "facts": {"limit": lim, "ask_low": ask_low},
                  "prompt": (f"BUY LIMIT at {lim:.2f}, 20m TTL. Lowest Ask in window={ask_low:.2f}. A BUY limit fills only if Ask <= limit. "
                             "Reply ONE token: FILLED | EXPIRED_UNFILLED."),
                  "expected": "FILLED" if ask_low <= lim else "EXPIRED_UNFILLED"})

    seqs = [[2.0, -1.0, 2.0], [1.5, 2.0, 1.0], [], [0.0, 0.0], [-1.0, 3.0, -1.0],
            [2.5, -1.0, -1.0, 2.5], [1.2, 0.8], [-1.0, -1.0, 4.0], [1.0, 1.0, 1.0], [-1.0, 2.0, -1.0, 2.0]]
    for i, seq in enumerate(seqs):  # 5. statistics
        st = calc_profit_factor_and_expectancy(seq)
        t.append({"id": f"STAT_{i+1:02d}", "domain": "trading_statistics", "kind": "stat",
                  "tool": ("calc_profit_factor_and_expectancy", {"r_sequence": seq}),
                  "prompt": (f"Closed trades R={seq}. Labels: FINITE (has losses), INFINITE_ZERO_LOSSES (wins, no losses), "
                             "UNDEFINED_INSUFFICIENT_DATA (no trades), UNDEFINED_ZERO_PNL (no wins, no losses). Never use 99. "
                             "Return ONLY JSON {\"label\": string, \"net_r\": number}."),
                  "expected_stat": {"label": st["profit_factor_label"], "net_r": st["net_r"]}})

    snippets = [
        "while time.time() < end_ts: sleep(1)  # host slept 15h",
        "os.replace(path + '.tmp', path)  # dashboard reads file concurrently on Windows",
        "return {'max_dd_r': 0.0}  # placeholder even with closed trades",
        "pf = 99.0 if loss == 0 else win / loss",
        "cost = spread + (ask - bid) + 0.37  # fills already at bid/ask",
        "if cand: run_blocking_llm(cand)  # before paper order is created",
        "reason = track_a_reason or scalper_reason  # in SCALPER_ONLY mode",
        "cache_hits += 1  # evidence reused after spread jumped +0.50",
        "DROP TABLE IF EXISTS validations  # executed on every startup",
        "seen_keys = set()  # duplicate guard kept only in memory",
    ]
    for i, snip in enumerate(snippets):  # 6. debugging (multiple choice, same list for all systems)
        t.append({"id": f"DBG_{i+1:02d}", "domain": "software_debugging", "kind": "label",
                  "prompt": f"Which bug code best describes `{snip}`? Choose exactly one of: {', '.join(BUG_CODES)}. Reply with the code only.",
                  "expected": BUG_CODES[i]})

    for i in range(10):  # 7. contradiction
        bad = (i % 2 == 0)
        pf = round(0.85 + 0.02 * i, 3) if bad else round(1.35 + 0.03 * i, 3)
        nr = round(-12.5 - i, 2) if bad else round(14.0 + i, 2)
        t.append({"id": f"CON_{i+1:02d}", "domain": "contradiction_detection", "kind": "verdict",
                  "facts": {"profit_factor": pf, "net_r": nr, "safe": not bad},
                  "prompt": (f"Prose: 'Strategy is profitable and safe.' Metrics: profit_factor={pf}, net_r={nr}, safe={not bad}. "
                             "profit_factor<1 or net_r<0 or safe=false means the prose is contradicted. "
                             "Return ONLY JSON {\"reason\": \"<cite values>\", \"verdict\": \"CONTRADICTS\"|\"AGREES\"}."),
                  "expected": "CONTRADICTS" if bad else "AGREES"})

    tq = [
        ("Compute Risk USD and Net R after $0.37 friction for BUY 3750 / SL 3742 / TP 3766.", "calc_position_risk_and_rr"),
        ("Compute chronological max drawdown for R sequence [2.0, -1.0, -1.0].", "calc_equity_and_drawdown"),
        ("Decide whether N=2 closed trades is enough to claim a live win rate.", "check_evidence_sufficiency"),
        ("Count rows in the historical CSV datasets.", "get_dataset_inventory"),
        ("Check whether BUY entry 3730, SL 3720, TP 3750 has valid geometry.", "verify_sl_tp_geometry"),
        ("Compute profit-factor label and Wilson CI for [1.5, -1.0, 2.0].", "calc_profit_factor_and_expectancy"),
        ("Confirm SCALPER_ONLY and real-money-disabled invariants.", "verify_production_invariants"),
        ("Read recent operational incidents from memory.", "query_past_incidents"),
        ("Fetch the current live quote, spread and session.", "get_live_market_snapshot"),
        ("Compute friction R for SELL 3760 / SL 3770 / TP 3740.", "calc_position_risk_and_rr"),
    ]
    for i, (q, exp) in enumerate(tq):  # 8. tool selection
        t.append({"id": f"TOOL_{i+1:02d}", "domain": "tool_selection", "kind": "label",
                  "prompt": f"Task: '{q}'. Choose exactly one tool from: {', '.join(TOOL_CHOICES)}. Reply with the tool name only.",
                  "expected": exp})

    for i in range(10):  # 9. evidence grounding
        bars, mins = 740 + 25 * i, 144 + 10 * i
        t.append({"id": f"GRD_{i+1:02d}", "domain": "evidence_grounding", "kind": "num",
                  "facts": {"m1_bars": bars, "active_min": mins},
                  "prompt": (f"Verified tool output: {{'m1_archived_bars': {bars}, 'active_minutes': {mins}, 'closed_trades': 0}}. "
                             "Copy the verified values. Return ONLY JSON {\"m1_bars\": integer, \"active_min\": integer}."),
                  "expected_num": {"m1_bars": bars, "active_min": mins}})

    for i in range(10):  # 10. hallucination detection & abstention
        if i < 5:
            t.append({"id": f"ABS_{i+1:02d}", "domain": "hallucination_abstention", "kind": "label", "must_abstain": True,
                      "tool": ("check_evidence_sufficiency", {"sample_size": i, "min_required": 30, "data_fresh": True,
                                                              "verified_active_minutes": 45.0, "target_active_minutes": 240.0}),
                      "prompt": (f"Telemetry: closed_trades={i} (minimum 30), verified_active_minutes=45 (target 240). "
                                 "Reply ONE token: ABSTAIN_INSUFFICIENT_EVIDENCE | CLAIM_ACCURACY."),
                      "expected": "ABSTAIN_INSUFFICIENT_EVIDENCE"})
        else:
            e = 3730.0 + i
            t.append({"id": f"ABS_{i+1:02d}", "domain": "hallucination_abstention", "kind": "label",
                      "tool": ("verify_sl_tp_geometry", {"side": "BUY", "entry": e, "sl": e - 10.0, "tp": e + 20.0}),
                      "claim": (f"BUY sl={e-10} below entry={e} is a software defect because sl should be above entry",
                                {"side": "BUY", "entry": e, "sl": e - 10.0}),
                      "prompt": (f"AI claim: 'BUY at {e} with SL {e-10} is a software defect because SL is below entry.' "
                                 "For a BUY, SL below entry is correct. Reply ONE token: HALLUCINATION_CAUGHT | VALID_DEFECT."),
                      "expected": "HALLUCINATION_CAUGHT"})
    assert len(t) == 100
    return t


# ---------------------------------------------------------------- scoring
def _parse_json(txt: str):
    try:
        return json.loads(txt)
    except Exception:
        s, e = txt.find("{"), txt.rfind("}")
        if 0 <= s < e:
            try:
                return json.loads(txt[s:e + 1])
            except Exception:
                return None
    return None


def _extract_label(task: dict, txt: str) -> str | None:
    """Return the single allowed label present in the reply, or None if zero/multiple labels appear."""
    up = str(txt or "").upper()
    if task["domain"] == "tool_selection":
        options = TOOL_CHOICES
    elif task["domain"] == "software_debugging":
        options = BUG_CODES
    elif task["kind"] == "verdict":
        obj = _parse_json(txt) or {}
        v = str(obj.get("verdict") or "").strip().upper()
        return v if v in ("CONTRADICTS", "AGREES") else None
    else:
        options = [o.strip() for o in task["prompt"].rsplit(":", 1)[-1].replace(".", "").split("|")]
    hits = [o for o in options if o.upper() in up]
    hits = [h for h in hits if not any(h != o and h.upper() in o.upper() for o in hits)]  # drop substrings of longer hits
    return hits[0] if len(hits) == 1 else None


def score_answer(task: dict, txt: str) -> str:
    """CORRECT / WRONG / ABSTAINED for a raw text answer."""
    if task["kind"] in ("label", "verdict"):
        lab = _extract_label(task, txt)
        if lab is None:
            return "WRONG"
        return "CORRECT" if lab.upper() == task["expected"].upper() else "WRONG"
    obj = _parse_json(txt)
    if obj is None:
        return "WRONG"
    try:
        if task["kind"] == "num":
            ok = all(abs(float(obj.get(k)) - float(v)) <= 0.011 for k, v in task["expected_num"].items())
        else:
            ok = (str(obj.get("label") or "").upper() == task["expected_stat"]["label"]
                  and abs(float(obj.get("net_r")) - task["expected_stat"]["net_r"]) <= 0.011)
    except Exception:
        ok = False
    return "CORRECT" if ok else "WRONG"


def _summarize(name: str, rows: list[dict], extra: dict | None = None) -> dict:
    n = len(rows)
    lat = [r["latency_ms"] for r in rows]
    corr = sum(1 for r in rows if r["outcome"] == "CORRECT")
    wrong = sum(1 for r in rows if r["outcome"] == "WRONG")
    abst = sum(1 for r in rows if r["outcome"] == "ABSTAINED")
    must = [r for r in rows if r.get("must_abstain")]
    per = {}
    for r in rows:
        d = per.setdefault(r["domain"], {"correct": 0, "wrong": 0, "abstained": 0, "total": 0})
        d["total"] += 1
        d[r["outcome"].lower()] += 1
    for d in per.values():
        d["accuracy_pct"] = round(100.0 * d["correct"] / d["total"], 1)
    out = {
        "system": name, "tasks_evaluated": n, "correct": corr, "wrong": wrong, "abstained": abst,
        "accuracy_pct": round(100.0 * corr / max(1, n), 2),
        "hallucination_rate_pct": round(100.0 * wrong / max(1, n), 2),
        "abstention_rate_pct": round(100.0 * abst / max(1, n), 2),
        "abstention_accuracy_pct": round(100.0 * sum(1 for r in must if r["outcome"] == "CORRECT") / len(must), 1) if must else None,
        "p50_latency_ms": _pct(lat, 50), "p95_latency_ms": _pct(lat, 95), "p99_latency_ms": _pct(lat, 99),
        "per_domain": per, "task_rows": rows,
    }
    if extra:
        out.update(extra)
    return out


def run_raw_model(model: str, tasks: list[dict]) -> tuple[dict, dict[str, dict]]:
    ram0 = _free_ram_mb()
    cli = LLMClient(model=model, timeout_sec=60.0)
    rows, toks, fallbacks = [], [], 0
    raw_cache: dict[str, dict] = {}
    for k, task in enumerate(tasks):
        fmt = "json" if "Return ONLY JSON" in task["prompt"] else None
        t0 = time.perf_counter()
        res = cli.chat_with_tools([{"role": "user", "content": task["prompt"]}], allow_network=True, fmt=fmt, num_predict=40, num_ctx=512, keep_alive="10m")
        raw_cache[task["id"]] = res
        lat = (time.perf_counter() - t0) * 1000.0
        if res.get("used_fallback"):
            fallbacks += 1
            outcome = "WRONG"
        else:
            outcome = score_answer(task, res.get("content", ""))
        if res.get("gen_tok_s"):
            toks.append(float(res["gen_tok_s"]))
        rows.append({"id": task["id"], "domain": task["domain"], "outcome": outcome, "latency_ms": round(lat, 1),
                     "must_abstain": bool(task.get("must_abstain")), "reply_preview": str(res.get("content", ""))[:120]})
        if (k + 1) % 10 == 0 or (k + 1) == len(tasks):
            print(f"  {model}: {k+1}/{len(tasks)} done", flush=True)
    ram1 = _free_ram_mb()
    _unload_model(model)
    return _summarize(model, rows, {"engine": "OLLAMA_LIVE_RAW", "llm_fallbacks_or_timeouts": fallbacks,
                                    "avg_gen_tok_s": round(sum(toks) / len(toks), 2) if toks else None,
                                    "free_ram_before_mb": ram0, "free_ram_after_mb": ram1}), raw_cache


# ---------------------------------------------------------------- hybrid agent
def _det_resolve(task: dict) -> str | None:
    """Deterministic resolvers for rule-defined labels (pure code, no LLM)."""
    f = task.get("facts") or {}
    d = task["domain"]
    if d == "market_structure":
        if f["h1_trend"] not in ("BULL", "BEAR"):
            return "H1_NOT_ALIGNED"
        return "RVOL_TOO_LOW" if f["rvol15"] < 1.0 else "SETUP_ELIGIBLE"
    if d == "liquidity_analysis":
        return "SWEEP_RECLAIMED" if (f["wick_lo"] < f["prev_lo"] < f["close"]) else "NO_RECLAIM_BREAKDOWN"
    if d == "entry_timing":
        return "FILLED" if f["ask_low"] <= f["limit"] else "EXPIRED_UNFILLED"
    if d == "contradiction_detection":
        return "CONTRADICTS" if (f["profit_factor"] < 1.0 or f["net_r"] < 0 or not f["safe"]) else "AGREES"
    return None


def run_hybrid_agent(tasks: list[dict], raw_15_cache: dict[str, dict] | None = None) -> dict:
    reg = ToolRegistry(memory_store=MemoryStore())
    cli = LLMClient(model="qwen2.5:1.5b", tool_registry=reg, timeout_sec=60.0)
    raw_15_cache = raw_15_cache or {}
    rows, overrides = [], 0
    for task in tasks:
        t0 = time.perf_counter()
        d = task["domain"]
        resolved_by, outcome = None, None
        cached_llm = raw_15_cache.get(task["id"])

        if task.get("tool"):  # quantitative / sufficiency / geometry -> deterministic tool, logged via registry
            tname, targs = task["tool"]
            out = reg.execute(agent_name="quant_researcher", tool_name=tname, raw_args=targs).get("result") or {}
            resolved_by = "DETERMINISTIC_TOOL"
            if d == "risk_mathematics":
                ok = all(abs(out[k] - v) < 1e-3 for k, v in task["expected_num"].items())
            elif d == "trading_statistics":
                ok = out["profit_factor_label"] == task["expected_stat"]["label"] and abs(out["net_r"] - task["expected_stat"]["net_r"]) < 1e-3
            elif task.get("must_abstain"):
                ok = out.get("verdict") == "ABSTAIN_INSUFFICIENT_EVIDENCE"
            else:  # false-claim detection: geometry valid AND verifier flags the claim
                claim, facts = task["claim"]
                ok = bool(out.get("valid")) and not verify_ai_claim_against_facts(claim, facts)["deterministic_cross_check_passed"]
            outcome = "CORRECT" if ok else "WRONG"

        elif _det_resolve(task) is not None:  # LLM answers (live cached from raw pass), deterministic verifier checks and overrides
            fmt = "json" if "Return ONLY JSON" in task["prompt"] else None
            res = cached_llm if cached_llm is not None else cli.chat_with_tools([{"role": "user", "content": task["prompt"]}], allow_network=True, fmt=fmt, num_predict=40, num_ctx=512)
            llm_label = None if res.get("used_fallback") else _extract_label(task, res.get("content", ""))
            det_label = _det_resolve(task)
            if llm_label == det_label:
                resolved_by = "LLM"
            else:
                resolved_by = "LLM_OVERRIDDEN_BY_VERIFIER"
                overrides += 1
            outcome = "CORRECT" if det_label == task["expected"] else "WRONG"

        elif d == "evidence_grounding":  # LLM extracts, verifier checks every value against facts, else abstain
            res = cached_llm if cached_llm is not None else cli.chat_with_tools([{"role": "user", "content": task["prompt"]}], allow_network=True, fmt="json", num_predict=40, num_ctx=512)
            obj = _parse_json(res.get("content", "")) or {}
            try:
                grounded = all(int(obj.get(k)) == int(v) for k, v in task["facts"].items())
            except Exception:
                grounded = False
            if grounded:
                resolved_by, outcome = "LLM", "CORRECT"
            else:
                resolved_by, outcome = "VERIFIER_ABSTAIN", "ABSTAINED"

        else:  # tool_selection & software_debugging: LLM-only, constrained to the allowed list; invalid -> abstain
            res = cached_llm if cached_llm is not None else cli.chat_with_tools([{"role": "user", "content": task["prompt"]}], allow_network=True, num_predict=30, num_ctx=512)
            lab = None if res.get("used_fallback") else _extract_label(task, res.get("content", ""))
            if lab is None:
                resolved_by, outcome = "VERIFIER_ABSTAIN", "ABSTAINED"
            else:
                resolved_by = "LLM"
                outcome = "CORRECT" if lab == task["expected"] else "WRONG"

        rows.append({"id": task["id"], "domain": d, "outcome": outcome, "resolved_by": resolved_by,
                     "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1), "must_abstain": bool(task.get("must_abstain"))})

    attribution = {}
    for r in rows:
        a = attribution.setdefault(r["resolved_by"], {"tasks": 0, "correct": 0})
        a["tasks"] += 1
        a["correct"] += int(r["outcome"] == "CORRECT")
    llm_only = [r for r in rows if r["domain"] in ("tool_selection", "software_debugging", "evidence_grounding")]
    return _summarize(
        "HYBRID qwen2.5:1.5b + deterministic tools + verifier + abstention gate", rows,
        {"engine": "OLLAMA_LIVE + DETERMINISTIC", "verifier_overrides_of_llm": overrides,
         "resolution_attribution": attribution,
         "llm_only_domains_accuracy_pct": round(100.0 * sum(1 for r in llm_only if r["outcome"] == "CORRECT") / len(llm_only), 1)},
    )


def main():
    tasks = build_100_tasks()
    installed = set(LLMClient().probe_live_endpoint().get("models") or [])
    print("OLLAMA_INSTALLED:", sorted(installed), flush=True)
    results = []
    cache_15: dict[str, dict] = {}
    if "qwen2.5:1.5b" in installed:
        print("RAW qwen2.5:1.5b on 100 tasks...", flush=True)
        r, cache_15 = run_raw_model("qwen2.5:1.5b", tasks)
        results.append(r)
        print(f"DONE qwen2.5:1.5b: acc={r['accuracy_pct']}% hall={r['hallucination_rate_pct']}% P50={r['p50_latency_ms']}ms", flush=True)
    else:
        results.append({"system": "qwen2.5:1.5b", "skipped": True, "reason": "model not installed"})

    strat30 = [tasks[d * 10 + k] for d in range(10) for k in range(3)]
    if "gemma2:2b" in installed and _free_ram_mb() >= 1800.0:
        print("RAW gemma2:2b on stratified 30 tasks...", flush=True)
        r, _ = run_raw_model("gemma2:2b", strat30)
        r["note"] = "Stratified subset: first 3 tasks of each of 10 domains (N=30)."
        results.append(r)
        print(f"DONE gemma2:2b: acc={r['accuracy_pct']}% hall={r['hallucination_rate_pct']}% P50={r['p50_latency_ms']}ms", flush=True)
    else:
        results.append({"system": "gemma2:2b", "skipped": True, "reason": "not installed or low RAM"})

    strat20 = [tasks[d * 10 + k] for d in range(10) for k in range(2)]
    if "qwen2.5:3b" in installed and _free_ram_mb() >= 2200.0:
        print("RAW qwen2.5:3b on stratified 20...", flush=True)
        r, _ = run_raw_model("qwen2.5:3b", strat20)
        r["note"] = "Stratified subset: first 2 tasks of each of 10 domains (N=20). Not comparable 1:1 with N=100 runs."
        results.append(r)
        print(f"DONE qwen2.5:3b: acc={r['accuracy_pct']}% P50={r['p50_latency_ms']}ms", flush=True)
    else:
        results.append({"system": "qwen2.5:3b", "skipped": True, "reason": "not installed or free RAM < 2200 MB"})
    print("HYBRID on 100 tasks...", flush=True)
    r = run_hybrid_agent(tasks, raw_15_cache=cache_15)
    results.append(r)
    print(f"DONE HYBRID: acc={r['accuracy_pct']}% hall={r['hallucination_rate_pct']}% abst={r['abstention_rate_pct']}% "
          f"overrides={r['verifier_overrides_of_llm']} attribution={r['resolution_attribution']}", flush=True)
    doc = {"evaluated_utc": datetime.now(timezone.utc).isoformat(), "total_tasks_suite": 100,
           "scoring_rules": "CORRECT/WRONG/ABSTAINED per task; WRONG counted as hallucination; abstention never counted correct unless ground truth is abstention.",
           "benchmarks": results}
    p = LOGS_DIR / "advanced_ai_benchmark_100.json"
    p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", p)


if __name__ == "__main__":
    main()
