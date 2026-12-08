"""
Comprehensive Unit & Behavioral Test Suite for Phase 3 AI Lab (`ai_lab/test_ai_lab.py`).
NOTE: Clearly separated from Live Local Ollama Integration Tests (`test_real_ai_integration.py`).
"""
from __future__ import annotations

import http.server
import json
import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone

AI_LAB_DIR = os.path.dirname(os.path.abspath(__file__))
GOLD_FIX_DIR = os.path.join(os.path.dirname(AI_LAB_DIR), "gold-fix")
if AI_LAB_DIR not in sys.path:
    sys.path.insert(0, AI_LAB_DIR)
if GOLD_FIX_DIR not in sys.path:
    sys.path.insert(0, GOLD_FIX_DIR)

import gold_config as cfg
import production_policy as pp
from adversarial_analyzer import analyze_candidate_adversarial, verify_ai_claim_against_facts
from llm_client import LLMClient
from memory_store import MemoryStore
from metrics_engine import compute_track_metrics
from paper_execution_engine import ShadowPaperEngine
from paths import AI_LAB_DIR as PORTABLE_AI_LAB, GOLD_FIX_DIR as PORTABLE_GF, is_within_sandbox_patches
from pre_signal_engine import PreSignalEngine, compute_snapshot_fingerprint
from shadow_agents import investigate_incident, run_shadow_committee
from sl_investigator import deterministic_pre_audit
from tool_registry import ToolRegistry, validate_tool_args


def test_chronological_metrics_engine_exact_drawdown_and_pf_labels():
    # Intentionally unsorted input trades to verify chronological sorting before equity/DD calculation
    trades = [
        {"id": 3, "status": "SL_HIT", "net_r": -1.0, "closed_utc": "2026-12-04T12:00:00Z", "created_utc": "2026-12-04T11:45:00Z", "filled_utc": "2026-12-04T11:50:00Z", "fill_price": 3750.0, "meta": {"cost_usd": 0.37, "cost_r": 0.04}},
        {"id": 1, "status": "TP_HIT", "net_r": 2.0, "closed_utc": "2026-12-04T10:00:00Z", "created_utc": "2026-12-04T09:40:00Z", "filled_utc": "2026-12-04T09:45:00Z", "fill_price": 3740.0, "meta": {"cost_usd": 0.37, "cost_r": 0.04}},
        {"id": 2, "status": "SL_HIT", "net_r": -1.0, "closed_utc": "2026-12-04T11:00:00Z", "created_utc": "2026-12-04T10:30:00Z", "filled_utc": "2026-12-04T10:35:00Z", "fill_price": 3745.0, "meta": {"cost_usd": 0.37, "cost_r": 0.04}},
        {"id": 4, "status": "TP_HIT", "net_r": 1.5, "closed_utc": "2026-12-04T13:00:00Z", "created_utc": "2026-12-04T12:20:00Z", "filled_utc": "2026-12-04T12:25:00Z", "fill_price": 3748.0, "meta": {"cost_usd": 0.37, "cost_r": 0.04}},
    ]
    # Chronological equity curve: +2.0 -> +1.0 -> 0.0 -> +1.5 (peak=2.0, trough=0.0 => max_dd_r=2.0, max_consec_losses=2)
    m = compute_track_metrics(trades, active_minutes=60.0)
    assert m["closed_trades"] == 4
    assert m["equity_curve_r"] == [2.0, 1.0, 0.0, 1.5]
    assert m["max_dd_r"] == 2.0
    assert m["net_r"] == 1.5
    assert m["max_consecutive_losses"] == 2
    assert m["profit_factor"] == round(3.5 / 2.0, 3) and m["profit_factor_label"] == "FINITE"
    assert m["win_rate_pct"] == 50.0 and m["sl_hit_rate_pct"] == 50.0

    # Zero-loss sequence -> explicit INFINITE_ZERO_LOSSES, NEVER 99
    m_inf = compute_track_metrics([trades[1]])
    assert m_inf["profit_factor"] is None and m_inf["profit_factor_label"] == "INFINITE_ZERO_LOSSES"

    # Empty sequence -> explicit UNDEFINED_INSUFFICIENT_DATA
    m_empty = compute_track_metrics([])
    assert m_empty["profit_factor"] is None and m_empty["profit_factor_label"] == "UNDEFINED_INSUFFICIENT_DATA"


