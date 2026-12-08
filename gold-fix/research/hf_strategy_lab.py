#!/usr/bin/env python3
"""
Phase B: High-Frequency Intraday XAUUSD Strategy Lab (18-Month + H1/H2 OOS + Fresh 40d/20d)
Tests 8 distinct institutional intraday strategies (M5/M15) zero-lookahead with $0.30 spread
and conservative SL-first fills. Identifies ONLY strategies with genuine OOS edge.
"""
import datetime
import math
import os
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import agent_scalper
import backtest_live_scanner as bt
import indicators as ind

CSV_18M = os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
CSV_40D = os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv")
REPORT_MD = os.path.join(HERE, "HF_SCALPER_RESEARCH_REPORT.md")


def rsi_series(closes, n=7):
    out = [None] * len(closes)
    if len(closes) < n + 2:
        return out
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[:n]) / n
    avg_l = sum(losses[:n]) / n
    out[n] = 100.0 if avg_l == 0 else (100.0 - 100.0 / (1.0 + avg_g / avg_l))
    for i in range(n, len(gains)):
        avg_g = (avg_g * (n - 1) + gains[i]) / n
        avg_l = (avg_l * (n - 1) + losses[i]) / n
        out[i + 1] = 100.0 if avg_l == 0 else (100.0 - 100.0 / (1.0 + avg_g / avg_l))
    return out


def bb_series(closes, n=20, k=2.0):
    mid = [None] * len(closes)
    up = [None] * len(closes)
    dn = [None] * len(closes)
    bw = [None] * len(closes)
    if len(closes) < n:
        return mid, up, dn, bw
    for i in range(n - 1, len(closes)):
        win = closes[i - n + 1 : i + 1]
        m = sum(win) / n
        var = sum((x - m) ** 2 for x in win) / n
        sd = math.sqrt(max(var, 0.0))
        u = m + k * sd
        l = m - k * sd
        mid[i], up[i], dn[i] = m, u, l
        bw[i] = (u - l) / m if m > 0 else 0.0
    return mid, up, dn, bw


def augment_market(mkt):
    m5 = mkt["m5"]
    h1 = mkt["h1"]
    n5 = len(m5["close"])

    # H1 trend & EMA20/EMA50
    h1_e20 = bt.ema_series(h1["close"], 20)
    h1_e50 = mkt["h1_e50"]
    h1_trend = []
    h1_bias = []
    for c, e20, e50 in zip(h1["close"], h1_e20, h1_e50):
        if e20 is None or e50 is None:
            h1_trend.append("NEUTRAL")
            h1_bias.append("NEUTRAL")
        else:
            if c > e20 and e20 > e50:
                h1_trend.append("BULL")
            elif c < e20 and e20 < e50:
                h1_trend.append("BEAR")
            else:
                h1_trend.append("NEUTRAL")
            h1_bias.append("BULL" if c > e50 else "BEAR")

    m5_e9 = bt.ema_series(m5["close"], 9)
    m5_e21 = bt.ema_series(m5["close"], 21)
    m5_e50 = bt.ema_series(m5["close"], 50)
    m5_rsi7 = rsi_series(m5["close"], 7)
    bb_m, bb_u, bb_l, bb_bw = bb_series(m5["close"], 20, 2.0)

    # Daily session VWAP & UTC Opening Range metadata
    vwap = [None] * n5
    utc_dt_list = [None] * n5
    cum_pv = 0.0
    cum_v = 0.0
    prev_day = None
    orb_lon = {}  # date -> (hi, lo, ready)
    orb_ny = {}   # date -> (hi, lo, ready)
    lon_hi = lon_lo = None
    ny_hi = ny_lo = None
    prev_utc_date = None

    for i in range(n5):
        did = mkt["day_ids"][i]
        if did != prev_day:
            cum_pv = 0.0
            cum_v = 0.0
            prev_day = did
        tp = (m5["high"][i] + m5["low"][i] + m5["close"][i]) / 3.0
        vol = max(m5["vol"][i], 1.0)
        cum_pv += tp * vol
        cum_v += vol
        vwap[i] = cum_pv / cum_v if cum_v > 0 else tp

        dt_u = datetime.datetime.fromtimestamp(m5["time"][i], tz=datetime.timezone.utc)
        utc_dt_list[i] = dt_u
        d_str = dt_u.strftime("%Y-%m-%d")
        if d_str != prev_utc_date:
            lon_hi = lon_lo = None
            ny_hi = ny_lo = None
            prev_utc_date = d_str
        if dt_u.hour == 7:
            lon_hi = m5["high"][i] if lon_hi is None else max(lon_hi, m5["high"][i])
            lon_lo = m5["low"][i] if lon_lo is None else min(lon_lo, m5["low"][i])
            orb_lon[i] = (lon_hi, lon_lo, False)
        elif 8 <= dt_u.hour < 11 and lon_hi is not None:
            orb_lon[i] = (lon_hi, lon_lo, True)
        if dt_u.hour == 12:
            ny_hi = m5["high"][i] if ny_hi is None else max(ny_hi, m5["high"][i])
            ny_lo = m5["low"][i] if ny_lo is None else min(ny_lo, m5["low"][i])
            orb_ny[i] = (ny_hi, ny_lo, False)
        elif 13 <= dt_u.hour < 16 and ny_hi is not None:
            orb_ny[i] = (ny_hi, ny_lo, True)

    mkt["h1_trend"] = h1_trend
    mkt["h1_bias"] = h1_bias
    mkt["m5_e9"] = m5_e9
    mkt["m5_e21"] = m5_e21
    mkt["m5_e50"] = m5_e50
    mkt["m5_rsi7"] = m5_rsi7
    mkt["bb_m"] = bb_m
    mkt["bb_u"] = bb_u
    mkt["bb_l"] = bb_l
    mkt["bb_bw"] = bb_bw
    mkt["vwap"] = vwap
    mkt["utc_dt"] = utc_dt_list
    mkt["orb_lon"] = orb_lon
    mkt["orb_ny"] = orb_ny
    return mkt


