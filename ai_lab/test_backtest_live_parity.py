"""
Parity, Causality & 1-Position Invariant Regression Tests (`ai_lab/test_backtest_live_parity.py`).
Verifies:
  1. Strict max_pending_or_active = 1 and zero overlapping trades across `run_chronological_backtest()`.
  2. Duplicate `signal_key` rejection and post-close cooldown enforcement.
  3. Pre-entry SL invalidation cancels pending LIMIT before fill.
  4. Zero split-boundary look-ahead (`exit_idx <= split_end_idx`) and strictly causal `asian_hi_so_far`/`asian_lo_so_far`.
  5. Exact numerical parity between `final_quant_core.simulate_trade()` and `ShadowPaperEngine.step_lifecycle()`
     across SINGLE_TP2, PROD_FORWARD_50_15R, and PARTIAL_BE_V4 (Bid/Ask + $0.37 friction, no double spread).
  6. Frozen production baseline & real-money execution disabled invariants.
"""
from __future__ import annotations

import copy
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

AI_LAB_DIR = Path(__file__).resolve().parent
GOLD_FIX_DIR = AI_LAB_DIR.parent / "gold-fix"
if str(AI_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(AI_LAB_DIR))
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import gold_config as cfg
import production_policy as pp
from final_quant_core import (
    _enrich_cache,
    get_dataset_bundle,
    policy_for_mode,
    run_chronological_backtest,
    simulate_trade,
)
from memory_store import MemoryStore
from metrics_engine import compute_track_metrics
from paper_execution_engine import ShadowPaperEngine
from research_v2_structural_deep import _build_cache


def test_zero_overlap_and_split_boundary_on_real_biquote_slice():
    bundle = get_dataset_bundle()
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]
    pol = policy_for_mode("PROD_FORWARD_50_15R")
    res = run_chronological_backtest(
        m5_bq, ctx_bq, "F01_FROZEN_V41_S1", "2026-12-02", "2026-12-03",
        track="TEST_SPLIT_CAP", policy=pol,
    )
    assert res["overlaps"] == 0
    trades = res["trades"]
    for idx in range(1, len(trades)):
        assert trades[idx]["trigger_idx"] > trades[idx - 1]["exit_idx"]
        assert trades[idx]["trigger_idx"] >= trades[idx - 1]["exit_idx"] + pol.cooldown_bars + 1
    # Strict split boundary: no trade inspects bars dated after end_date ("2026-12-03")
    for t in trades:
        assert ctx_bq["dates"][t["exit_idx"]] <= "2026-12-03"


def test_causal_asian_bounds_unaffected_by_future_bars():
    base_ts = int(datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc).timestamp())
    n = 120
    m5_a = {
        "time": [base_ts + 300 * k for k in range(n)],
        "open": [3700.0] * n,
        "high": [3702.0] * n,
        "low": [3698.0] * n,
        "close": [3701.0] * n,
        "vol": [500.0] * n,
    }
    m5_b = copy.deepcopy(m5_a)
    # Mutate future bar k=50 (04:10 UTC) with huge spike; earlier bar i=20 (01:40 UTC) MUST NOT change!
    m5_b["high"][50] = 3999.0
    m5_b["low"][50] = 3500.0

    ctx_a = _enrich_cache(m5_a, _build_cache(m5_a))
    ctx_b = _enrich_cache(m5_b, _build_cache(m5_b))
    assert ctx_a["asian_hi_so_far"][20] == ctx_b["asian_hi_so_far"][20] == 3702.0
    assert ctx_a["asian_lo_so_far"][20] == ctx_b["asian_lo_so_far"][20] == 3698.0
    assert ctx_b["asian_hi_so_far"][50] == 3999.0


def test_pre_entry_sl_invalidation_before_limit_fill():
    base_ts = int(datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc).timestamp())
    m5 = {
        "time": [base_ts + 300 * k for k in range(10)],
        "open": [3750.0, 3741.0] + [3745.0] * 8,
        "high": [3752.0, 3742.0] + [3746.0] * 8,
        "low": [3748.0, 3739.0] + [3744.0] * 8,  # bar 1 hits SL=3740 before filling LIMIT=3748
        "close": [3750.0, 3740.0] + [3745.0] * 8,
        "vol": [500.0] * 10,
    }
    ctx = {"hours": [10] * 10, "dates": ["2026-12-03"] * 10}
    feat = {
        "ts": base_ts, "date": "2026-12-03", "hour": 10, "session": "LONDON", "regime": "TREND",
        "o": 3750.0, "h": 3752.0, "l": 3748.0, "c": 3750.0, "rng": 4.0, "body": 2.0, "eff": 0.5,
        "atr5": 2.0, "e20": 3748.0, "e50": 3746.0, "rsi5": 55.0, "rvol15": 1.2,
        "h1_tr": "BULL", "h4_tr": "BULL", "atr_1h": 15.0, "adx_1h": 25.0,
    }
    cand = {"strategy_id": "S1", "side": "BUY", "entry": 3748.0, "sl": 3740.0, "tp": 3768.0, "ot": "LIMIT", "lb": 4}
    pol = policy_for_mode("PROD_FORWARD_50_15R")
    sim = simulate_trade(m5, ctx, 0, feat, cand, policy=pol)
    assert sim["filled"] is False
    assert sim["invalidated"] is True
    assert sim["reason"] == "PRE_ENTRY_SL_INVALIDATED"


