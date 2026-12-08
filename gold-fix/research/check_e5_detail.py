#!/usr/bin/env python3
import os, sys
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import backtest_live_scanner as bt

mkt = bt.prepare_market()
SYM_NO_STAIR_BUY = ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M5_FAST_SELL", "M5_FAST_BUY"]
base_e5 = {
    "triggers": SYM_NO_STAIR_BUY, "require_trend_4h": True, "scale_body_atr": True, "min_rvol_15m": 1.2,
    "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 5, "cooldown_bars": 12,
    "sl_mode": "swing_reject", "min_sl_atr": 0.75, "max_sl_atr": 1.65,
    "be_r": None, "fixed_tp_r": None, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.6, "move_be_on_tp1": True,
}
print("\n=== E5 TRIGGER BREAKDOWN & MINOR EXIT VARIATIONS ===")
tr_e5 = bt.run_strategy(mkt, base_e5)
bt.summarize_variant("E5 Base (60%@1.5R BE, 40%@2.5R)", tr_e5)
by_t = defaultdict(list)
for t in tr_e5: by_t[t["trig"]].append(t)
for k, arr in sorted(by_t.items()):
    bt.summarize_variant(f"  -> {k}", arr)

for name, ov in [
    ("E5b: 50%@1.5R BE, 50%@3.0R", {"partial_tp1": 0.5, "tp2_r": 3.0}),
    ("E5c: 60%@1.5R BE, 40%@3.0R", {"partial_tp1": 0.6, "tp2_r": 3.0}),
    ("E5d: E5b + 1-bar FeedLag", {"partial_tp1": 0.5, "tp2_r": 3.0, "candle_delay_bars": 1}),
    ("E5e: No DYN_BRK + 50%@1.5R BE, TP2 3.0R", {"triggers": ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "M5_FAST_SELL", "M5_FAST_BUY"], "partial_tp1": 0.5, "tp2_r": 3.0}),
    ("E5f: E5c + Max 2 losses/day CB", {"partial_tp1": 0.6, "tp2_r": 3.0, "max_day_losses": 2}),
]:
    tr = bt.run_strategy(mkt, dict(base_e5, **ov))
    bt.summarize_variant(name, tr)