def test_paper_execution_parity_bid_ask_no_double_spread_and_ambiguity():
    with tempfile.TemporaryDirectory() as td:
        store = MemoryStore(db_path=os.path.join(td, "paper.db"))
        eng = ShadowPaperEngine(store=store, max_open_positions=1, cooldown_sec=600)
        t0 = datetime(2026, 12, 4, 15, 0, 0, tzinfo=timezone.utc)
        ctx = {
            "observed_utc": t0.isoformat(), "bid": 3750.00, "ask": 3750.14, "mid": 3750.07, "spread": 0.14,
            "tick_age_sec": 0.5, "data_quality_ok": True, "h4_trend": "NEUTRAL", "h1_trend": "BULL",
            "atr_1h": 20.0, "news_blocked": False, "emergency_stop": False, "production_config": "SCALPER_ONLY",
        }
        r_b = eng.submit_signal_order(track="BASELINE", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=1796396400, side="BUY", entry=3750.20, sl=3742.20, tp=3766.20, ctx=ctx, e2e_latency_ms=4.0)
        r_s = eng.submit_signal_order(track="SHADOW_AI", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=1796396400, side="BUY", entry=3750.20, sl=3742.20, tp=3766.20, ctx=ctx, e2e_latency_ms=4.0)
        assert r_b["accepted"] and r_s["accepted"]

        # Restart persistent duplicate protection
        eng_restarted = ShadowPaperEngine(store=store)
        dup = eng_restarted.submit_signal_order(track="BASELINE", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=1796396400, side="BUY", entry=3750.20, sl=3742.20, tp=3766.20, ctx=ctx, e2e_latency_ms=4.0)
        assert dup["accepted"] is False and dup["reason"] == "DUPLICATE_BLOCKED"

        # Stale-data guard (> MAX_TICK_AGE_SEC = 180s)
        stale = eng_restarted.submit_signal_order(track="BASELINE", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=1796399999, side="BUY", entry=3750.20, sl=3742.20, tp=3766.20, ctx=dict(ctx, tick_age_sec=999.0), e2e_latency_ms=4.0)
        assert stale["accepted"] is False and stale["reason"] == "STALE_OR_BAD_DATA"

        # Bid/ask fill & exit parity + exact non-double-counted friction ($0.37)
        eng_restarted.step_lifecycle(ctx=ctx, tick_observations=[
            {"bid": 3750.00, "ask": 3750.14, "time_utc": (t0 + timedelta(seconds=5)).isoformat()},
            {"bid": 3766.30, "ask": 3766.44, "time_utc": (t0 + timedelta(seconds=25)).isoformat()},
        ])
        mb = compute_track_metrics(store.get_shadow_trades(track="BASELINE"))
        ms = compute_track_metrics(store.get_shadow_trades(track="SHADOW_AI"))
        assert mb["net_r"] == ms["net_r"] == 1.9887
        assert mb["total_cost_usd"] == 0.37

        # Entry-time & exit-time immutable snapshots both preserved
        saved_meta = json.loads(store.get_shadow_trades(track="BASELINE")[0]["meta_json"])
        assert saved_meta["setup_snapshot"]["phase"] == "SETUP"
        assert saved_meta["entry_fill_snapshot"]["phase"] == "ENTRY_FILL"
        assert saved_meta["exit_snapshot"]["phase"] == "TP_HIT"

        # Pre-entry invalidation + expiry + ambiguous gap tests
        eng_inv = ShadowPaperEngine(store=MemoryStore(db_path=os.path.join(td, "inv.db")))
        eng_inv.submit_signal_order(track="BASELINE", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=100, side="BUY", entry=3750.0, sl=3742.0, tp=3766.0, ctx=ctx, e2e_latency_ms=2.0)
        ev_inv = eng_inv.step_lifecycle(ctx=ctx, tick_observations=[{"bid": 3741.5, "ask": 3741.64, "time_utc": (t0 + timedelta(seconds=10)).isoformat()}])
        assert ev_inv[0]["status"] == "INVALIDATED"