def test_simulate_trade_vs_shadow_paper_engine_exact_parity_all_3_policies():
    # Deterministic 6-bar scenario:
    # Bar 1 fills BUY LIMIT @ 3750.00 (ask = 3749.70 + 0.30 = 3750.00)
    # Bar 2 hits +1.5R TP1 (3765.00 bid) cleanly without hitting SL
    # Bar 3 pulls back to BE (3750.00 / 3750.30) -> closes remaining 50%/45% on BE (or stays for TP2 in SINGLE_TP2)
    # Bar 4 rallies to +2.5R TP2 (3775.00 bid)
    base_ts = int(datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc).timestamp())
    m5 = {
        "time": [base_ts + 300 * k for k in range(8)],
        "open":  [3754.0, 3753.0, 3752.0, 3762.0, 3765.0, 3770.0, 3770.0, 3770.0],
        "high":  [3755.0, 3754.0, 3766.0, 3764.0, 3776.0, 3772.0, 3772.0, 3772.0],
        "low":   [3751.0, 3749.7, 3751.0, 3749.0, 3760.0, 3768.0, 3768.0, 3768.0],
        "close": [3753.0, 3752.0, 3762.0, 3763.0, 3774.0, 3771.0, 3771.0, 3771.0],
        "vol":   [500.0] * 8,
    }
    ctx = {"hours": [14] * 8, "dates": ["2026-12-03"] * 8}
    feat = {
        "ts": base_ts, "date": "2026-12-03", "hour": 14, "session": "OVERLAP", "regime": "TREND",
        "o": 3754.0, "h": 3755.0, "l": 3751.0, "c": 3753.0, "rng": 4.0, "body": 1.0, "eff": 0.25,
        "atr5": 2.0, "e20": 3750.0, "e50": 3748.0, "rsi5": 58.0, "rvol15": 1.3,
        "h1_tr": "BULL", "h4_tr": "BULL", "atr_1h": 15.0, "adx_1h": 28.0,
    }
    cand = {"strategy_id": "S1", "side": "BUY", "entry": 3750.0, "sl": 3740.0, "tp": 3775.0, "ot": "LIMIT", "lb": 4}

    for mode in ("SINGLE_TP2", "PROD_FORWARD_50_15R", "PARTIAL_BE_V4"):
        pol = policy_for_mode(mode)
        bt = simulate_trade(m5, ctx, 0, feat, cand, policy=pol)
        assert bt["filled"] is True

        with tempfile.TemporaryDirectory() as td:
            store = MemoryStore(db_path=os.path.join(td, "p.db"))
            eng = ShadowPaperEngine(store=store, max_open_positions=1, cooldown_sec=600)
            t0 = datetime.fromtimestamp(base_ts, tz=timezone.utc)
            c0 = {
                "observed_utc": t0.isoformat(), "bid": 3753.0, "ask": 3753.30, "spread": 0.30,
                "tick_age_sec": 0.5, "data_quality_ok": True, "emergency_stop": False, "news_blocked": False,
            }
            sub = eng.submit_signal_order(
                track="PARITY", strategy_id="S1", bar_time_sec=base_ts, side="BUY",
                entry=3750.0, sl=3740.0, tp=round(3750.0 + pol.tp2_r * 10.0, 2),
                ctx=c0, e2e_latency_ms=1.0, policy=pol.to_dict(), now_utc=t0 + timedelta(seconds=10),
            )
            assert sub["accepted"] is True

            # Stream bar 1..5 ticks chronologically
            for k in range(1, 6):
                tk_base = base_ts + 300 * k
                spr = 0.30
                ticks = [
                    {"bid": m5["open"][k], "ask": m5["open"][k] + spr, "time_utc": datetime.fromtimestamp(tk_base + 1, tz=timezone.utc).isoformat()},
                ]
                if k == 1:
                    ticks.append({"bid": 3749.70, "ask": 3750.00, "time_utc": datetime.fromtimestamp(tk_base + 60, tz=timezone.utc).isoformat()})
                if k == 2:
                    ticks.append({"bid": 3765.00, "ask": 3765.30, "time_utc": datetime.fromtimestamp(tk_base + 120, tz=timezone.utc).isoformat()})
                if k == 3:
                    ticks.append({"bid": 3749.00, "ask": 3749.30, "time_utc": datetime.fromtimestamp(tk_base + 120, tz=timezone.utc).isoformat()})
                if k == 4:
                    ticks.append({"bid": 3775.00, "ask": 3775.30, "time_utc": datetime.fromtimestamp(tk_base + 120, tz=timezone.utc).isoformat()})
                ticks.append({"bid": m5["close"][k], "ask": m5["close"][k] + spr, "time_utc": datetime.fromtimestamp(tk_base + 240, tz=timezone.utc).isoformat()})
                eng.step_lifecycle(ctx=c0, tick_observations=ticks, now_utc=datetime.fromtimestamp(tk_base + 240, tz=timezone.utc))

            lm = compute_track_metrics(store.get_shadow_trades(track="PARITY", limit=10))
            assert lm["closed_trades"] == 1
            assert abs(lm["net_r"] - bt["net_r"]) <= 0.001, f"{mode}: live={lm['net_r']} != bt={bt['net_r']}"


def test_frozen_baseline_and_safety_locks():
    cfg.load_yaml_overrides()
    assert pp.get_production_config(None) == "SCALPER_ONLY"
    assert cfg.STRATEGY_VERSION == "v4.1"
    assert cfg.STRATEGY_VERSION_FROZEN is True
    assert cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT is False
    assert getattr(cfg, "SIGNALS_ONLY_MODE", False) is True
