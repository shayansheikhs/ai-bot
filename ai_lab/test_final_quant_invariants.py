"""
Behavioral & Quantitative Invariant Tests (`ai_lab/test_final_quant_invariants.py`):
Verifies:
  1. SL distance is NEVER widened by E4 entry optimization or PARTIAL_BE management.
  2. Conservative intrabar collision strictly evaluates SL BEFORE TP on the same bar.
  3. PARTIAL_BE breakeven move triggers strictly for subsequent bars (no lookahead on trigger bar).
"""
from __future__ import annotations

from final_entry_optimization import _build_entry_variant
from final_quant_core import simulate_trade


def _dummy_ctx(n: int) -> dict:
    return {
        "hours": [14] * n,
        "dates": ["2026-11-18"] * n,
    }


def _dummy_feat(close: float = 3805.0) -> dict:
    return {
        "ts": 1795000000,
        "date": "2026-11-18",
        "hour": 14,
        "session": "OVERLAP",
        "regime": "TREND",
        "o": 3800.0,
        "h": 3806.0,
        "l": 3799.5,
        "c": close,
        "rng": 6.5,
        "body": 5.0,
        "eff": 5.0 / 6.5,
        "atr5": 2.0,
        "e20": 3802.0,
        "e50": 3800.0,
        "rsi5": 58.0,
        "rvol15": 1.3,
        "h1_tr": "BULL",
        "h4_tr": "BULL",
        "atr_1h": 14.0,
        "adx_1h": 28.0,
    }


def test_entry_variants_never_widen_structural_sl():
    feat = _dummy_feat()
    cand = {"strategy_id": "S1", "side": "BUY", "entry": 3803.0, "sl": 3795.0, "tp": 3823.0, "ot": "LIMIT", "lb": 4}
    for em in ("E1_EXISTING_LIMIT", "E4_VOL_ADJUSTED_RETEST", "E2_CONFIRMED_MARKET", "E5_STRUCTURAL_PULLBACK", "E3_BREAKOUT_CONTINUATION", "E6_EARLY_MOMENTUM"):
        v = _build_entry_variant(em, feat, cand)
        assert float(v["sl"]) == 3795.0, f"{em} modified structural SL"


def test_sl_before_tp_conservative_collision():
    # Single bar touches BOTH SL (3794) and TP (3825) -> MUST resolve as SL_HIT (-1.0 - cost_r)
    m5 = {
        "time": [1795000000 + 300 * k for k in range(25)],
        "open": [3805.0] * 25,
        "high": [3806.0, 3826.0] + [3806.0] * 23,
        "low": [3804.0, 3794.0] + [3804.0] * 23,
        "close": [3805.0] * 25,
        "vol": [1000.0] * 25,
    }
    feat = _dummy_feat()
    cand = {"strategy_id": "S1", "side": "BUY", "entry": 3805.0, "sl": 3795.0, "tp": 3825.0, "ot": "MARKET", "lb": 1}
    sim = simulate_trade(m5, _dummy_ctx(25), 0, feat, cand, tp_mode="PARTIAL_BE")
    assert sim["filled"] is True
    assert sim["status"] == "SL_HIT"
    assert sim["net_r"] < -1.0


def test_partial_be_locks_profit_without_lookahead():
    # Bar 1 fills at 3805 and hits TP1 (3815 = +1.0R) without hitting SL (3795);
    # Bar 2 reverses down to BE stop (3805.30) -> closes positively on TP1 + BE remainder minus cost.
    m5 = {
        "time": [1795000000 + 300 * k for k in range(25)],
        "open": [3805.0] * 25,
        "high": [3805.5, 3816.0, 3807.0] + [3806.0] * 22,
        "low": [3804.5, 3804.0, 3790.0] + [3805.0] * 22,
        "close": [3805.0] * 25,
        "vol": [1000.0] * 25,
    }
    feat = _dummy_feat()
    cand = {"strategy_id": "S1", "side": "BUY", "entry": 3805.0, "sl": 3795.0, "tp": 3827.0, "ot": "MARKET", "lb": 1}
    sim = simulate_trade(m5, _dummy_ctx(25), 0, feat, cand, tp_mode="PARTIAL_BE", tp1_r=1.0, tp1_pct=0.55, tp2_r=2.2)
    assert sim["filled"] is True
    assert sim["exit_idx"] == 2
    assert sim["net_r"] > 0.40  # 0.55R + remainder BE (~0.013R) - ~0.067R cost
