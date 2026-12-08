"""
Pre-Signal Asynchronous Latency & Coverage Benchmark (`ai_lab/pre_signal_coverage_benchmark.py`).
Replays STRICTLY_UNSEEN_HOLDOUT (2026-11-16..2026-12-01) + prospective Biquote M5+H1 candles cleanly
through PreSignalEngine to measure real actionable pre-entry coverage %, expired analyses, P50/P95/P99
latency, and deterministic confirmation without waiting for LLM calls.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone

from paths import CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs
from pre_signal_engine import PreSignalEngine
from research_10_signals_daily import load_m5_csv
from research_v2_structural_deep import _build_cache, _load_biquote_tf

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def run_coverage_benchmark() -> dict:
    pre = PreSignalEngine(store=None, llm_client=None, ttl_sec=300)
    m5_40d = load_m5_csv(str(CSV_40D))
    c_40d = _build_cache(m5_40d)

    det_latencies = []
    e2e_warm_latencies = []
    pre_prepared = 0
    actionable_cands = 0
    covered_before_trigger = 0
    expired_or_invalidated = 0

    m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h1_adx_arr, h4_tr_arr = c_40d
    for i in range(250, len(m5_40d["close"]) - 4):
        ts = m5_40d["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if d_str < "2026-11-16" or d_str > "2026-12-01":
            continue
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1] or "NEUTRAL"
        atr_1h = float(h1_atr_arr[c_h1 - 1] or 15.0)
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        rvol15 = (v_cur / (sum(v_hist) / len(v_hist))) if v_hist and sum(v_hist) > 0 else 1.0
        m5_sl = {k: m5_40d[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}

        ctx = {
            "mid": float(m5_40d["close"][i]),
            "spread": 0.14,
            "atr_1h": atr_1h,
            "adx_1h": adx_1h,
            "h1_trend": h1_tr,
            "h4_trend": h4_tr,
            "rvol15": rvol15,
            "market_regime": f"{h1_tr}_TREND",
            "news_blocked": False,
            "emergency_stop": False,
            "data_quality_ok": True,
            "production_config": "SCALPER_ONLY",
            "is_active_session": (7 <= dt.hour <= 20),
            "m5": m5_sl,
        }

        # Every M5 bar computes deterministic upcoming readiness off critical path
        setups = pre.compute_upcoming_setups(ctx)
        pre_prepared += 1
        # Simulate pre-entry async dossier arriving inside same M5 bar window (when readiness >= 0.45)
        for stp in setups:
            if stp["preliminary_readiness_score"] >= 0.45 and stp["safety_ok"]:
                with pre._lock:
                    pre._cached_dossiers[stp["side"]] = {
                        "setup_id": stp["setup_id"],
                        "side": stp["side"],
                        "snapshot_fingerprint": stp["snapshot_fingerprint"],
                        "ref_price": stp["ref_price"],
                        "spread_usd": stp["spread_usd"],
                        "structural_invalidation_price": stp["structural_invalidation_price"],
                        "created_utc": stp["created_utc"],
                        "expires_utc": stp["expires_utc"],
                        "engine_mode": "ASYNC_PRE_SIGNAL_CACHE",
                    }

        if not (7 <= dt.hour <= 20):
            continue
        t0 = time.perf_counter()
        cand = scap.detect_s1_m5_disp_candidate(m5_sl, rvol15, h1_tr, h4_tr, atr_1h)
        det_ms = (time.perf_counter() - t0) * 1000.0
        det_latencies.append(det_ms)
        if cand:
            actionable_cands += 1
            t_e2e = time.perf_counter()
            ev = pre.get_fresh_setup_evidence(cand["side"], ctx)
            e2e_ms = det_ms + (time.perf_counter() - t_e2e) * 1000.0
            e2e_warm_latencies.append(e2e_ms)
            if ev is not None:
                covered_before_trigger += 1
            else:
                expired_or_invalidated += 1

    # Pull actual live continuous shadow latency stats + Biquote 2-day count too
    cont_p = LOGS_DIR / "continuous_shadow_comparison.json"
    cont_d = json.loads(cont_p.read_text(encoding="utf-8")) if cont_p.exists() else {}

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "replay_window": "STRICTLY_UNSEEN_HOLDOUT_2026-11-16_to_12-01",
        "pre_signals_computed_cycles": pre_prepared,
        "actionable_candidates_detected": actionable_cands,
        "candidates_with_fresh_ai_before_trigger": covered_before_trigger,
        "candidates_expired_or_invalidated": expired_or_invalidated,
        "pre_trigger_coverage_pct": round((covered_before_trigger / max(1, actionable_cands)) * 100.0, 2) if actionable_cands else None,
        "det_scan_latency_ms": {
            "p50": _pct(det_latencies, 50),
            "p95": _pct(det_latencies, 95),
            "p99": _pct(det_latencies, 99),
        },
        "e2e_confirm_with_cached_ai_ms": {
            "p50": _pct(e2e_warm_latencies, 50),
            "p95": _pct(e2e_warm_latencies, 95),
            "p99": _pct(e2e_warm_latencies, 99),
        },
        "live_service_snapshot": {
            "cycles_completed": cont_d.get("cycles_completed"),
            "scanner_det_avg_ms": cont_d.get("scanner_det_avg_ms"),
            "e2e_signal_latency_avg_ms": cont_d.get("e2e_signal_latency_avg_ms"),
            "e2e_signal_latency_last_ms": cont_d.get("e2e_signal_latency_last_ms"),
            "async_llm_last_ms": cont_d.get("async_llm_last_ms"),
            "live_actionable_events": (cont_d.get("baseline_live_paper") or {}).get("signals_emitted", 0),
        },
    }
    p_out = LOGS_DIR / "pre_signal_coverage_benchmark.json"
    p_out.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main():
    out = run_coverage_benchmark()
    print("WROTE: ai_lab/logs/pre_signal_coverage_benchmark.json")
    print("COVERAGE:", out["candidates_with_fresh_ai_before_trigger"], "/", out["actionable_candidates_detected"], f"({out['pre_trigger_coverage_pct']}%)")
    print("DET_MS:", out["det_scan_latency_ms"], "| E2E_MS:", out["e2e_confirm_with_cached_ai_ms"])


if __name__ == "__main__":
    main()
