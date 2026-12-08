#!/usr/bin/env python3
"""
Round 3 Quantitative Research: Optimizing C1 (Retrace Entry + RVOL>=1.2 + Symmetric 4H Trend)
Testing: Exit/BE/TP grid, Retrace %, Extension exhaustion guard, SL ATR bounds, Circuit Breaker,
and Trigger subsets across H1 (In-Sample) and H2 (Out-of-Sample).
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
SYM_M15 = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"]
SYM_M15_M5_NODYN = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "M5_FAST_SELL", "M5_FAST_BUY"]

base_c1 = {
    "triggers": SYM_ALL, "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2,
    "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5,
    "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65,
    "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
}

experiments = [
    ("01: C1 Baseline", dict(base_c1)),
    ("02: C1 + CB2 (max 2 losses/day)", dict(base_c1, max_day_losses=2)),
    ("03: C1 + Retrace 50% (MT)", dict(base_c1, retrace_pct=0.50, limit_bars=6)),
    ("04: C1 + Retrace 50% + CB2", dict(base_c1, retrace_pct=0.50, limit_bars=6, max_day_losses=2)),
    ("05: C1 + BE 1.5R", dict(base_c1, be_r=1.5)),
    ("06: C1 + BE OFF", dict(base_c1, be_r=None)),
    ("07: C1 + BE OFF + Retrace 50%", dict(base_c1, retrace_pct=0.50, limit_bars=6, be_r=None)),
    ("08: C1 + BE OFF + Fixed 1.5R TP", dict(base_c1, be_r=None, fixed_tp_r=1.5)),
    ("09: C1 + BE OFF + Fixed 2.0R TP", dict(base_c1, be_r=None, fixed_tp_r=2.0)),
    ("10: C1 + TP(1.8/3.0) + BE 1.2R", dict(base_c1, be_r=1.2, tp1_r=1.8, tp2_r=3.0)),
    ("11: C1 + TP(1.5/2.5) Partial 0.6 + BE_TP1", dict(base_c1, be_r=None, partial_tp1=0.6, move_be_on_tp1=True)),
    ("12: C1 + Wider SL (1.0 - 2.0 ATR)", dict(base_c1, min_sl_atr=1.0, max_sl_atr=2.0)),
    ("13: C1 + Wider SL + Retrace 50% + CB2", dict(base_c1, retrace_pct=0.50, limit_bars=6, min_sl_atr=1.0, max_sl_atr=2.0, max_day_losses=2)),
    ("14: SYM_M15 only (no M5) + Ret50 + CB2", dict(base_c1, triggers=SYM_M15, retrace_pct=0.50, limit_bars=6, max_day_losses=2)),
    ("15: SYM_M15 only + Ret40 + BE_OFF", dict(base_c1, triggers=SYM_M15, be_r=None, tp1_r=1.5, tp2_r=2.5)),
    ("16: SYM_M15 + M5_FAST (no Dyn) + Ret50 + CB2", dict(base_c1, triggers=SYM_M15_M5_NODYN, retrace_pct=0.50, limit_bars=6, max_day_losses=2)),
    ("17: Retrace 50% + CB2 + No LondonClose", dict(base_c1, retrace_pct=0.50, limit_bars=6, max_day_losses=2, allowed_sessions=("ASIAN", "LONDON", "NY_AM", "NY_PM", "NY_LUNCH", "OFF"))),
    ("18: Retrace 50% + CB2 + Fixed 1.8R (no BE)", dict(base_c1, retrace_pct=0.50, limit_bars=6, max_day_losses=2, be_r=None, fixed_tp_r=1.8)),
    ("19: Retrace 50% + CB2 + Part0.6 TP1.5/2.5 (BE@TP1)", dict(base_c1, retrace_pct=0.50, limit_bars=6, max_day_losses=2, be_r=None, partial_tp1=0.6, move_be_on_tp1=True)),
    ("20: Retrace 50% + CB2 + TP1.5/2.5 BE1.2 + FeedLag1", dict(base_c1, retrace_pct=0.50, limit_bars=6, max_day_losses=2, be_r=1.2, candle_delay_bars=1)),
    ("21: ASIAN+NY_AM+NY_PM + Ret50 + CB2 + BE_TP1", dict(base_c1, allowed_sessions=("ASIAN", "NY_AM", "NY_PM"), retrace_pct=0.50, limit_bars=6, max_day_losses=2, be_r=None, partial_tp1=0.6, move_be_on_tp1=True)),
    ("22: NY_AM+NY_PM+ASIAN+LDN + Ret50 + CB2 + BE1.2", dict(base_c1, allowed_sessions=("ASIAN", "LONDON", "NY_AM", "NY_PM"), retrace_pct=0.50, limit_bars=6, max_day_losses=2, be_r=1.2)),
]

print("\n=== ROUND 3 OPTIMIZATION MATRIX ===")
best_list = []
for name, cfg in experiments:
    tr = bt.run_strategy(mkt, cfg)
    a, h1, h2 = bt.summarize_variant(name, tr)
    best_list.append((min(h1["pf"], h2["pf"]), a["pf"], name, tr))

print("\n=== TOP 3 BY MIN(H1_PF, H2_PF) + PER-TRIGGER BREAKDOWN ===")
best_list.sort(key=lambda x: (x[0], x[1]), reverse=True)
for min_pf, ov_pf, name, tr in best_list[:3]:
    print(f"\nTOP: {name} (min_half_PF={min_pf:.2f}, overall_PF={ov_pf:.2f})")
    by_t = defaultdict(list)
    for t in tr:
        by_t[t["trig"]].append(t)
    for k, arr in sorted(by_t.items()):
        bt.summarize_variant(f"  -> {k}", arr)
    by_s = defaultdict(list)
    for t in tr:
        by_s[t["side"]].append(t)
    for k, arr in sorted(by_s.items()):
        bt.summarize_variant(f"  -> SIDE={k}", arr)
