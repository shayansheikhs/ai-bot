"""
Daily 10-Signal Research V2:
Explores M1 microstructure (using genuine Biquote archive + honest shortfall reporting),
London liquidity sweep & reclaim, NY momentum pullback, M5 displacement continuation
with structural swing SL, volatility-adaptive pullback, breakout anticipation + limit entry,
and dynamic regime-adaptive routing across 18M_IS, 18M_OOS, and untouched RECENT_40D
under realistic spread ($0.30/$0.60), slippage ($0.15/side), commission ($0.07),
SL-before-TP intrabar resolution, and +1 bar latency stress testing.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, CSV_BIQUOTE_M1, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from research_10_signals_daily import (
    _atr_array,
    _ema_array,
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    _simulate_trade_outcome,
    load_m5_csv,
    summarize_trades,
)


def inspect_biquote_m1_archive() -> dict:
    """Honest inspection of genuine Biquote M1 CSV depth & microstructure feasibility."""
    if not CSV_BIQUOTE_M1.exists():
        return {"exists": False, "bars": 0}
    rows = []
    with CSV_BIQUOTE_M1.open("r", encoding="utf-8", errors="replace") as f:
        r = csv.DictReader(f)
        for row in r:
            try:
                ts = int(float(row.get("timestamp_sec") or row.get("timestamp") or 0))
                if ts > 10_000_000_000:
                    ts //= 1000
                o = float(row["open"])
                h = float(row["high"])
                l = float(row["low"])
                c = float(row["close"])
                v = float(row.get("volume") or row.get("tick_volume") or 0.0)
                rows.append((ts, o, h, l, c, v))
            except Exception:
                continue
    if not rows:
        return {"exists": True, "bars": 0}
    rows.sort(key=lambda x: x[0])
    oldest = datetime.fromtimestamp(rows[0][0], tz=timezone.utc).isoformat()
    newest = datetime.fromtimestamp(rows[-1][0], tz=timezone.utc).isoformat()
    span_hours = round((rows[-1][0] - rows[0][0]) / 3600.0, 2)
    avg_rng = round(sum(x[2] - x[3] for x in rows) / len(rows), 3)
    # Count 1m micro-impulse bars > $1.20 body with efficiency >= 0.70
    m1_impulses = sum(1 for x in rows if abs(x[4] - x[1]) >= 1.20 and (abs(x[4] - x[1]) / max(1e-6, x[2] - x[3])) >= 0.70)
    return {
        "exists": True,
        "bars": len(rows),
        "oldest_utc": oldest,
        "newest_utc": newest,
        "span_hours": span_hours,
        "avg_m1_range_usd": avg_rng,
        "m1_clean_impulses_observed": m1_impulses,
        "multi_month_backtest_feasible": False,
        "data_limitation_note": f"Genuine Biquote M1 archive covers only {span_hours} hours ({len(rows)} bars); multi-month M1 historical validation requires continued genuine collection (no synthetic M1 fabricated).",
    }


def evaluate_v2_portfolio(m5, *, is_split: bool = False):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)
    m5_e20 = _ema_array(m5["close"], 20)
    m5_atr = _atr_array(m5["high"], m5["low"], m5["close"], 14)

    asian_bounds = defaultdict(lambda: [None, None])
    for i, ts in enumerate(m5["time"]):
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if 0 <= dt.hour <= 6:
            d = dt.date().isoformat()
            b = asian_bounds[d]
            b[0] = m5["high"][i] if b[0] is None else max(b[0], m5["high"][i])
            b[1] = m5["low"][i] if b[1] is None else min(b[1], m5["low"][i])

    active_days_all = sorted({datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat() for ts in m5["time"]})
    mid_day = active_days_all[len(active_days_all) // 2] if is_split and len(active_days_all) > 1 else None

    sleeves = (
        "S1_M5_DISP_ACTIVE",
        "V2_M5_DISP_CONT_STRUCTURAL",
        "V2_LONDON_SWEEP_RECLAIM",
        "V2_NY_MOMENTUM_PULLBACK",
        "V2_BREAKOUT_ANTICIPATION_LIMIT",
        "V2_VOL_ADAPTIVE_PULLBACK",
    )
    cooldown = {s: -1 for s in sleeves}
    trades = {s: [] for s in sleeves}
    trades_lat = {s: [] for s in sleeves}
    router_trades = []
    router_cd = -1

    n = len(m5["close"])
    for i in range(250, n - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        hr = dt.hour
        d_str = dt.date().isoformat()
        is_oos = bool(mid_day and d_str >= mid_day)

        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue

        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
        atr5 = m5_atr[i]
        e20_5 = m5_e20[i]
        if atr5 is None or e20_5 is None or atr5 <= 0:
            continue

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
        rng = max(1e-6, h - l)
        body = abs(c - o)
        eff = body / rng

        cands = {}

        # 1. Baseline S1
        if 7 <= hr <= 20 and i >= cooldown["S1_M5_DISP_ACTIVE"]:
            m5_slice = {k: m5[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
            c1 = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
            if c1:
                cands["S1_M5_DISP_ACTIVE"] = {
                    "side": c1["side"], "entry": float(c1["entry"]), "sl": float(c1["sl"]), "tp": float(c1["tp2"]),
                    "order_type": "LIMIT", "limit_bars": int(c1.get("limit_bars") or 4),
                }

        # 2. V2_M5_DISP_CONT_STRUCTURAL: structural 6-bar swing SL + 40% retrace limit entry during NY/London overlap (07-17 UTC)
        if 7 <= hr <= 17 and i >= cooldown["V2_M5_DISP_CONT_STRUCTURAL"] and eff >= 0.60 and rvol15 >= 1.10:
            swing_lo = min(m5["low"][i - 6 : i + 1]) - 0.50
            swing_hi = max(m5["high"][i - 6 : i + 1]) + 0.50
            if h1_tr == "BULL" and c > o and body >= 0.25 * atr_1h and c > max(m5["high"][i - 4 : i]):
                ent = round(c - 0.40 * body, 2)
                risk = max(2.50, ent - swing_lo)
                if risk <= 0.90 * atr_1h:
                    cands["V2_M5_DISP_CONT_STRUCTURAL"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}
            elif h1_tr == "BEAR" and c < o and body >= 0.25 * atr_1h and c < min(m5["low"][i - 4 : i]):
                ent = round(c + 0.40 * body, 2)
                risk = max(2.50, swing_hi - ent)
                if risk <= 0.90 * atr_1h:
                    cands["V2_M5_DISP_CONT_STRUCTURAL"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}

        # 3. V2_LONDON_SWEEP_RECLAIM: 07:00-11:55 UTC Asian range sweep + reclaim + limit entry
        if 7 <= hr <= 11 and i >= cooldown["V2_LONDON_SWEEP_RECLAIM"] and eff >= 0.50:
            ahi, alo = asian_bounds.get(d_str, [None, None])
            if ahi is not None and alo is not None and (ahi - alo) >= 4.0:
                if l <= alo - 0.80 and c > alo and c > o:
                    ent = round(c - 0.35 * body, 2)
                    sl_p = min(l - 0.50, ent - max(2.80, 1.2 * atr5))
                    risk = ent - sl_p
                    if 2.5 <= risk <= 0.85 * atr_1h:
                        cands["V2_LONDON_SWEEP_RECLAIM"] = {"side": "BUY", "entry": ent, "sl": round(sl_p, 2), "tp": round(ent + 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}
                elif h >= ahi + 0.80 and c < ahi and c < o:
                    ent = round(c + 0.35 * body, 2)
                    sl_p = max(h + 0.50, ent + max(2.80, 1.2 * atr5))
                    risk = sl_p - ent
                    if 2.5 <= risk <= 0.85 * atr_1h:
                        cands["V2_LONDON_SWEEP_RECLAIM"] = {"side": "SELL", "entry": ent, "sl": round(sl_p, 2), "tp": round(ent - 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}

        # 4. V2_NY_MOMENTUM_PULLBACK: 12:30-16:30 UTC aligned with H1 ADX>=22 & limit retrace to M5 EMA20
        if ((hr == 12 and dt.minute >= 30) or (13 <= hr <= 16)) and i >= cooldown["V2_NY_MOMENTUM_PULLBACK"] and adx_1h >= 22.0 and eff >= 0.55:
            risk = min(0.75 * atr_1h, max(2.50, 1.45 * atr5))
            if h1_tr == "BULL" and l <= e20_5 + 0.2 * atr5 and c > o and c > e20_5:
                ent = round(c - 0.30 * body, 2)
                cands["V2_NY_MOMENTUM_PULLBACK"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 3}
            elif h1_tr == "BEAR" and h >= e20_5 - 0.2 * atr5 and c < o and c < e20_5:
                ent = round(c + 0.30 * body, 2)
                cands["V2_NY_MOMENTUM_PULLBACK"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 3}

        # 5. V2_BREAKOUT_ANTICIPATION_LIMIT: tight 6-bar squeeze precedes clean breakout + limit retest
        if 7 <= hr <= 18 and i >= cooldown["V2_BREAKOUT_ANTICIPATION_LIMIT"]:
            box_hi = max(m5["high"][i - 7 : i])
            box_lo = min(m5["low"][i - 7 : i])
            if (box_hi - box_lo) <= 0.65 * atr_1h and eff >= 0.62 and rvol15 >= 1.15:
                if h1_tr == "BULL" and c > box_hi and c > o:
                    ent = round(box_hi + 0.15, 2)
                    risk = min(0.70 * atr_1h, max(2.50, box_hi - box_lo + 0.50))
                    cands["V2_BREAKOUT_ANTICIPATION_LIMIT"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}
                elif h1_tr == "BEAR" and c < box_lo and c < o:
                    ent = round(box_lo - 0.15, 2)
                    risk = min(0.70 * atr_1h, max(2.50, box_hi - box_lo + 0.50))
                    cands["V2_BREAKOUT_ANTICIPATION_LIMIT"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 4}

        # 6. V2_VOL_ADAPTIVE_PULLBACK: ATR-ratio volatility scaling with limit entry
        if 7 <= hr <= 20 and i >= cooldown["V2_VOL_ADAPTIVE_PULLBACK"] and 0.6 <= (atr5 / max(1.0, atr_1h / 3.0)) <= 2.2:
            risk = min(0.80 * atr_1h, max(2.80, 1.6 * atr5))
            if adx_1h >= 24.0 and h1_tr == "BULL" and m5["close"][i - 1] < m5["open"][i - 1] and c > o and c > m5["high"][i - 1] and eff >= 0.58:
                ent = round(c - 0.35 * body, 2)
                cands["V2_VOL_ADAPTIVE_PULLBACK"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 3}
            elif adx_1h >= 24.0 and h1_tr == "BEAR" and m5["close"][i - 1] > m5["open"][i - 1] and c < o and c < m5["low"][i - 1] and eff >= 0.58:
                ent = round(c + 0.35 * body, 2)
                cands["V2_VOL_ADAPTIVE_PULLBACK"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "order_type": "LIMIT", "limit_bars": 3}

        for sid, cand in cands.items():
            sim = _simulate_trade_outcome(m5, i + 1, cand["side"], cand["entry"], cand["sl"], cand["tp"], cand["order_type"], cand["limit_bars"], latency_shift=0)
            if sim is None:
                continue
            net_r, exit_idx = sim
            trades[sid].append({"day": d_str, "is_oos": is_oos, "net_r": round(net_r, 4)})
            cooldown[sid] = max(cooldown[sid], exit_idx + 2)
            sim_l = _simulate_trade_outcome(m5, i + 1, cand["side"], cand["entry"], cand["sl"], cand["tp"], cand["order_type"], cand["limit_bars"], latency_shift=1)
            if sim_l is not None:
                trades_lat[sid].append({"day": d_str, "is_oos": is_oos, "net_r": round(sim_l[0], 4)})

        # Regime-Adaptive Router: pick single best priority route per bar (no forced trades)
        if i >= router_cd:
            priority = ("S1_M5_DISP_ACTIVE", "V2_LONDON_SWEEP_RECLAIM", "V2_NY_MOMENTUM_PULLBACK", "V2_BREAKOUT_ANTICIPATION_LIMIT")
            for p_sid in priority:
                if p_sid in cands:
                    cand = cands[p_sid]
                    sim_r = _simulate_trade_outcome(m5, i + 1, cand["side"], cand["entry"], cand["sl"], cand["tp"], cand["order_type"], cand["limit_bars"], latency_shift=0)
                    if sim_r is not None:
                        router_trades.append({"day": d_str, "is_oos": is_oos, "net_r": round(sim_r[0], 4)})
                        router_cd = sim_r[1] + 2
                        break

    def _summarize(filter_fn, days_cnt):
        out = {}
        comb_all = []
        comb_pos_is = []
        for s in sleeves:
            t_s = [t for t in trades[s] if filter_fn(t)]
            t_l = [t for t in trades_lat[s] if filter_fn(t)]
            out[s] = {
                "normal": summarize_trades(t_s, days_cnt),
                "latency_plus_1_bar": summarize_trades(t_l, days_cnt),
            }
            comb_all.extend(t_s)
            if s in ("S1_M5_DISP_ACTIVE", "V2_M5_DISP_CONT_STRUCTURAL", "V2_LONDON_SWEEP_RECLAIM"):
                comb_pos_is.extend(t_s)
        out["V2_REGIME_ADAPTIVE_ROUTER"] = summarize_trades([t for t in router_trades if filter_fn(t)], days_cnt)
        out["COMBINED_ALL_6_V2_SLEEVES"] = summarize_trades(comb_all, days_cnt)
        out["COMBINED_CORE_3_SLEEVES"] = summarize_trades(comb_pos_is, days_cnt)
        return out

    if not is_split:
        return {"active_days": len(active_days_all), "results": _summarize(lambda _t: True, len(active_days_all))}
    is_days = sum(1 for d in active_days_all if d < mid_day)
    oos_days = sum(1 for d in active_days_all if d >= mid_day)
    return {
        "split_date_utc": mid_day,
        "IS": _summarize(lambda t: not t["is_oos"], is_days),
        "OOS": _summarize(lambda t: t["is_oos"], oos_days),
    }


def main():
    m1_info = inspect_biquote_m1_archive()
    print("BIQUOTE_M1:", m1_info)
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))

    res_18m = evaluate_v2_portfolio(m5_18m, is_split=True)
    res_40d = evaluate_v2_portfolio(m5_40d, is_split=False)

    oos_all = res_18m["OOS"]["COMBINED_ALL_6_V2_SLEEVES"]
    oos_router = res_18m["OOS"]["V2_REGIME_ADAPTIVE_ROUTER"]
    target_met = bool(oos_all["signals_per_active_day"] >= 8.0 and oos_all["profit_factor"] >= 1.15 and oos_all["expectancy_r"] > 0.0)

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "m1_archive_status": m1_info,
        "HISTORICAL_18M": res_18m,
        "RECENT_40D": res_40d,
        "v2_verdict": {
            "target_8_to_12_daily_signals_safely_achievable": target_met,
            "all_6_v2_oos_sig_per_day": oos_all["signals_per_active_day"],
            "all_6_v2_oos_pf": oos_all["profit_factor"],
            "all_6_v2_oos_net_r": oos_all["net_r"],
            "router_oos_sig_per_day": oos_router["signals_per_active_day"],
            "router_oos_pf": oos_router["profit_factor"],
            "router_oos_net_r": oos_router["net_r"],
        },
    }
    out_p = LOGS_DIR / "daily_10_signal_v2.json"
    out_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("WROTE:", out_p)
    print("18M_OOS ALL_6_V2:", oos_all)
    print("18M_OOS ROUTER:", oos_router)
    print("RECENT_40D ROUTER:", res_40d["results"]["V2_REGIME_ADAPTIVE_ROUTER"])
    print("TARGET_8_12_ACHIEVABLE:", target_met)


if __name__ == "__main__":
    main()
