#!/usr/bin/env python3
"""
Phase B - Research Round 2: Refined Limit-Retrace & Session Strategies
Reuses hf_strategy_lab helpers to test 7 refined strategies across 18-month (H1/H2 OOS)
and fresh 40-day / 20-day Dukascopy M5 data with $0.30 spread and conservative SL-first fills.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt
import hf_strategy_lab as r1

REPORT_MD = os.path.join(HERE, "HF_SCALPER_RESEARCH_REPORT.md")


def detect_r2(strat_name, mkt, i, state):
    if strat_name == "S1_M5_DISP_ACTIVE":
        return r1.detect_signal_for("S1_M5_DISP_ACTIVE", mkt, i, state)

    m5 = mkt["m5"]
    m15 = mkt["m15"]
    k15 = mkt["m15_idx"][i]
    kh1 = mkt["h1_idx"][i]
    kh4 = mkt["h4_idx"][i]
    if k15 < 25 or kh1 < 55 or kh4 < 205:
        return None

    h4_tr = mkt["h4_trend"][kh4]
    h1_tr = mkt["h1_trend"][kh1]
    atr1h = mkt["h1_atr"][kh1] or 15.0
    adx1h = mkt["h1_adx"][kh1] or 20.0
    rvol15 = mkt["m15_rvol"][k15] or 1.0

    o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]

    if strat_name in ("S7A_FVG_RVOL", "S7B_FVG_4H_GUARD", "S7C_FVG_DEEP62"):
        if rvol15 < 1.0:
            return None
        # Candle i-2, i-1, i form FVG; middle candle i-1 must be a genuine displacement candle
        o1, h1, l1, c1 = m5["open"][i - 1], m5["high"][i - 1], m5["low"][i - 1], m5["close"][i - 1]
        rng1 = max(h1 - l1, 1e-6)
        body1 = abs(c1 - o1)
        eff1 = body1 / rng1
        if eff1 < 0.55 or body1 < 0.18 * atr1h:
            return None

        h_2, l_2 = m5["high"][i - 2], m5["low"][i - 2]
        gap_bull = l - h_2
        gap_bear = l_2 - h
        min_gap = max(1.5, 0.12 * atr1h)
        retrace_pct = 0.62 if strat_name == "S7C_FVG_DEEP62" else 0.50
        check_4h = strat_name in ("S7B_FVG_4H_GUARD", "S7C_FVG_DEEP62")

        if h1_tr == "BULL" and (not check_4h or h4_tr != "BEAR") and c1 > o1 and gap_bull >= min_gap:
            entry = round(l - retrace_pct * gap_bull, 2)
            bp = r1._bound_plan("BUY", entry, l_2, atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 6, "tag": strat_name}
        elif h1_tr == "BEAR" and (not check_4h or h4_tr != "BULL") and c1 < o1 and gap_bear >= min_gap:
            entry = round(h + retrace_pct * gap_bear, 2)
            bp = r1._bound_plan("SELL", entry, h_2, atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 6, "tag": strat_name}

    elif strat_name == "S9_M5_ENGULF_RETRACE":
        if rvol15 < 1.0:
            return None
        rng = max(h - l, 1e-6)
        body = abs(c - o)
        eff = body / rng
        prev_hi4 = max(m5["high"][i - 4 : i])
        prev_lo4 = min(m5["low"][i - 4 : i])
        if h1_tr == "BEAR" and h4_tr != "BULL" and c < o and body >= max(2.5, 0.16 * atr1h) and eff >= 0.55 and c < prev_lo4:
            sw_hi = max(m5["high"][i - 3 : i + 1])
            entry = round(c + 0.50 * (o - c), 2)
            sl = round(sw_hi + 1.20, 2)
            dist = abs(entry - sl)
            if 0.50 * atr1h <= dist <= 1.50 * atr1h:
                return {"side": "SELL", "entry": entry, "sl": sl, "limit_bars": 4, "tag": strat_name}
        elif h1_tr == "BULL" and h4_tr != "BEAR" and c > o and body >= max(2.5, 0.16 * atr1h) and eff >= 0.55 and c > prev_hi4:
            sw_lo = min(m5["low"][i - 3 : i + 1])
            entry = round(c - 0.50 * (c - o), 2)
            sl = round(sw_lo - 1.20, 2)
            dist = abs(entry - sl)
            if 0.50 * atr1h <= dist <= 1.50 * atr1h:
                return {"side": "BUY", "entry": entry, "sl": sl, "limit_bars": 4, "tag": strat_name}

    elif strat_name == "S10_M15_FVG_TAP":
        if not mkt["m15_just_closed"][i] or k15 < 5:
            return None
        mh, ml = m15["high"][k15], m15["low"][k15]
        mh_2, ml_2 = m15["high"][k15 - 2], m15["low"][k15 - 2]
        gap_bull = ml - mh_2
        gap_bear = ml_2 - mh
        min_gap = max(2.0, 0.15 * atr1h)
        if h1_tr == "BULL" and h4_tr != "BEAR" and gap_bull >= min_gap and m15["close"][k15 - 1] > m15["open"][k15 - 1]:
            entry = round(ml - 0.50 * gap_bull, 2)
            bp = r1._bound_plan("BUY", entry, ml_2, atr1h)
            if bp:
                return {"side": "BUY", "entry": bp[0], "sl": bp[1], "limit_bars": 12, "tag": strat_name}
        elif h1_tr == "BEAR" and h4_tr != "BULL" and gap_bear >= min_gap and m15["close"][k15 - 1] < m15["open"][k15 - 1]:
            entry = round(mh + 0.50 * gap_bear, 2)
            bp = r1._bound_plan("SELL", entry, mh_2, atr1h)
            if bp:
                return {"side": "SELL", "entry": bp[0], "sl": bp[1], "limit_bars": 12, "tag": strat_name}

    elif strat_name == "S11_ASIAN_MEAN_REV":
        if mkt["sessions"][i] != "ASIAN" or adx1h >= 22.0:
            return None
        rsi_v = mkt["m5_rsi7"][i]
        bb_u, bb_l = mkt["bb_u"][i], mkt["bb_l"][i]
        if rsi_v is None or bb_u is None or bb_l is None:
            return None
        sl_dist = max(3.5, round(0.60 * atr1h, 2))
        if rsi_v < 25.0 and c < bb_l:
            return {"side": "BUY", "entry": round(c, 2), "sl": round(c - sl_dist, 2), "limit_bars": 0, "tag": strat_name, "tp_override": 1.2}
        elif rsi_v > 75.0 and c > bb_u:
            return {"side": "SELL", "entry": round(c, 2), "sl": round(c + sl_dist, 2), "limit_bars": 0, "tag": strat_name, "tp_override": 1.2}

    return None


def backtest_r2(mkt, strat_list, fixed_tp_r=1.5, cooldown_bars=3, start_ts=0, end_ts=10**12):
    m5 = mkt["m5"]
    n5 = len(m5["close"])
    trades = []
    raw_candidates = 0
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

        # Track raw candidates independent of busy_until/cooldown for visibility
        sig_found = None
        for sname in strat_list:
            sig = detect_r2(sname, mkt, i, state)
            if sig:
                raw_candidates += 1
                if sig_found is None:
                    sig_found = (sname, sig)

        if not sig_found:
            continue
        if i <= busy_until or (i - last_sig_bar) < cooldown_bars:
            continue

        sname, sig = sig_found
        tp_use = sig.get("tp_override", fixed_tp_r)
        cfg_sim = {"fixed_tp_r": tp_use, "limit_bars": sig["limit_bars"], "be_r": None, "max_hold_bars": 144}
        res = bt.simulate_trade(m5, i + 1, sig["side"], sig["entry"], sig["sl"], cfg_sim)
        if res is None:
            continue
        res["tag"] = sname
        res["ts"] = t
        trades.append(res)
        last_sig_bar = i
        busy_until = res["exit_idx"]

    m = bt.calc_metrics(trades)
    n_days = max(len(days), 1)
    m["sig_per_day"] = round(m["n"] / n_days, 2)
    m["raw_per_day"] = round(raw_candidates / n_days, 2)
    m["days"] = n_days
    return m, trades


def main():
    print("Preparing 18-Month dataset...")
    bt.DATA_CSV = r1.CSV_18M
    mkt18 = r1.augment_market(bt.prepare_market())
    mid_ts = mkt18["m5"]["time"][len(mkt18["m5"]["time"]) // 2]

    print("Preparing Fresh 40-Day dataset...")
    bt.DATA_CSV = r1.CSV_40D
    mkt40 = r1.augment_market(bt.prepare_market())
    max40_t = mkt40["m5"]["time"][-1]
    start_40d = max40_t - 40 * 86400
    start_20d = max40_t - 20 * 86400

    strats = [
        "S1_M5_DISP_ACTIVE",
        "S7A_FVG_RVOL",
        "S7B_FVG_4H_GUARD",
        "S7C_FVG_DEEP62",
        "S9_M5_ENGULF_RETRACE",
        "S10_M15_FVG_TAP",
        "S11_ASIAN_MEAN_REV",
    ]

    print("\n=== ROUND 2 INDIVIDUAL STRATEGIES (Fixed 1.5R TP | CD 3 bars | $0.30 Spread) ===")
    hdr = f"{'Strategy':22s} | {'18mN':5s} {'Exec/D':6s} {'Raw/D':6s} {'Win%':5s} {'PF':5s} {'+R':7s} {'DD':5s} | {'H1PF':5s} {'H2PF':5s} | {'40d/D':5s} {'40dPF':5s} {'20dPF':5s}"
    print(hdr)
    print("-" * len(hdr))

    md = [
        "",
        "## 3. Research Round 2 (Refined Limit-Retrace & Session Strategies)",
        "",
        "| Strategy | 18m N | Exec/Day | Raw/Day | Win% | 18m PF | 18m +R | MaxDD | H1 PF | H2 OOS PF | 40d/Day | 40d PF | 20d PF | Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    winners = []
    for s in strats:
        m18, tr18 = backtest_r2(mkt18, [s], fixed_tp_r=1.5, cooldown_bars=3)
        mh1 = bt.calc_metrics([t for t in tr18 if t["ts"] < mid_ts])
        mh2 = bt.calc_metrics([t for t in tr18 if t["ts"] >= mid_ts])
        m40, _ = backtest_r2(mkt40, [s], fixed_tp_r=1.5, cooldown_bars=3, start_ts=start_40d)
        m20, _ = backtest_r2(mkt40, [s], fixed_tp_r=1.5, cooldown_bars=3, start_ts=start_20d)

        ok = (m18["pf"] >= 1.18 and mh2["pf"] >= 1.12 and m40["pf"] >= 1.20 and m18["n"] >= 80)
        verdict = "PASS" if ok else "REJECT"
        if ok:
            winners.append(s)

        print(
            f"{s:22s} | {m18['n']:5d} {m18['sig_per_day']:6.2f} {m18['raw_per_day']:6.2f} {m18['win_pct']:5.1f} {m18['pf']:5.2f} {m18['total_r']:+7.2f} {m18['max_dd_r']:5.2f} | "
            f"{mh1['pf']:5.2f} {mh2['pf']:5.2f} | {m40['sig_per_day']:5.2f} {m40['pf']:5.2f} {m20['pf']:5.2f} | {verdict}"
        )
        md.append(
            f"| {s} | {m18['n']} | {m18['sig_per_day']:.2f} | {m18['raw_per_day']:.2f} | {m18['win_pct']:.1f}% | {m18['pf']:.2f} | {m18['total_r']:+.2f}R | {m18['max_dd_r']:.2f}R | "
            f"{mh1['pf']:.2f} | {mh2['pf']:.2f} | {m40['sig_per_day']:.2f} | {m40['pf']:.2f} | {m20['pf']:.2f} | **{verdict}** |"
        )

    print(f"\nRound 2 Passing Strategies: {winners}")
    md.extend(["", f"**Round 2 Passing Strategies:** `{winners}`", ""])

    if winners:
        print("\n=== ROUND 2 COMBINED PORTFOLIO SWEEP ===")
        md.extend([
            "## 4. Round 2 Combined Portfolio Sweep",
            "",
            "| Config | 18m N | Exec/Day | Raw/Day | Win% | 18m PF | 18m +R | MaxDD | H1 PF | H2 OOS PF | 40d/Day | 40d PF | 20d PF |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        # Deduplicate overlapping FVG variants if multiple S7 passed: keep best non-redundant set if needed, plus full winners
        portfolios = [("ALL_WINNERS", winners)]
        if "S1_M5_DISP_ACTIVE" in winners and any(w.startswith("S7") for w in winners) and "S9_M5_ENGULF_RETRACE" in winners:
            best_s7 = [w for w in winners if w.startswith("S7")][0]
            portfolios.append(("CORE_NO_DUP", [w for w in winners if not w.startswith("S7") or w == best_s7]))

        for pname, plist in portfolios:
            for tp_r in (1.2, 1.5, 1.8):
                for cd in (1, 3):
                    m18, tr18 = backtest_r2(mkt18, plist, fixed_tp_r=tp_r, cooldown_bars=cd)
                    mh1 = bt.calc_metrics([t for t in tr18 if t["ts"] < mid_ts])
                    mh2 = bt.calc_metrics([t for t in tr18 if t["ts"] >= mid_ts])
                    m40, _ = backtest_r2(mkt40, plist, fixed_tp_r=tp_r, cooldown_bars=cd, start_ts=start_40d)
                    m20, _ = backtest_r2(mkt40, plist, fixed_tp_r=tp_r, cooldown_bars=cd, start_ts=start_20d)
                    lbl = f"{pname} TP={tp_r}R CD={cd}"
                    print(
                        f"  {lbl:28s} | N={m18['n']:4d} Ex={m18['sig_per_day']:4.2f}/d Raw={m18['raw_per_day']:4.2f}/d Win={m18['win_pct']:4.1f}% "
                        f"PF={m18['pf']:4.2f} {m18['total_r']:+7.2f}R DD={m18['max_dd_r']:5.2f}R | H1={mh1['pf']:4.2f} H2={mh2['pf']:4.2f} | "
                        f"40d={m40['sig_per_day']:4.2f}/d PF={m40['pf']:4.2f} | 20dPF={m20['pf']:4.2f}"
                    )
                    md.append(
                        f"| {lbl} | {m18['n']} | {m18['sig_per_day']:.2f} | {m18['raw_per_day']:.2f} | {m18['win_pct']:.1f}% | {m18['pf']:.2f} | {m18['total_r']:+.2f}R | {m18['max_dd_r']:.2f}R | "
                        f"{mh1['pf']:.2f} | {mh2['pf']:.2f} | {m40['sig_per_day']:.2f} | {m40['pf']:.2f} | {m20['pf']:.2f} |"
                    )

    with open(REPORT_MD, "a", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"\nAppended Round 2 results to {REPORT_MD}")


if __name__ == "__main__":
    main()
