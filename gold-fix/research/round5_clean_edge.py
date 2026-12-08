#!/usr/bin/env python3
"""
Round 5 Deep Structural Check:
Verify clean cooldown, quarterly stability (Q1-Q4), Runner vs Fixed 1.5R/1.8R, and 1-bar feed-lag stress test.
Zero overfit: testing simple, clean institutional rules.
"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt

mkt = bt.prepare_market()

SYM_ALL = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M5_FAST_SELL", "M5_FAST_BUY"]
SYM_NO_STAIR_BUY = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M5_FAST_SELL", "M5_FAST_BUY"]
SYM_FAST_ONLY = ["M5_FAST_SELL", "M5_FAST_BUY", "M15_DISP_SELL", "M15_DISP_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"]

base = {
    "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2,
    "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5,
    "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65,
    "be_r": None, "fixed_tp_r": 1.5,
}

exps = [
    ("E1: SYM_NO_STAIR_BUY + Fix1.5R (cd=6)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=6)),
    ("E2: SYM_NO_STAIR_BUY + Fix1.5R (cd=12)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12)),
    ("E3: SYM_NO_STAIR_BUY + Fix1.5R (cd=18)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=18)),
    ("E4: E2 + 1-bar FeedLag Stress Test", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, candle_delay_bars=1)),
    ("E5: E2 + Runner (60% @1.5R BE, 40% @2.5R)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, fixed_tp_r=None, tp1_r=1.5, tp2_r=2.5, partial_tp1=0.6, move_be_on_tp1=True)),
    ("E6: E5 + 1-bar FeedLag Stress Test", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, fixed_tp_r=None, tp1_r=1.5, tp2_r=2.5, partial_tp1=0.6, move_be_on_tp1=True, candle_delay_bars=1)),
    ("E7: PureSym(SYM_FAST_ONLY) + Runner (cd=12)", dict(base, triggers=SYM_FAST_ONLY, cooldown_bars=12, fixed_tp_r=None, tp1_r=1.5, tp2_r=2.5, partial_tp1=0.6, move_be_on_tp1=True)),
    ("E8: SYM_ALL + Fix1.5R + CD=12", dict(base, triggers=SYM_ALL, cooldown_bars=12)),
    ("E9: SYM_NO_STAIR_BUY + RVOL>=1.1 + Fix1.5R (cd=12)", dict(base, triggers=SYM_NO_STAIR_BUY, min_rvol_15m=1.1, cooldown_bars=12)),
    ("E10: SYM_NO_STAIR_BUY + Ret40 + CB2 + Fix1.5R (cd=12)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, max_day_losses=2)),
    ("E11: SYM_NO_STAIR_BUY + Fix1.6R (cd=12)", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, fixed_tp_r=1.6)),
    ("E12: E11 + 1-bar FeedLag Stress Test", dict(base, triggers=SYM_NO_STAIR_BUY, cooldown_bars=12, fixed_tp_r=1.6, candle_delay_bars=1)),
]

print("\n=== ROUND 5 CLEAN STABILITY MATRIX ===")
saved = {}
for name, c in exps:
    tr = bt.run_strategy(mkt, c)
    a, h1, h2 = bt.summarize_variant(name, tr)
    saved[name] = tr

# Print quarterly breakdown for best candidate
for key in ("E2: SYM_NO_STAIR_BUY + Fix1.5R (cd=12)", "E5: E2 + Runner (60% @1.5R BE, 40% @2.5R)"):
    tr = saved[key]
    print(f"\n--- Quarterly & Side Breakdown for {key} ---")
    n_t = len(tr)
    q_size = max(1, n_t // 4)
    for q in range(4):
        sub = tr[q * q_size:(q + 1) * q_size] if q < 3 else tr[q * q_size:]
        m = bt.calc_metrics(sub)
        print(f"  Q{q+1}: N={m['n']:3d} Win={m['win_pct']:4.1f}% PF={m['pf']:4.2f} TotR={m['total_r']:+6.2f}R DD={m['max_dd_r']:4.2f}R")
    for s in ("BUY", "SELL"):
        sub = [t for t in tr if t["side"] == s]
        m = bt.calc_metrics(sub)
        print(f"  Side {s}: N={m['n']:3d} Win={m['win_pct']:4.1f}% PF={m['pf']:4.2f} TotR={m['total_r']:+6.2f}R")
