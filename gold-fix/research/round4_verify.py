#!/usr/bin/env python3
"""
Round 4 Final Verification: Clean Trigger Selection, Retrace 40%, BE OFF, Feed-Lag Robustness
Target: Strong PF (>= 1.45+) on BOTH H1 (In-Sample) and H2 (Out-of-Sample), Win >= 44%, DD <= 12R.
"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt

mkt = bt.prepare_market()

CORE_SYM = ["M5_FAST_SELL", "M5_FAST_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY"]
CORE_PLUS_STAIR_SELL = ["M5_FAST_SELL", "M5_FAST_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "STAIR_STEP_SELL", "M15_DISP_SELL"]
CORE_SYM_WITH_M15 = ["M5_FAST_SELL", "M5_FAST_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M15_DISP_SELL", "M15_DISP_BUY"]

base = {
    "triggers": CORE_SYM,
    "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2,
    "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5,
    "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65,
    "be_r": None, "fixed_tp_r": 1.5,
}

exps = [
    ("V1: PureSym(M5_FAST+DYN_BRK) Fix1.5R", dict(base)),
    ("V2: PureSym + 1-bar FeedLag Fix1.5R", dict(base, candle_delay_bars=1)),
    ("V3: PureSym + Fix1.8R", dict(base, fixed_tp_r=1.8)),
    ("V4: PureSym + Fix2.0R", dict(base, fixed_tp_r=2.0)),
    ("V5: PureSym + Runner(TP1.5/2.5 BE@TP1)", dict(base, fixed_tp_r=None, tp1_r=1.5, tp2_r=2.5, partial_tp1=0.6, move_be_on_tp1=True)),
    ("V6: Core+StairSell+M15Sell Fix1.5R", dict(base, triggers=CORE_PLUS_STAIR_SELL)),
    ("V7: Core+StairSell + CB2 Fix1.5R", dict(base, triggers=CORE_PLUS_STAIR_SELL, max_day_losses=2)),
    ("V8: Core+StairSell + 1-bar Lag Fix1.5R", dict(base, triggers=CORE_PLUS_STAIR_SELL, candle_delay_bars=1)),
    ("V9: CoreSym+M15Sym Fix1.5R", dict(base, triggers=CORE_SYM_WITH_M15)),
    ("V10: PureSym + Ret35% + CB2 Fix1.5R", dict(base, retrace_pct=0.35, limit_bars=4, max_day_losses=2)),
]

print("\n=== ROUND 4 FINAL CANDIDATE VERIFICATION ===")
best = None
for name, c in exps:
    tr = bt.run_strategy(mkt, c)
    a, h1, h2 = bt.summarize_variant(name, tr)
    if name.startswith("V1:") or name.startswith("V6:"):
        by_t = defaultdict(list)
        for t in tr:
            by_t[t["trig"]].append(t)
        for k, arr in sorted(by_t.items()):
            bt.summarize_variant(f"    -> {k}", arr)