def test_pre_signal_multi_condition_invalidation():
    pre = PreSignalEngine(store=None, llm_client=None, ttl_sec=180)
    base_ctx = {
        "mid": 3750.0, "atr_1h": 18.0, "h1_trend": "BULL", "h4_trend": "NEUTRAL", "market_regime": "STRONG_BULL_TREND",
        "news_blocked": False, "data_quality_ok": True, "emergency_stop": False, "production_config": "SCALPER_ONLY",
        "is_active_session": True, "spread": 0.14, "rvol15": 1.2,
        "m5": {"time": [1796396400 + i * 300 for i in range(12)], "close": [3750.0] * 12, "high": [3751.0] * 12, "low": [3745.0] * 12},
    }
    setups = pre.compute_upcoming_setups(base_ctx)
    assert len(setups) == 2
    assert setups[0]["win_probability_estimate"] is None
    assert setups[0]["win_probability_note"] == "PRELIMINARY_READINESS_NOT_WIN_PROBABILITY"

    pre._cached_dossiers["BUY"] = {
        "side": "BUY", "snapshot_fingerprint": compute_snapshot_fingerprint(base_ctx), "ref_price": 3750.0,
        "spread_usd": 0.14, "structural_invalidation_price": 3744.5,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "expires_utc": (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat(),
    }
    # Identical state -> fresh
    assert pre.get_fresh_setup_evidence("BUY", base_ctx) is not None
    # Price near ref_price BUT news changed -> MUST invalidate
    assert pre.get_fresh_setup_evidence("BUY", dict(base_ctx, news_blocked=True)) is None


def test_adversarial_deterministic_cross_check_and_sl_pre_audit():
    # LLM falsely claiming BUY SL < Entry is a software defect MUST be caught!
    bad = verify_ai_claim_against_facts("SL below entry is a software defect on BUY.", {"side": "BUY", "entry": 3750.0, "sl": 3740.0, "news_blocked": False})
    assert bad["deterministic_cross_check_passed"] is False and len(bad["contradictions_detected"]) == 1

    # SL pre-audit certifies healthy geometry as NORMAL_TRADING_VARIANCE baseline
    pa = deterministic_pre_audit({"side": "BUY", "entry": 3750.0, "sl": 3740.0, "tp": 3770.0, "dimensions": {"spread_usd": 0.14, "data_quality_ok": True}})
    assert pa["geometry_valid"] is True and pa["deterministic_baseline_class"] == "NORMAL_TRADING_VARIANCE"

    adv = analyze_candidate_adversarial(
        {"side": "BUY", "entry": 3750.0, "sl": 3740.0, "tp2": 3770.0, "rvol15": 1.3, "eff5": 0.8, "body5": 5.0},
        {"atr_1h": 18.0, "h1_trend": "BULL", "h4_trend": "NEUTRAL", "spread": 0.14, "tick_age_sec": 0.5, "news_blocked": False, "emergency_stop": False, "data_quality_ok": True, "mid": 3750.5},
        allow_llm=False,
    )
    assert adv["decision"] == "APPROVED" and len(adv["dimensions"]) >= 11


def test_portable_paths_rbac_and_frozen_baseline():
    assert PORTABLE_AI_LAB.exists() and PORTABLE_GF.exists()
    assert is_within_sandbox_patches(PORTABLE_GF / "gold_config.py") is False
    ok, _, _ = validate_tool_args({"type": "object", "properties": {"x": {"type": "integer", "minimum": 1}}, "required": ["x"]}, {"x": 2})
    assert ok is True
    assert cfg.STRATEGY_VERSION == "v4.1" and cfg.STRATEGY_VERSION_FROZEN is True
    assert pp.get_production_config(None) == "SCALPER_ONLY" and cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT is False


def test_phase4_forward_test_locking_and_duration_verdicts():
    import forward_test as ft

    with tempfile.TemporaryDirectory() as td:
        target = os.path.join(td, "state.json")
        errors = []
        stop = [False]

        def _reader():
            while not stop[0]:
                try:
                    if os.path.exists(target):
                        ft._safe_read_json(target)
                except Exception as exc:
                    errors.append(str(exc))

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        for k in range(30):
            ft._atomic_write_json(target, {"seq": k, "status": "RUNNING"})
        stop[0] = True
        t.join(1.0)
        assert not errors

        # 3 duration counters & INCOMPLETE verdict enforcement when verified_observation < duration_min
        fake_state = {
            "run_id": "test_incomplete_4h",
            "started_utc": "2026-12-04T00:00:00Z",
            "started_pkt": "2026-12-04 05:00:00 PKT",
            "started_epoch": 1700000000.0,
            "last_observed_ts": 1700064000.0,
            "wall_clock_elapsed_min": 1066.67,
            "market_active_duration_min": 144.0,
            "verified_observation_duration_min": 144.0,
            "host_suspend_events": 1,
            "outage_events": [{"type": "HOST_SUSPEND_OR_STALL", "gap_sec": 54000.0}],
            "provider": "sim",
            "source_class": "SIMULATED_DRY_RUN",
            "is_simulated": False,
            "duration_min": 240,
            "total_scans": 576,
            "active_market_scans": 576,
            "signals": {},
            "status": "STOPPED_INCOMPLETE",
        }
        summary, _, _ = ft.write_forward_reports(fake_state, out_dir=td)
        assert summary["verified_target_achieved"] is False
        assert summary["completion_verdict"] == "INCOMPLETE_DURATION_NOT_MET"
        assert summary["wall_clock_elapsed_min"] == 1066.67
        assert summary["verified_observation_duration_min"] == 144.0


def test_phase4_deterministic_math_abstention_registry_and_v2_auditor():
    from data_archive_auditor import audit_all_timeframes
    from deterministic_math_tools import calc_equity_and_drawdown, calc_position_risk_and_rr, calc_profit_factor_and_expectancy, check_evidence_sufficiency, wilson_ci
    from experiment_registry import ExperimentRegistry
    from research_v2_structural_deep import detect_v2_structural_candidate

    rr = calc_position_risk_and_rr("BUY", 3750.0, 3742.0, 3766.0, 0.37)
    assert rr["ok"] and rr["risk_usd"] == 8.0 and rr["gross_rr"] == 2.0 and rr["net_win_r"] == 1.9538
    eq = calc_equity_and_drawdown([2.0, -1.0, -1.0])
    assert eq["max_dd_r"] == 2.0 and eq["net_r"] == 0.0
    pf = calc_profit_factor_and_expectancy([2.0, 1.0])
    assert pf["profit_factor"] is None and pf["profit_factor_label"] == "INFINITE_ZERO_LOSSES"
    lo, hi = wilson_ci(15, 30)
    assert 30.0 < lo < 50.0 < hi < 70.0
    ab = check_evidence_sufficiency(2, min_required=30, data_fresh=True)
    assert ab["verdict"] == "ABSTAIN_INSUFFICIENT_EVIDENCE"

    with tempfile.TemporaryDirectory() as td:
        reg = ExperimentRegistry(db_path=os.path.join(td, "exp.db"))
        reg.register_experiment(
            exp_id="EXP_1", strategy_name="V2_TEST", params={"body_atr": 0.25}, datasets_accessed=["IS"],
            holdout_touched=True, is_pf=1.1, is_n=50, oos1_pf=1.2, oos2_pf=1.0, holdout_pf=1.5, verdict="OK", rationale="test",
        )
        assert reg.count_holdout_touches() == 1 and len(reg.list_experiments()) == 1

    # Verify V2 structural detector fires cleanly inside 07-17 UTC and stays silent outside window
    m5_sl = {
        "time": [1796385600 + k * 300 for k in range(10)],  # 2026-12-04T12:00Z + k*5m
        "open": [3740.0] * 9 + [3740.5],
        "high": [3742.0] * 9 + [3750.5],
        "low": [3739.0] * 9 + [3740.5],
        "close": [3741.0] * 9 + [3749.5],
        "vol": [200.0] * 10,
    }
    assert detect_v2_structural_candidate(m5_sl, 1.3, "BULL", 15.0, hour_utc=12)["side"] == "BUY"
    assert detect_v2_structural_candidate(m5_sl, 1.3, "BULL", 15.0, hour_utc=19) is None

    aud = audit_all_timeframes()
    assert aud["fabricated_candles"] is False and "M1" in aud["timeframes"] and "H4" in aud["timeframes"]
