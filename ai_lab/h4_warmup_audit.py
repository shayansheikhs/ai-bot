"""
Isolated H4 Warmup, H1 Fallback, and Per-Strategy Rejection Audit.
Runs strictly read-only against gold-fix/ and stores outputs inside ai_lab/.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

from pathlib import Path
from paths import GOLD_FIX_DIR as _GF_PATH, LOGS_DIR as _LOGS_PATH, GOLD_DESK_DB

GOLD_FIX_DIR = str(_GF_PATH)
LOGS_DIR = str(_LOGS_PATH)
os.makedirs(LOGS_DIR, exist_ok=True)

if GOLD_FIX_DIR not in sys.path:
    sys.path.insert(0, GOLD_FIX_DIR)

import agent_scalper as scap
import biquote_client as bqc
import gold_config as cfg
import gold_coordinator as coord
import indicators as ind
import production_policy as pp
import strategy_families as sf
import strategy_registry as sr


def inspect_desk_db_archive(desk_db_path: str) -> dict:
    """Read-only inspection of Biquote permanent archive in gold-fix/data/desk.db."""
    if not os.path.exists(desk_db_path):
        return {"error": f"Missing {desk_db_path}"}
    conn = sqlite3.connect(f"file:{desk_db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT timeframe, COUNT(*) as cnt, MIN(time_utc) as min_t, MAX(time_utc) as max_t
            FROM candles
            WHERE symbol = 'BIQUOTE_XAUUSD' AND complete = 1
            GROUP BY timeframe
            ORDER BY timeframe
            """
        ).fetchall()
    finally:
        conn.close()
    out = {}
    for tf, cnt, min_t, max_t in rows:
        out[tf] = {
            "count": int(cnt),
            "oldest_utc": datetime.fromtimestamp(int(min_t), tz=timezone.utc).isoformat() if min_t else None,
            "newest_utc": datetime.fromtimestamp(int(max_t), tz=timezone.utc).isoformat() if max_t else None,
            "span_hours": round((int(max_t) - int(min_t)) / 3600.0, 2) if (min_t and max_t) else 0.0,
        }
    return out


