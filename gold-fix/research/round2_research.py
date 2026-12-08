#!/usr/bin/env python3
"""
Round 2 & 3 Systematic Quantitative Research on 18-Month Dukascopy XAUUSD Data
Tests single-factor ablations and symmetric institutional rule combinations across H1 (IS) & H2 (OOS).
"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt

mkt = bt.prepare_market()

# Base M15 Structured Continuation (Symmetric BUY + SELL)
SYM_M15 = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"]
SYM_M15_NO_DYN = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"]
SYM_M5_DISP = ["M5_FAST_SELL", "M5_FAST_BUY"]
SYM_ALL_GOOD = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M5_FAST_SELL", "M5_FAST_BUY"]

def run_list(title, experiments):
    print(f"\n=== {title} ===")
    rows = []
    for name, cfg in experiments:
        tr = bt.run_strategy(mkt, cfg)
        a, h1, h2 = bt.summarize_variant(name, tr)
        rows.append((name, a, h1, h2, tr))
    return rows

# Round 2A: Individual Trigger Quality (each trigger standalone with Symmetric 4H + SwingReject SL)
r2a = [
    ("T1: M15_DISP (Sym BUY/SELL)", {"triggers": ["M15_DISP_SELL", "M15_DISP_BUY"], "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T2: STAIR_STEP (Sym BUY/SELL)", {"triggers": ["STAIR_STEP_SELL", "STAIR_STEP_BUY"], "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T3: DYNAMIC_BREAK (Sym BUY/SELL)", {"triggers": ["DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"], "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T4: M5_FAST (Sym, Market)", {"triggers": ["M5_FAST_SELL", "M5_FAST_BUY"], "require_trend_4h": True, "scale_body_atr": True, "sl_mode": "swing_reject", "min_sl_atr": 0.70, "max_sl_atr": 1.60, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T5: M5_FAST (Sym, Retrace 40%)", {"triggers": ["M5_FAST_SELL", "M5_FAST_BUY"], "require_trend_4h": True, "scale_body_atr": True, "sl_mode": "swing_reject", "min_sl_atr": 0.70, "max_sl_atr": 1.60, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 4, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T6: M15_DISP (Sym, Retrace 40%)", {"triggers": ["M15_DISP_SELL", "M15_DISP_BUY"], "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 6, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("T7: DYNAMIC_BREAK (Retrace 35%)", {"triggers": ["DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"], "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "entry_mode": "retrace", "retrace_pct": 0.35, "limit_bars": 6, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
]
run_list("ROUND 2A: PER-TRIGGER STANDALONE ACCURACY (SYMMETRIC 4H)", r2a)

# Round 2B: Single-factor ablation on SYM_M15 + Retrace vs Market
base_sym = {"triggers": SYM_M15, "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "scale_body_atr": True, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}
r2b = [
    ("B0: SYM_M15 Base (Market)", dict(base_sym)),
    ("B1: + Retrace 40% (6 bars)", dict(base_sym, entry_mode="retrace", retrace_pct=0.40, limit_bars=6)),
    ("B2: + Retrace 30% (4 bars)", dict(base_sym, entry_mode="retrace", retrace_pct=0.30, limit_bars=4)),
    ("B3: + RVOL >= 1.2", dict(base_sym, min_rvol_15m=1.2)),
    ("B4: + 1H EMA50 aligned", dict(base_sym, require_1h_ema=True)),
    ("B5: + ADX >= 20", dict(base_sym, min_adx_1h=20.0)),
    ("B6: + ADX >= 25", dict(base_sym, min_adx_1h=25.0)),
    ("B7: + CVD aligned", dict(base_sym, require_cvd=True)),
    ("B8: + Century $8 buffer", dict(base_sym, century_buffer=8.0)),
    ("B9: + Max 2 losses/day CB", dict(base_sym, max_day_losses=2)),
    ("B10: + Sessions NY_AM+NY_PM+ASIAN", dict(base_sym, allowed_sessions=("ASIAN", "NY_AM", "NY_PM"))),
    ("B11: + No LONDON_CLOSE", dict(base_sym, allowed_sessions=("ASIAN", "LONDON", "NY_AM", "NY_PM", "NY_LUNCH", "OFF"))),
    ("B12: + Sessions ASIAN+NY_AM+NY_PM+LDN", dict(base_sym, allowed_sessions=("ASIAN", "LONDON", "NY_AM", "NY_PM"))),
]
run_list("ROUND 2B: SINGLE-FACTOR ABLATIONS ON SYM_M15", r2b)

# Round 2C: Combined winners & Exit R:R optimization + 1-bar feed-delay robustness check
r2c = [
    ("C1: SYM_M15+M5 Retrace40 + RVOL1.2", {"triggers": SYM_ALL_GOOD, "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5, "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("C2: C1 + ADX20 + 1H_EMA", {"triggers": SYM_ALL_GOOD, "require_trend_4h": True, "require_1h_ema": True, "min_adx_1h": 20.0, "scale_body_atr": True, "min_rvol_15m": 1.2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5, "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("C3: SYM_M15 Retrace40 + RVOL1.2 + ADX20", {"triggers": SYM_M15, "require_trend_4h": True, "min_adx_1h": 20.0, "scale_body_atr": True, "min_rvol_15m": 1.2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 6, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5}),
    ("C4: C3 + TP(2.0/3.5) Trail(2->1)", {"triggers": SYM_M15, "require_trend_4h": True, "min_adx_1h": 20.0, "scale_body_atr": True, "min_rvol_15m": 1.2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 6, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.2, "tp1_r": 2.0, "tp2_r": 3.5, "trail_trig_r": 2.0, "trail_lock_r": 1.0}),
    ("C5: C3 + NY_AM/PM+ASIAN + CB2", {"triggers": SYM_M15, "allowed_sessions": ("ASIAN", "NY_AM", "NY_PM"), "require_trend_4h": True, "min_adx_1h": 20.0, "scale_body_atr": True, "min_rvol_15m": 1.2, "max_day_losses": 2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 6, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80, "be_r": 1.0, "tp1_r": 1.8, "tp2_r": 3.0}),
    ("C6: C1 + TP(2.0/3.5) + CB2 + NoLC", {"triggers": SYM_ALL_GOOD, "allowed_sessions": ("ASIAN", "LONDON", "NY_AM", "NY_PM", "NY_LUNCH", "OFF"), "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2, "max_day_losses": 2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5, "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65, "be_r": 1.0, "tp1_r": 2.0, "tp2_r": 3.5}),
    ("C7: SYM_M15_NO_DYN Market + RVOL1.2+ADX20", {"triggers": SYM_M15_NO_DYN, "require_trend_4h": True, "min_adx_1h": 20.0, "scale_body_atr": True, "min_rvol_15m": 1.2, "sl_mode": "atr_fixed", "atr_sl_mult": 1.5, "be_r": 1.2, "tp1_r": 2.0, "tp2_r": 3.5}),
    ("C8: C1 + 1-bar Feed Lag Stress Test", {"triggers": SYM_ALL_GOOD, "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2, "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5, "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65, "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "candle_delay_bars": 1}),
]
run_list("ROUND 2C: COMBINED & ROBUSTNESS VARIANTS", r2c)
