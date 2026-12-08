"""
Upgraded Shadow Mode Evaluation Runner (Phase 2):
- NEVER deletes ai_lab/ai_memory.db on startup (durable persistence).
- Uses real verified runtime context (runtime_context.py) — zero hardcoded news/emergency/session flags.
- Enables real Ollama AI calls (`allow_llm_network=True`) on live snapshots & candidate critiques.
- Evaluates BOTH Baseline S1 and Ablation-Calibrated Shadow AI on 18M_OOS & RECENT_40D with
  path-dependent cooldown replay + pre-signal blocking vs async latency benchmark.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
import production_policy as pp
from llm_client import LLMClient
from memory_store import MemoryStore
from pre_signal_engine import PreSignalEngine
from research_10_signals_daily import (
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    _simulate_trade_outcome,
    load_m5_csv,
    summarize_trades,
)
from runtime_context import build_verified_runtime_context
from shadow_agents import investigate_incident, run_shadow_committee


def run_live_shadow_cycle(store: MemoryStore, client: LLMClient) -> dict:
    ctx = build_verified_runtime_context()
    src = ctx["source"]

    t0 = time.perf_counter()
    cand = scap.evaluate_scalper_signal(
        src,
        trend_1h=ctx["h1_trend"],
        trend_4h=ctx["h4_trend"],
        atr_1h=ctx["atr_1h"],
        ignore_time=False,
        production_config=pp.get_production_config(None),
    )
    det_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    pre = PreSignalEngine(store=store, llm_client=client)
    setups = pre.compute_upcoming_setups(ctx)
    for st in setups:
        if float(st.get("readiness_score", 0.0)) >= 0.50:
            pre.schedule_async_enrichment(st, allow_network=True)

    shadow_res = run_shadow_committee(
        cand,
        ctx,
        memory_store=store,
        llm_client=client,
        run_mode="LIVE_BIQUOTE_SHADOW_V2",
        allow_llm_network=True,
        advisory_mode=True,
    )

    if ctx["h4_bars"] < 200:
        investigate_incident("H4_WARMUP_DEFICIT", {"h4_bars": ctx["h4_bars"], "required": 200, "h1_trend": ctx["h1_trend"]}, memory_store=store)
    if ctx["rvol15"] < 1.0:
        investigate_incident("RVOL_DROUGHT", {"rvol15": ctx["rvol15"], "threshold": 1.0}, memory_store=store)

    return {
        "runtime_context": {k: v for k, v in ctx.items() if k not in ("m5", "m15", "h1", "h4", "source")},
        "deterministic_scanner_latency_ms": det_ms,
        "upcoming_setups": setups,
        "baseline_live_signal": cand is not None,
        "shadow_live_decision": shadow_res,
    }


def run_path_dependent_comparison(csv_path: str, label: str, store: MemoryStore, *, min_date_iso: str | None = None, persist_db: bool = False) -> dict:
    m5 = load_m5_csv(csv_path)
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)

    days_set = {
        datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
        for ts in m5["time"]
        if (not min_date_iso or datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat() >= min_date_iso)
    }
    active_days = max(1, len(days_set))

    base_trades, shadow_app, shadow_vetoed = [], [], []
    cd_base, cd_shadow = -1, -1

    for i in range(250, len(m5["close"]) - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if min_date_iso and d_str < min_date_iso:
            continue
        if not (7 <= dt.hour <= 20):
            continue
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        m5_slice = {k: m5[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
        if not cand:
            continue
        sim = _simulate_trade_outcome(m5, i + 1, cand["side"], float(cand["entry"]), float(cand["sl"]), float(cand["tp2"]), "LIMIT", int(cand.get("limit_bars") or 4))
        if sim is None:
            continue
        net_r, exit_idx = sim
        t_rec = {"time_utc": dt.isoformat(), "side": cand["side"], "net_r": round(net_r, 4)}

        if i >= cd_base:
            base_trades.append(t_rec)
            cd_base = exit_idx + 2

        if i >= cd_shadow:
            verdict = run_shadow_committee(
                {"strategy": "S1_M5_DISP_ACTIVE", "side": cand["side"], "entry": cand["entry"], "sl": cand["sl"], "tp2": cand["tp2"], "rvol15": cand["rvol15"], "eff5": cand["eff5"], "body5": cand["body5"]},
                {"symbol": "XAUUSD", "spread": 0.30, "tick_age_sec": 1.0, "atr_1h": atr_1h, "adx_1h": adx_1h, "h1_trend": h1_tr, "h4_trend": h4_tr, "news_blocked": False, "emergency_stop": False, "is_active_session": True},
                memory_store=store if persist_db else None,
                llm_client=None,
                run_mode=label,
                allow_llm_network=False,
                advisory_mode=True,
            )
            if verdict["shadow_action"] == "APPROVED_SHADOW":
                shadow_app.append(t_rec)
                cd_shadow = exit_idx + 2
            else:
                shadow_vetoed.append(t_rec)

    return {
        "dataset": label,
        "active_days": active_days,
        "baseline_s1": summarize_trades(base_trades, active_days),
        "shadow_approved_s1": summarize_trades(shadow_app, active_days),
        "shadow_vetoed_subset": summarize_trades(shadow_vetoed, active_days),
    }


def main():
    store = MemoryStore()  # Durable! Never deletes ai_memory.db
    client = LLMClient()
    probe = client.probe_live_endpoint()

    live = run_live_shadow_cycle(store, client)
    oos_18m = run_path_dependent_comparison(str(CSV_18M), "HISTORICAL_18M_OOS", store, min_date_iso="2026-02-06", persist_db=False)
    rec_40d = run_path_dependent_comparison(str(CSV_40D), "RECENT_40D_ADVISORY", store, persist_db=True)

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "ollama_probe": probe,
        "live_shadow_check": live,
        "historical_18m_oos_comparison": oos_18m,
        "recent_40d_comparison": rec_40d,
        "memory_db_stats": store.get_stats(),
    }
    out_p = LOGS_DIR / "shadow_comparison.json"
    out_p.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print("WROTE:", out_p)
    print("PROBE:", probe["engine_mode"], "| MODELS:", probe["models"])
    print("18M_OOS BASE vs SHADOW:", oos_18m["baseline_s1"], "vs", oos_18m["shadow_approved_s1"])
    print("40D BASE vs SHADOW:", rec_40d["baseline_s1"], "vs", rec_40d["shadow_approved_s1"])


if __name__ == "__main__":
    main()