def main():
    src = bqc.BiquoteSource(
        enable_stream=False,
        cache_path=os.path.join(LOGS_DIR, "biquote_audit_cache.json"),
        db_path=os.path.join(LOGS_DIR, "biquote_audit_temp.db"),
        archive_dir=None,
    )

    tick = src.get_tick() or {}
    dq = src.data_quality_check()

    tf_spans = {}
    rates_by_tf = {}
    for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
        r = src.get_rates(tf, 600)
        rates_by_tf[tf] = r
        times = (r or {}).get("time") or []
        cnt = len(times)
        tf_spans[tf] = {
            "count": cnt,
            "oldest_utc": datetime.fromtimestamp(int(times[0]), tz=timezone.utc).isoformat() if cnt else None,
            "newest_utc": datetime.fromtimestamp(int(times[-1]), tz=timezone.utc).isoformat() if cnt else None,
            "span_hours": round((int(times[-1]) - int(times[0])) / 3600.0, 2) if cnt >= 2 else 0.0,
        }

    desk_db_archive = inspect_desk_db_archive(os.path.join(GOLD_FIX_DIR, "gold_desk.db"))

    m5 = rates_by_tf["M5"]
    m15 = rates_by_tf["M15"]
    h1 = rates_by_tf["H1"]
    h4 = rates_by_tf["H4"]

    h1_trend = scap.compute_h1_trend(h1) if h1 else "NEUTRAL"
    h4_trend = scap.compute_h4_trend(h4) if h4 else "NEUTRAL"
    atr_1h = float(ind.atr(h1["high"], h1["low"], h1["close"], 14) or 0.0) if h1 else 0.0
    adx_1h_res = ind.adx(h1["high"], h1["low"], h1["close"], 14) if h1 and len(h1.get("close") or []) >= 30 else None
    adx_1h = adx_1h_res.get("adx") if isinstance(adx_1h_res, dict) else adx_1h_res
    rvol15 = scap._compute_rvol_15m(m15) if m15 else None

    # Decompose H1 EMA20/EMA50 and H4 EMA50/EMA200 manually for audit clarity
    h1_e20 = ind.ema(h1["close"], 20) if h1 and len(h1.get("close") or []) >= 20 else None
    h1_e50 = ind.ema(h1["close"], 50) if h1 and len(h1.get("close") or []) >= 50 else None
    h4_e50 = ind.ema(h4["close"], 50) if h4 and len(h4.get("close") or []) >= 50 else None
    h4_e200 = ind.ema(h4["close"], 200) if h4 and len(h4.get("close") or []) >= 200 else None

    # Last 3 closed M5 bars displacement decomposition
    m5_recent = []
    if m5 and len(m5["close"]) >= 12:
        n = len(m5["close"])
        for idx in range(max(7, n - 5), n):
            o = float(m5["open"][idx])
            h = float(m5["high"][idx])
            l = float(m5["low"][idx])
            c = float(m5["close"][idx])
            rng = max(1e-9, h - l)
            body = abs(c - o)
            eff = body / rng
            prev_hi = max(float(m5["high"][j]) for j in range(idx - 6, idx))
            prev_lo = min(float(m5["low"][j]) for j in range(idx - 6, idx))
            m5_recent.append({
                "time_utc": datetime.fromtimestamp(int(m5["time"][idx]), tz=timezone.utc).isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "body": round(body, 3),
                "range": round(rng, 3),
                "efficiency": round(eff, 3),
                "broke_6bar_high": c > prev_hi,
                "broke_6bar_low": c < prev_lo,
                "min_body_needed_disp": round(max(1.5, 0.22 * atr_1h), 3),
            })

    cand_s1 = scap.detect_s1_m5_disp_candidate(m5, rvol15, h1_trend, h4_trend, atr_1h) if (m5 and h1 and atr_1h) else None

    prod_cfg = pp.get_production_config(None)
    scalper_eval_live = scap.evaluate_scalper_signal(
        src,
        trend_1h=h1_trend,
        trend_4h=h4_trend,
        atr_1h=atr_1h,
        ignore_time=False,
        production_config=prod_cfg,
    )

    # Synthetic H1 fallback trigger verification (passing M5 bars matching S1 rules with H4='NEUTRAL' and H1='BULL')
    # Only to verify logic path in memory without emitting signals
    synth_bars = {
        "open": [2500.0] * 14 + [2502.0],
        "high": [2502.0] * 14 + [2512.0],
        "low": [2498.0] * 14 + [2501.8],
        "close": [2501.0] * 14 + [2511.5],
        "time": [1700000000 + i * 300 for i in range(15)],
        "volume": [100.0] * 15,
    }
    fallback_proof_cand = scap.detect_s1_m5_disp_candidate(
        synth_bars,
        rvol15=1.25,
        trend_1h="BULL",
        trend_4h="NEUTRAL",
        atr_1h=15.0,
    )

    coord_state_path = os.path.join(LOGS_DIR, "coord_state_audit.json")
    track_a_buy = coord.audit_trade_setup(
        src, "BUY", ignore_time=False, defer_diag=True, state_path=coord_state_path, production_config=prod_cfg
    )
    track_a_sell = coord.audit_trade_setup(
        src, "SELL", ignore_time=False, defer_diag=True, state_path=coord_state_path, production_config=prod_cfg
    )

    rep1 = track_a_buy.get("agent_1_session_news") or {}
    rep3_buy = track_a_buy.get("agent_3_smc_structure") or {}
    rep3_sell = track_a_sell.get("agent_3_smc_structure") or {}

    all_fam = sf.evaluate_all_executable_strategies(
        src,
        rep1=rep1,
        rep3_buy=rep3_buy,
        rep3_sell=rep3_sell,
        spread=tick.get("spread"),
    )

    # Check registry status for each strategy
    registry_map = {}
    for sid in sf.STRATEGY_FAMILIES:
        info = sr.get_strategy_info(sid) if hasattr(sr, "get_strategy_info") else {}
        registry_map[sid] = info

    h4_count = tf_spans["H4"]["count"]
    h4_db_count = (desk_db_archive.get("H4") or {}).get("count", h4_count)
    bars_missing = max(0, int(cfg.EMA_SLOW) - int(h4_db_count))

    # Reconstructability check: does any lower TF overlap BEFORE H4 oldest timestamp?
    h4_oldest = tf_spans["H4"]["oldest_utc"]
    lower_tfs_before_h4_oldest = {}
    for ltf in ("M1", "M5", "M15", "M30", "H1"):
        ltf_oldest = tf_spans[ltf]["oldest_utc"]
        lower_tfs_before_h4_oldest[ltf] = {
            "oldest_utc": ltf_oldest,
            "covers_earlier_than_h4_oldest": bool(ltf_oldest and h4_oldest and ltf_oldest < h4_oldest),
        }

    report = {
        "audit_utc": datetime.now(timezone.utc).isoformat(),
        "production_config": prod_cfg,
        "strategy_version": cfg.STRATEGY_VERSION,
        "strategy_version_frozen": cfg.STRATEGY_VERSION_FROZEN,
        "live_tick": tick,
        "data_quality": dq,
        "biquote_live_tf_spans": tf_spans,
        "desk_db_permanent_archive": desk_db_archive,
        "h4_warmup_math": {
            "ema_slow_required": int(cfg.EMA_SLOW),
            "h4_bars_available_live_rest": h4_count,
            "h4_bars_in_desk_db": h4_db_count,
            "h4_bars_missing_for_ema200": bars_missing,
            "trading_hours_needed_at_4h_per_bar": bars_missing * 4,
            "approx_trading_days_needed_23h_day": round((bars_missing * 4) / 23.0, 2),
            "h4_oldest_utc": h4_oldest,
            "lower_tfs_before_h4_oldest": lower_tfs_before_h4_oldest,
            "can_reconstruct_200_h4_from_lower_biquote_tfs": False,
        },
        "trend_and_indicator_state": {
            "h4_trend_compute_h4_trend": h4_trend,
            "h4_ema50": round(float(h4_e50), 3) if h4_e50 is not None else None,
            "h4_ema200": round(float(h4_e200), 3) if h4_e200 is not None else None,
            "h1_trend_compute_h1_trend": h1_trend,
            "h1_ema20": round(float(h1_e20), 3) if h1_e20 is not None else None,
            "h1_ema50": round(float(h1_e50), 3) if h1_e50 is not None else None,
            "atr_1h": round(atr_1h, 3),
            "adx_1h": round(float(adx_1h), 3) if adx_1h is not None else None,
            "rvol_15m": round(float(rvol15), 3) if rvol15 is not None else None,
        },
        "s1_m5_disp_active_diagnostics": {
            "live_evaluate_scalper_signal": scalper_eval_live,
            "direct_detect_s1_candidate": cand_s1,
            "recent_m5_bars": m5_recent,
            "h1_fallback_verification_with_h4_neutral": {
                "triggered": fallback_proof_cand is not None,
                "candidate_direction": (fallback_proof_cand or {}).get("side"),
                "note": "Proves detect_s1_m5_disp_candidate accepts trend_4h='NEUTRAL' + trend_1h='BULL'/'BEAR' without H4>=200.",
            },
        },
        "track_a_coordinator_diagnostics": {
            "buy_decision": track_a_buy.get("decision"),
            "buy_smc_tradable": rep3_buy.get("tradable"),
            "buy_smc_reason": rep3_buy.get("reason"),
            "sell_decision": track_a_sell.get("decision"),
            "sell_smc_tradable": rep3_sell.get("tradable"),
            "sell_smc_reason": rep3_sell.get("reason"),
            "forward_test_log_attribution_root_cause": (
                "In forward_test.py lines 780-809, when scalper candidate is None in SCALPER_ONLY mode, "
                "rej_reason falls back to Track A's ab_res['decision'], which is produced by "
                "agent_3_smc_structure.py line 1620 ('BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 180)'). "
                "That Track A string does NOT mean S1_M5_DISP_ACTIVE was blocked by H4<200."
            ),
        },
        "all_strategy_families_diagnostics": all_fam,
    }

    out_json = os.path.join(LOGS_DIR, "h4_warmup_audit.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)

    print("WROTE:", out_json)
    print("LIVE_TICK:", tick.get("bid"), tick.get("ask"), "spread=", tick.get("spread"), "age_s=", tick.get("age_sec"))
    print("H4_BARS:", h4_count, "| DESK_DB_H4:", h4_db_count, "| MISSING_FOR_200:", bars_missing)
    print("H4_TREND:", h4_trend, "| H1_TREND:", h1_trend, "| H1_E20/E50:", round(float(h1_e20 or 0), 2), round(float(h1_e50 or 0), 2))
    print("S1_LIVE_EVAL:", scalper_eval_live)
    print("S1_H1_FALLBACK_PROOF_TRIGGERED:", fallback_proof_cand is not None)
    print("TRACK_A_BUY:", track_a_buy.get("decision"))
    for sid, res in all_fam.items():
        print(f"FAMILY {sid}: signal={res.get('detected')} status={res.get('status')} stage={res.get('stage')} reasons={res.get('rejection_reasons')}")


if __name__ == "__main__":
    main()
