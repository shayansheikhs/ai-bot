#!/usr/bin/env python3
"""
Phase 1: 8-State Market Regime Quantitative Research & Walk-Forward Backtest
Tests S1_M5_DISP_ACTIVE across 18-month (H1/H2 OOS) and fresh 40-day XAUUSD data
broken down by 8 strictly causal regimes:
  STRONG_BULL_TREND, STRONG_BEAR_TREND, WEAK_TREND, RANGING,
  CONSOLIDATION, BREAKOUT, HIGH_VOLATILITY, LOW_VOLATILITY
"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt
import hf_strategy_lab as r1

REPORT_MD = os.path.join(HERE, "REGIME_BACKTEST_REPORT.md")


def precompute_regime_arrays(mkt):
    h1_atr = mkt["h1_atr"]
    nh1 = len(h1_atr)
    atr_ratio_h1 = [1.0] * nh1
    for k in range(nh1):
        win = [x for x in h1_atr[max(0, k - 200) : k] if x is not None and x > 0]
        if len(win) >= 20 and h1_atr[k]:
            win_s = sorted(win)
            med = win_s[len(win_s) // 2]
            if med > 0:
                atr_ratio_h1[k] = h1_atr[k] / med
    mkt["h1_atr_ratio"] = atr_ratio_h1

    bb_bw = mkt["bb_bw"]
    n5 = len(bb_bw)
    bb_pct = [0.5] * n5
    for i in range(60, n5):
        if bb_bw[i] is None:
            continue
        win = [x for x in bb_bw[i - 48 : i] if x is not None]
        if len(win) >= 20:
            below = sum(1 for x in win if x <= bb_bw[i])
            bb_pct[i] = below / float(len(win))
    mkt["bb_bw_pct"] = bb_pct
    return mkt


def classify_regime_bar(mkt, i):
    kh1 = mkt["h1_idx"][i]
    kh4 = mkt["h4_idx"][i]
    if kh1 < 55 or kh4 < 205:
        return "UNKNOWN"
    adx = mkt["h1_adx"][kh1] or 18.0
    h1_tr = mkt["h1_trend"][kh1]
    h4_tr = mkt["h4_trend"][kh4]
    atr_rat = mkt["h1_atr_ratio"][kh1]
    bw_p = mkt["bb_bw_pct"][i]
    k15 = mkt["m15_idx"][i]
    rvol15 = (mkt["m15_rvol"][k15] or 1.0) if k15 >= 20 else 1.0

    # 8-State Hierarchical Causal Classification
    if atr_rat >= 1.55:
        return "HIGH_VOLATILITY"
    if bw_p <= 0.20 and adx < 22.0:
        return "CONSOLIDATION"
    if atr_rat <= 0.72:
        return "LOW_VOLATILITY"
    if bw_p >= 0.80 and rvol15 >= 1.30:
        return "BREAKOUT"
    if adx >= 24.0 and (h1_tr == "BULL" or h4_tr == "BULL"):
        if h1_tr == "BULL" and h4_tr != "BEAR":
            return "STRONG_BULL_TREND"
    if adx >= 24.0 and (h1_tr == "BEAR" or h4_tr == "BEAR"):
        if h1_tr == "BEAR" and h4_tr != "BULL":
            return "STRONG_BEAR_TREND"
    if adx >= 20.0:
        return "WEAK_TREND"
    return "RANGING"


def run_regime_study(mkt, allowed_regimes=None, start_ts=0):
    m5 = mkt["m5"]
    n5 = len(m5["close"])
    trades = []
    busy_until = -1
    last_sig_bar = -999
    state = {"orb_done": set()}

    for i in range(500, n5 - 5):
        t = m5["time"][i]
        if t < start_ts:
            continue
        sess = mkt["sessions"][i]
        if sess in ("WEEKEND", "ROLLOVER"):
            continue
        if i <= busy_until or (i - last_sig_bar) < 3:
            continue
        reg = classify_regime_bar(mkt, i)
        if allowed_regimes is not None and reg not in allowed_regimes:
            continue

        sig = r1.detect_signal_for("S1_M5_DISP_ACTIVE", mkt, i, state)
        if not sig:
            continue
        cfg_sim = {"fixed_tp_r": 1.5, "limit_bars": sig["limit_bars"], "be_r": None, "max_hold_bars": 144}
        res = bt.simulate_trade(m5, i + 1, sig["side"], sig["entry"], sig["sl"], cfg_sim)
        if res is None:
            continue
        res["regime"] = reg
        res["ts"] = t
        trades.append(res)
        last_sig_bar = i
        busy_until = res["exit_idx"]
    return trades


def summarize(trades):
    m = bt.calc_metrics(trades)
    m["exp"] = round(m["total_r"] / m["n"], 3) if m["n"] > 0 else 0.0
    return m


def main():
    bt.DATA_CSV = r1.CSV_18M
    mkt18 = precompute_regime_arrays(r1.augment_market(bt.prepare_market()))
    mid_ts = mkt18["m5"]["time"][len(mkt18["m5"]["time"]) // 2]

    bt.DATA_CSV = r1.CSV_40D
    mkt40 = precompute_regime_arrays(r1.augment_market(bt.prepare_market()))
    start_40d = mkt40["m5"]["time"][-1] - 40 * 86400

    tr18_all = run_regime_study(mkt18)
    tr40_all = run_regime_study(mkt40, start_ts=start_40d)

    regimes = [
        "STRONG_BULL_TREND",
        "STRONG_BEAR_TREND",
        "WEAK_TREND",
        "RANGING",
        "CONSOLIDATION",
        "BREAKOUT",
        "HIGH_VOLATILITY",
        "LOW_VOLATILITY",
    ]

    by18 = defaultdict(list)
    by40 = defaultdict(list)
    for t in tr18_all:
        by18[t["regime"]].append(t)
    for t in tr40_all:
        by40[t["regime"]].append(t)

    print("\n=== 8-STATE MARKET REGIME BREAKDOWN (S1_M5_DISP_ACTIVE | 18m + 40d) ===")
    hdr = f"{'Regime':20s} | {'18mN':5s} {'Win%':5s} {'PF':5s} {'TotR':7s} {'ExpR':6s} {'DD':5s} | {'H1PF':5s} {'H2PF':5s} | {'40dN':4s} {'40dPF':5s}"
    print(hdr)
    print("-" * len(hdr))

    md = [
        "# Market Regime Backtest Report (18-Month + H1/H2 OOS + Fresh 40d)",
        "",
        "| Regime | 18m N | Win% | 18m PF | 18m +R | Exp(R) | MaxDD | H1 PF | H2 OOS PF | 40d N | 40d PF |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    bleed_both = []
    for reg in regimes:
        g18 = by18[reg]
        m18 = summarize(g18)
        mh1 = summarize([x for x in g18 if x["ts"] < mid_ts])
        mh2 = summarize([x for x in g18 if x["ts"] >= mid_ts])
        m40 = summarize(by40[reg])
        if m18["n"] >= 10 and mh2["pf"] < 0.95 and (m40["n"] == 0 or m40["pf"] < 1.00):
            bleed_both.append(reg)
        print(
            f"{reg:20s} | {m18['n']:5d} {m18['win_pct']:5.1f} {m18['pf']:5.2f} {m18['total_r']:+7.2f} {m18['exp']:+6.3f} {m18['max_dd_r']:5.2f} | "
            f"{mh1['pf']:5.2f} {mh2['pf']:5.2f} | {m40['n']:4d} {m40['pf']:5.2f}"
        )
        md.append(
            f"| {reg} | {m18['n']} | {m18['win_pct']:.1f}% | {m18['pf']:.2f} | {m18['total_r']:+.2f}R | {m18['exp']:+.3f}R | {m18['max_dd_r']:.2f}R | "
            f"{mh1['pf']:.2f} | {mh2['pf']:.2f} | {m40['n']} | {m40['pf']:.2f} |"
        )

    base18 = summarize(tr18_all)
    base_h2 = summarize([x for x in tr18_all if x["ts"] >= mid_ts])
    base40 = summarize(tr40_all)
    print(f"\nBASELINE (All Regimes): 18m N={base18['n']} PF={base18['pf']} {base18['total_r']:+.2f}R DD={base18['max_dd_r']}R | H2 PF={base_h2['pf']} | 40d N={base40['n']} PF={base40['pf']}")
    md.extend(["", f"**Baseline (All Regimes):** `18m N={base18['n']}, PF={base18['pf']}, {base18['total_r']:+.2f}R, DD={base18['max_dd_r']}R | H2 OOS PF={base_h2['pf']} | 40d N={base40['n']}, PF={base40['pf']}`"])

    # Test filtering consistently weak regimes
    filtered_allow = set(regimes) - set(bleed_both)
    if bleed_both:
        f18 = run_regime_study(mkt18, allowed_regimes=filtered_allow)
        f40 = run_regime_study(mkt40, allowed_regimes=filtered_allow, start_ts=start_40d)
        fm18 = summarize(f18)
        fh2 = summarize([x for x in f18 if x["ts"] >= mid_ts])
        fm40 = summarize(f40)
        print(f"FILTERED (Block {bleed_both}): 18m N={fm18['n']} PF={fm18['pf']} {fm18['total_r']:+.2f}R DD={fm18['max_dd_r']}R | H2 PF={fh2['pf']} | 40d N={fm40['n']} PF={fm40['pf']}")
        md.append(f"**Filtered (Block `{bleed_both}`):** `18m N={fm18['n']}, PF={fm18['pf']}, {fm18['total_r']:+.2f}R, DD={fm18['max_dd_r']}R | H2 OOS PF={fh2['pf']} | 40d N={fm40['n']}, PF={fm40['pf']}`")
    else:
        print("No regime bled consistently across both H2 OOS and 40d; keep regime as adaptive guidance rather than hard block.")
        md.append("**Conclusion:** No regime bled consistently across both H2 OOS & 40d -> keep 8-state Regime as transparent evidence & adaptation rules.")

    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"Saved report: {REPORT_MD}")


if __name__ == "__main__":
    main()