def _bound_plan(side, entry, raw_sl, atr1h, min_atr=0.45, max_atr=1.50, buf=1.0):
    if side == "SELL":
        sl = max(raw_sl + buf, entry + max(3.5, min_atr * atr1h))
    else:
        sl = min(raw_sl - buf, entry - max(3.5, min_atr * atr1h))
    sl_dist = abs(entry - sl)
    if sl_dist > max(22.0, max_atr * atr1h):
        return None
    return round(entry, 2), round(sl, 2)


def detect_signal_for(strat_name, mkt, i, state):
    """
    Returns None or dict(side, entry, sl, limit_bars, tag).
    Zero lookahead: only uses bar <= i and strictly completed HTF indices.
    """
    m5 = mkt["m5"]
    k15 = mkt["m15_idx"][i]
    kh1 = mkt["h1_idx"][i]
    kh4 = mkt["h4_idx"][i]
    if k15 < 25 or kh1 < 55 or kh4 < 205:
        return None

    h4_tr = mkt["h4_trend"][kh4]
    h1_tr = mkt["h1_trend"][kh1]
    h1_bi = mkt["h1_bias"][kh1]
    atr1h = mkt["h1_atr"][kh1] or 15.0
    rvol15 = mkt["m15_rvol"][k15] or 1.0
    rvol5 = mkt["m5_rvol"][i] or 1.0

    o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
    rng = max(h - l, 1e-6)
    body = abs(c - o)
    eff = body / rng

    if strat_name == "S1_M5_DISP_ACTIVE":
        return agent_scalper.detect_s1_m5_disp_candidate(m5, rvol15, h1_tr, h4_tr, atr1h, idx=i)

    elif strat_name == "S2_EMA_PULLBACK":
        e9, e21, e50 = mkt["m5_e9"][i], mkt["m5_e21"][i], mkt["m5_e50"][i]
        if e9 is None or e21 is None or e50 is None:
            return None
        if h1_tr == "BULL" and e9 > e21 and e21 > e50:
            if l <= e21 and c > e9 and c > o and body >= max(1.5, 0.12 * atr1h):
                bp = _bound_plan("BUY", c, min(m5["low"][i - 3 : i + 1]), atr1h)
                if bp:
                    return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S2"}
        elif h1_tr == "BEAR" and e9 < e21 and e21 < e50:
            if h >= e21 and c < e9 and c < o and body >= max(1.5, 0.12 * atr1h):
                bp = _bound_plan("SELL", c, max(m5["high"][i - 3 : i + 1]), atr1h)
                if bp:
                    return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S2"}

    elif strat_name == "S3_VWAP_BOUNCE":
        vw = mkt["vwap"][i]
        if vw is None:
            return None
        tol = 0.20 * atr1h
        if h1_bi == "BULL" and c > vw and l <= vw + tol and c > o and eff >= 0.45:
            bp = _bound_plan("BUY", c, min(l, vw) - 0.5, atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S3"}
        elif h1_bi == "BEAR" and c < vw and h >= vw - tol and c < o and eff >= 0.45:
            bp = _bound_plan("SELL", c, max(h, vw) + 0.5, atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S3"}

    elif strat_name == "S4_SESSION_ORB":
        dt_u = mkt["utc_dt"][i]
        d_key = dt_u.strftime("%Y-%m-%d")
        for label, orb_map in (("LON", mkt["orb_lon"]), ("NY", mkt["orb_ny"])):
            info = orb_map.get(i)
            if not info or not info[2]:
                continue
            hi, lo, _ = info
            if (label, d_key) in state["orb_done"]:
                continue
            prev_c = m5["close"][i - 1]
            if prev_c <= hi and c > hi and c > o:
                bp = _bound_plan("BUY", c, lo, atr1h, min_atr=0.50, max_atr=1.60)
                if bp:
                    state["orb_done"].add((label, d_key))
                    return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S4"}
            elif prev_c >= lo and c < lo and c < o:
                bp = _bound_plan("SELL", c, hi, atr1h, min_atr=0.50, max_atr=1.60)
                if bp:
                    state["orb_done"].add((label, d_key))
                    return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S4"}

    elif strat_name == "S5_LIQ_SWEEP_RECLAIM":
        prev_hi = max(m5["high"][i - 12 : i])
        prev_lo = min(m5["low"][i - 12 : i])
        upper_wick = h - max(o, c)
        lower_wick = min(o, c) - l
        if h1_bi == "BULL" and l < prev_lo and c > prev_lo and (lower_wick / rng) >= 0.42:
            bp = _bound_plan("BUY", c, l, atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S5"}
        elif h1_bi == "BEAR" and h > prev_hi and c < prev_hi and (upper_wick / rng) >= 0.42:
            bp = _bound_plan("SELL", c, h, atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S5"}

    elif strat_name == "S6_BB_SQUEEZE_BREAK":
        bb_u, bb_l, bw = mkt["bb_u"][i], mkt["bb_l"][i], mkt["bb_bw"][i]
        prev_bw = mkt["bb_bw"][i - 1]
        if bb_u is None or bw is None or prev_bw is None or i < 70:
            return None
        hist_bw = [x for x in mkt["bb_bw"][i - 48 : i] if x is not None]
        if len(hist_bw) < 30:
            return None
        hist_bw.sort()
        q25 = hist_bw[len(hist_bw) // 4]
        if prev_bw <= q25 and rvol5 >= 1.1:
            if h1_bi == "BULL" and c > bb_u and c > o and eff >= 0.50:
                bp = _bound_plan("BUY", c, min(m5["low"][i - 4 : i + 1]), atr1h)
                if bp:
                    return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S6"}
            elif h1_bi == "BEAR" and c < bb_l and c < o and eff >= 0.50:
                bp = _bound_plan("SELL", c, max(m5["high"][i - 4 : i + 1]), atr1h)
                if bp:
                    return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S6"}

    elif strat_name == "S7_M5_FVG_TAP":
        # Candle i-2, i-1, i form FVG; entry is limit at 50% of gap
        h_2, l_2 = m5["high"][i - 2], m5["low"][i - 2]
        gap_bull = l - h_2
        gap_bear = l_2 - h
        min_gap = max(1.2, 0.10 * atr1h)
        if h1_tr == "BULL" and gap_bull >= min_gap and m5["close"][i - 1] > m5["open"][i - 1]:
            entry = round(h_2 + 0.5 * gap_bull, 2)
            bp = _bound_plan("BUY", entry, l_2, atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 8, "tag": "S7"}
        elif h1_tr == "BEAR" and gap_bear >= min_gap and m5["close"][i - 1] < m5["open"][i - 1]:
            entry = round(l_2 - 0.5 * gap_bear, 2)
            bp = _bound_plan("SELL", entry, h_2, atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 8, "tag": "S7"}

    elif strat_name == "S8_RSI7_PULLBACK":
        r_now, r_prev = mkt["m5_rsi7"][i], mkt["m5_rsi7"][i - 1]
        if r_now is None or r_prev is None:
            return None
        if h1_tr == "BULL" and r_prev < 30.0 and r_now > 35.0 and c > o:
            bp = _bound_plan("BUY", c, min(m5["low"][i - 4 : i + 1]), atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S8"}
        elif h1_tr == "BEAR" and r_prev > 70.0 and r_now < 65.0 and c < o:
            bp = _bound_plan("SELL", c, max(m5["high"][i - 4 : i + 1]), atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 0, "tag": "S8"}

    return None


def backtest_portfolio(mkt, strat_list, fixed_tp_r=1.5, cooldown_bars=3, start_ts=0, end_ts=10**12):
    m5 = mkt["m5"]
    n5 = len(m5["close"])
    trades = []
    busy_until = -1
    last_sig_bar = -999
    state = {"orb_done": set()}
    days = set()

    for i in range(500, n5 - 5):
        t = m5["time"][i]
        if t < start_ts or t > end_ts:
            continue
        sess = mkt["sessions"][i]
        if sess == "WEEKEND":
            continue
        days.add(mkt["day_ids"][i])
        if sess == "ROLLOVER":
            continue
        if i <= busy_until or (i - last_sig_bar) < cooldown_bars:
            continue

        for sname in strat_list:
            sig = detect_signal_for(sname, mkt, i, state)
            if not sig:
                continue
            cfg_sim = {"fixed_tp_r": fixed_tp_r, "limit_bars": sig["limit_bars"], "be_r": None, "max_hold_bars": 144}
            res = bt.simulate_trade(m5, i + 1, sig["side"], sig["entry"], sig["sl"], cfg_sim)
            if res is None:
                continue
            res["tag"] = sname
            res["ts"] = t
            trades.append(res)
            last_sig_bar = i
            busy_until = res["exit_idx"]
            break

    m = bt.calc_metrics(trades)
    n_days = max(len(days), 1)
    m["sig_per_day"] = round(m["n"] / n_days, 2)
    m["days"] = n_days
    return m, trades


def main():
    print("Preparing 18-Month dataset...")
    bt.DATA_CSV = CSV_18M
    mkt18 = augment_market(bt.prepare_market())
    mid_ts = mkt18["m5"]["time"][len(mkt18["m5"]["time"]) // 2]

    print("Preparing Fresh 40-Day dataset...")
    bt.DATA_CSV = CSV_40D
    mkt40 = augment_market(bt.prepare_market())
    max40_t = mkt40["m5"]["time"][-1]
    start_40d = max40_t - 40 * 86400
    start_20d = max40_t - 20 * 86400

    strategies = [
        "S1_M5_DISP_ACTIVE",
        "S2_EMA_PULLBACK",
        "S3_VWAP_BOUNCE",
        "S4_SESSION_ORB",
        "S5_LIQ_SWEEP_RECLAIM",
        "S6_BB_SQUEEZE_BREAK",
        "S7_M5_FVG_TAP",
        "S8_RSI7_PULLBACK",
    ]

    print("\n=== INDIVIDUAL STRATEGY BACKTEST (Fixed 1.5R TP | $0.30 Spread | Cooldown 3 bars) ===")
    header = f"{'Strategy':22s} | {'18mN':5s} {'Sig/D':5s} {'Win%':5s} {'PF':5s} {'+R':7s} {'DD':5s} | {'H1 PF':5s} {'H2 PF':5s} | {'40d/D':5s} {'40dPF':5s} {'20dPF':5s}"
    print(header)
    print("-" * len(header))

    md_lines = [
        "# High-Frequency Intraday XAUUSD Strategy Lab Report",
        "",
        "Zero lookahead, `$0.30` spread, conservative SL-first bar execution, rollover & weekend excluded, `0.01` lot Fixed TP.",
        "",
        "## 1. Individual Strategy Benchmark (Fixed 1.5R TP, Cooldown 3 M5 Bars)",
        "",
        "| Strategy | 18m N | 18m Sig/Day | 18m Win% | 18m PF | 18m +R | MaxDD | H1 PF | H2 OOS PF | 40d Sig/Day | 40d PF | 20d PF | Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    winners = []
    for s in strategies:
        m18, tr18 = backtest_portfolio(mkt18, [s], fixed_tp_r=1.5, cooldown_bars=3)
        h1_tr = [t for t in tr18 if t["ts"] < mid_ts]
        h2_tr = [t for t in tr18 if t["ts"] >= mid_ts]
        mh1 = bt.calc_metrics(h1_tr)
        mh2 = bt.calc_metrics(h2_tr)
        m40, _ = backtest_portfolio(mkt40, [s], fixed_tp_r=1.5, cooldown_bars=3, start_ts=start_40d)
        m20, _ = backtest_portfolio(mkt40, [s], fixed_tp_r=1.5, cooldown_bars=3, start_ts=start_20d)

        ok = (m18["pf"] >= 1.15 and mh2["pf"] >= 1.10 and m40["pf"] >= 1.15 and m18["n"] >= 30)
        verdict = "PASS" if ok else "REJECT"
        if ok:
            winners.append(s)

        print(
            f"{s:22s} | {m18['n']:5d} {m18['sig_per_day']:5.2f} {m18['win_pct']:5.1f} {m18['pf']:5.2f} {m18['total_r']:+7.2f} {m18['max_dd_r']:5.2f} | "
            f"{mh1['pf']:5.2f} {mh2['pf']:5.2f} | {m40['sig_per_day']:5.2f} {m40['pf']:5.2f} {m20['pf']:5.2f} | {verdict}"
        )
        md_lines.append(
            f"| {s} | {m18['n']} | {m18['sig_per_day']:.2f} | {m18['win_pct']:.1f}% | {m18['pf']:.2f} | {m18['total_r']:+.2f}R | {m18['max_dd_r']:.2f}R | "
            f"{mh1['pf']:.2f} | {mh2['pf']:.2f} | {m40['sig_per_day']:.2f} | {m40['pf']:.2f} | {m20['pf']:.2f} | **{verdict}** |"
        )

    print(f"\nPassing strategies: {winners}")
    md_lines.extend(["", f"**Passing Individual Strategies:** `{winners}`", ""])

    if not winners:
        # Also print top 3 by H2 OOS PF for diagnostic visibility
        print("No strategy met all strict PASS gates at 1.5R / cd=3.")
        md_lines.append("No strategy met all strict PASS gates at 1.5R / cd=3.")
    else:
        print("\n=== PORTFOLIO SWEEP OF PASSING WINNERS ===")
        md_lines.extend([
            "## 2. Combined Portfolio Sweep (Passing Winners Only)",
            "",
            "| Config | 18m N | Sig/Day | Win% | 18m PF | 18m +R | MaxDD | H1 PF | H2 OOS PF | 40d Sig/Day | 40d PF | 20d PF |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for tp_r in (1.2, 1.5, 1.8):
            for cd in (1, 3, 6):
                m18, tr18 = backtest_portfolio(mkt18, winners, fixed_tp_r=tp_r, cooldown_bars=cd)
                mh1 = bt.calc_metrics([t for t in tr18 if t["ts"] < mid_ts])
                mh2 = bt.calc_metrics([t for t in tr18 if t["ts"] >= mid_ts])
                m40, _ = backtest_portfolio(mkt40, winners, fixed_tp_r=tp_r, cooldown_bars=cd, start_ts=start_40d)
                m20, _ = backtest_portfolio(mkt40, winners, fixed_tp_r=tp_r, cooldown_bars=cd, start_ts=start_20d)
                label = f"TP={tp_r}R, CD={cd}bar"
                print(
                    f"  {label:18s} | N={m18['n']:4d} ({m18['sig_per_day']:4.2f}/d) Win={m18['win_pct']:4.1f}% PF={m18['pf']:4.2f} {m18['total_r']:+7.2f}R DD={m18['max_dd_r']:5.2f}R | "
                    f"H1={mh1['pf']:4.2f} H2={mh2['pf']:4.2f} | 40d={m40['sig_per_day']:4.2f}/d PF={m40['pf']:4.2f} | 20dPF={m20['pf']:4.2f}"
                )
                md_lines.append(
                    f"| {label} | {m18['n']} | {m18['sig_per_day']:.2f} | {m18['win_pct']:.1f}% | {m18['pf']:.2f} | {m18['total_r']:+.2f}R | {m18['max_dd_r']:.2f}R | "
                    f"{mh1['pf']:.2f} | {mh2['pf']:.2f} | {m40['sig_per_day']:.2f} | {m40['pf']:.2f} | {m20['pf']:.2f} |"
                )

    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")
    print(f"\nReport saved to {REPORT_MD}")


if __name__ == "__main__":
    main()
