"""
Empirical Feasibility Study: Multi-Strategy 8-12 Daily Unique Signals on XAU/USD.
Uses untouched CSV datasets in gold-fix/data/, strict causal bar alignment,
realistic Gold spread ($0.30 active / $0.60 Asian) + slippage ($0.15) + commission ($0.07),
SL-before-TP intrabar conservative resolution, IS vs OOS splitting, Recent-40D verification,
and +1 bar execution latency stress testing.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

from paths import GOLD_FIX_DIR as _GF_PATH, LOGS_DIR as _LOGS_PATH

GOLD_FIX_DIR = str(_GF_PATH)
LOGS_DIR = str(_LOGS_PATH)
os.makedirs(LOGS_DIR, exist_ok=True)

if GOLD_FIX_DIR not in sys.path:
    sys.path.insert(0, GOLD_FIX_DIR)

import agent_scalper as scap
import indicators as ind


SPREAD_ACTIVE = 0.30
SPREAD_ASIAN = 0.60
SLIPPAGE_USD = 0.15
COMMISSION_USD = 0.07


def load_m5_csv(path: str):
    times, opens, highs, lows, closes, vols = [], [], [], [], [], []
    with open(path, "r", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            ts = int(float(row["timestamp"]))
            if ts > 10_000_000_000:
                ts //= 1000
            o = float(row["open"])
            h = float(row["high"])
            l = float(row["low"])
            c = float(row["close"])
            v = float(row.get("volume") or 0.0)
            # Skip completely dead weekend placeholder bars (h == l and v == 0)
            if h <= l and v <= 0.0:
                continue
            times.append(ts)
            opens.append(o)
            highs.append(h)
            lows.append(l)
            closes.append(c)
            vols.append(max(1.0, v * 1000.0) if v < 10.0 else v)
    return {"time": times, "open": opens, "high": highs, "low": lows, "close": closes, "vol": vols}


def _ema_array(vals, period: int):
    n = len(vals)
    out = [None] * n
    if n < period:
        return out
    k = 2.0 / (period + 1)
    ema = sum(vals[:period]) / period
    out[period - 1] = ema
    for i in range(period, n):
        ema = vals[i] * k + ema * (1.0 - k)
        out[i] = ema
    return out


def _atr_array(highs, lows, closes, period: int = 14):
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    trs = [highs[0] - lows[0]]
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    atr_v = sum(trs[1 : period + 1]) / period
    out[period] = atr_v
    for i in range(period + 1, n):
        atr_v = (atr_v * (period - 1) + trs[i]) / period
        out[i] = atr_v
    return out


def _resample_causal(m5, bucket_sec: int):
    """Build higher TF bars and map each closed M5 index -> list boundary in resampled arrays."""
    t_list, o_list, h_list, l_list, c_list, v_list = [], [], [], [], [], []
    m5_to_htf_closed_count = [0] * len(m5["time"])

    cur_b = None
    co = ch = cl = cc = cv = 0.0
    for i, ts in enumerate(m5["time"]):
        b = (ts // bucket_sec) * bucket_sec
        if cur_b is None:
            cur_b = b
            co = m5["open"][i]
            ch = m5["high"][i]
            cl = m5["low"][i]
            cc = m5["close"][i]
            cv = m5["vol"][i]
        elif b != cur_b:
            t_list.append(cur_b)
            o_list.append(co)
            h_list.append(ch)
            l_list.append(cl)
            c_list.append(cc)
            v_list.append(cv)
            cur_b = b
            co = m5["open"][i]
            ch = m5["high"][i]
            cl = m5["low"][i]
            cc = m5["close"][i]
            cv = m5["vol"][i]
        else:
            if m5["high"][i] > ch:
                ch = m5["high"][i]
            if m5["low"][i] < cl:
                cl = m5["low"][i]
            cc = m5["close"][i]
            cv += m5["vol"][i]
        m5_to_htf_closed_count[i] = len(t_list)

    if cur_b is not None:
        t_list.append(cur_b)
        o_list.append(co)
        h_list.append(ch)
        l_list.append(cl)
        c_list.append(cc)
        v_list.append(cv)

    bars = {"time": t_list, "open": o_list, "high": h_list, "low": l_list, "close": c_list, "vol": v_list}
    return bars, m5_to_htf_closed_count


def _precompute_h1_context(h1):
    n = len(h1["close"])
    e20 = _ema_array(h1["close"], 20)
    e50 = _ema_array(h1["close"], 50)
    atr1 = _atr_array(h1["high"], h1["low"], h1["close"], 14)
    adx1 = [None] * n
    for i in range(30, n):
        # Compute periodic ADX fast every bar or exact slice
        res = ind.adx(h1["high"][max(0, i - 60) : i + 1], h1["low"][max(0, i - 60) : i + 1], h1["close"][max(0, i - 60) : i + 1], 14)
        adx1[i] = res.get("adx") if isinstance(res, dict) else res
    trend = ["NEUTRAL"] * n
    for i in range(50, n):
        if e20[i] is not None and e50[i] is not None:
            if e20[i] > e50[i]:
                trend[i] = "BULL"
            elif e20[i] < e50[i]:
                trend[i] = "BEAR"
    return trend, atr1, adx1


def _precompute_h4_context(h4):
    n = len(h4["close"])
    e50 = _ema_array(h4["close"], 50)
    e200 = _ema_array(h4["close"], 200)
    trend = ["NEUTRAL"] * n
    for i in range(200, n):
        if e50[i] is not None and e200[i] is not None:
            if e50[i] > e200[i]:
                trend[i] = "BULL"
            elif e50[i] < e200[i]:
                trend[i] = "BEAR"
    return trend


def _trade_cost_usd(ts_utc: int) -> float:
    hr = datetime.fromtimestamp(ts_utc, tz=timezone.utc).hour
    spread = SPREAD_ACTIVE if 7 <= hr <= 20 else SPREAD_ASIAN
    return spread + 2.0 * SLIPPAGE_USD + COMMISSION_USD


def _simulate_trade_outcome(m5, start_bar: int, side: str, entry: float, sl: float, tp: float, order_type: str, limit_bars: int, latency_shift: int = 0):
    """Conservative causal intrabar simulation (SL evaluated before TP on ambiguous bars)."""
    n = len(m5["close"])
    i0 = start_bar + latency_shift
    if i0 >= n - 1:
        return None
    risk = abs(entry - sl)
    if risk < 1.50:
        return None

    filled_idx = None
    actual_entry = entry
    if order_type == "LIMIT" and latency_shift == 0:
        for k in range(i0, min(n, i0 + max(1, limit_bars))):
            lo = m5["low"][k]
            hi = m5["high"][k]
            if lo <= entry <= hi:
                filled_idx = k
                break
        if filled_idx is None:
            return None  # Expired unfilled
    else:
        # Latency shift or market entry uses delayed bar open
        filled_idx = i0
        actual_entry = float(m5["open"][i0])
        risk = abs(actual_entry - sl)
        if risk < 1.50:
            return None
        if (side == "BUY" and (actual_entry <= sl or tp <= actual_entry)) or (side == "SELL" and (actual_entry >= sl or tp >= actual_entry)):
            return None

    cost_r = _trade_cost_usd(m5["time"][filled_idx]) / risk
    max_hold = min(n, filled_idx + 72)  # max 6 hours
    for k in range(filled_idx, max_hold):
        lo = m5["low"][k]
        hi = m5["high"][k]
        if side == "BUY":
            if lo <= sl:
                return -1.0 - cost_r, k
            if hi >= tp:
                return ((tp - actual_entry) / risk) - cost_r, k
        else:
            if hi >= sl:
                return -1.0 - cost_r, k
            if lo <= tp:
                return ((actual_entry - tp) / risk) - cost_r, k
    exit_c = m5["close"][max_hold - 1]
    raw_r = (exit_c - actual_entry) / risk if side == "BUY" else (actual_entry - exit_c) / risk
    return raw_r - cost_r, max_hold - 1


def summarize_trades(trades, active_days: int):
    if not trades:
        return {
            "trades": 0,
            "signals_per_active_day": 0.0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "net_r": 0.0,
            "max_dd_r": 0.0,
            "max_losing_streak": 0,
        }
    wins = [t["net_r"] for t in trades if t["net_r"] > 0]
    losses = [t["net_r"] for t in trades if t["net_r"] <= 0]
    gw = sum(wins)
    gl = abs(sum(losses))
    pf = (gw / gl) if gl > 1e-9 else (99.0 if gw > 0 else 0.0)
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    streak = 0
    max_streak = 0
    for t in trades:
        r = t["net_r"]
        eq += r
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
        if r <= 0:
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 0
    return {
        "trades": len(trades),
        "signals_per_active_day": round(len(trades) / max(1, active_days), 2),
        "win_rate_pct": round(100.0 * len(wins) / len(trades), 2),
        "profit_factor": round(pf, 3),
        "expectancy_r": round(sum(t["net_r"] for t in trades) / len(trades), 4),
        "net_r": round(sum(t["net_r"] for t in trades), 2),
        "max_dd_r": round(max_dd, 2),
        "max_losing_streak": max_streak,
    }


def evaluate_dataset(name: str, m5, is_split: bool = False):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)

    h1_trend_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_trend_arr = _precompute_h4_context(h4)
    m5_e20 = _ema_array(m5["close"], 20)
    m5_atr = _atr_array(m5["high"], m5["low"], m5["close"], 14)

    # Precompute Asian session high/low by UTC date
    asian_bounds = defaultdict(lambda: [None, None])
    for i, ts in enumerate(m5["time"]):
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if 0 <= dt.hour <= 6:
            d = dt.date().isoformat()
            b = asian_bounds[d]
            hi = m5["high"][i]
            lo = m5["low"][i]
            b[0] = hi if b[0] is None else max(b[0], hi)
            b[1] = lo if b[1] is None else min(b[1], lo)

    active_days_all = sorted({datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat() for ts in m5["time"]})
    mid_day = active_days_all[len(active_days_all) // 2] if is_split and len(active_days_all) > 1 else None

    sleeves = ("S1_M5_DISP_ACTIVE", "S2_M5_EMA_PULLBACK", "S3_M5_RANGE_MEAN_REV", "S4_M15_SESSION_BREAK_RETEST", "S5_M5_SWEEP_RECLAIM_SCALP")
    cooldown = {s: -1 for s in sleeves}
    trades_by_sleeve = {s: [] for s in sleeves}
    trades_lat_by_sleeve = {s: [] for s in sleeves}

    n = len(m5["close"])
    for i in range(250, n - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        hr = dt.hour
        d_str = dt.date().isoformat()

        c_h1 = m5_to_h1[i]
        c_m15 = m5_to_m15[i]
        c_h4 = m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue

        h1_tr = h1_trend_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = h1_adx_arr[c_h1 - 1]
        h4_tr = h4_trend_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
        atr5 = m5_atr[i]
        e20_5 = m5_e20[i]
        if atr5 is None or e20_5 is None or atr5 <= 0:
            continue

        # 15m RVOL
        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
        rng = max(1e-6, h - l)
        body = abs(c - o)
        eff = body / rng

        candidates = {}

        # 1. Baseline Frozen S1_M5_DISP_ACTIVE (calls gold-fix function directly)
        if 7 <= hr <= 20 and i >= cooldown["S1_M5_DISP_ACTIVE"]:
            m5_slice = {
                "time": m5["time"][i - 15 : i + 1],
                "open": m5["open"][i - 15 : i + 1],
                "high": m5["high"][i - 15 : i + 1],
                "low": m5["low"][i - 15 : i + 1],
                "close": m5["close"][i - 15 : i + 1],
                "vol": m5["vol"][i - 15 : i + 1],
            }
            cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
            if cand:
                candidates["S1_M5_DISP_ACTIVE"] = {
                    "side": cand["side"],
                    "entry": float(cand["entry"]),
                    "sl": float(cand["sl"]),
                    "tp": float(cand["tp2"]),
                    "order_type": "LIMIT",
                    "limit_bars": int(cand.get("limit_bars") or 4),
                }

        # 2. S2_M5_EMA_PULLBACK: Trend continuation pullback to M5 EMA20
        if 7 <= hr <= 20 and i >= cooldown["S2_M5_EMA_PULLBACK"] and adx_1h is not None and adx_1h >= 22.0 and eff >= 0.55:
            sl_dist = min(0.75 * atr_1h, max(2.50, 1.35 * atr5))
            if h1_tr == "BULL" and l <= e20_5 + 0.15 * atr5 and c > o and c > e20_5 and c > m5["high"][i - 1]:
                candidates["S2_M5_EMA_PULLBACK"] = {
                    "side": "BUY", "entry": c, "sl": c - sl_dist, "tp": c + 2.0 * sl_dist,
                    "order_type": "MARKET", "limit_bars": 1,
                }
            elif h1_tr == "BEAR" and h >= e20_5 - 0.15 * atr5 and c < o and c < e20_5 and c < m5["low"][i - 1]:
                candidates["S2_M5_EMA_PULLBACK"] = {
                    "side": "SELL", "entry": c, "sl": c + sl_dist, "tp": c - 2.0 * sl_dist,
                    "order_type": "MARKET", "limit_bars": 1,
                }

        # 3. S3_M5_RANGE_MEAN_REV: Mean reversion fade when ADX_1H <= 22.0
        if 0 <= hr <= 23 and i >= cooldown["S3_M5_RANGE_MEAN_REV"] and adx_1h is not None and adx_1h <= 22.0:
            w = m5["close"][i - 20 : i]
            mu = sum(w) / len(w)
            sd = max(0.5, math.sqrt(sum((x - mu) ** 2 for x in w) / len(w)))
            sl_dist = min(0.70 * atr_1h, max(2.50, 1.3 * atr5))
            if l < mu - 2.0 * sd and c > mu - 1.5 * sd and c > o and eff >= 0.45:
                candidates["S3_M5_RANGE_MEAN_REV"] = {
                    "side": "BUY", "entry": c, "sl": c - sl_dist, "tp": c + 1.8 * sl_dist,
                    "order_type": "MARKET", "limit_bars": 1,
                }
            elif h > mu + 2.0 * sd and c < mu + 1.5 * sd and c < o and eff >= 0.45:
                candidates["S3_M5_RANGE_MEAN_REV"] = {
                    "side": "SELL", "entry": c, "sl": c + sl_dist, "tp": c - 1.8 * sl_dist,
                    "order_type": "MARKET", "limit_bars": 1,
                }

        # 4. S4_M15_SESSION_BREAK_RETEST: London/NY breakout retest of Asian box aligned with H1 trend
        if 7 <= hr <= 19 and i >= cooldown["S4_M15_SESSION_BREAK_RETEST"]:
            ahi, alo = asian_bounds.get(d_str, [None, None])
            if ahi is not None and alo is not None and (ahi - alo) >= 4.0:
                sl_dist = min(0.85 * atr_1h, max(3.00, 1.5 * atr5))
                if h1_tr == "BULL" and m5["close"][i - 1] > ahi and l <= ahi + 0.5 and c > ahi and c > o:
                    candidates["S4_M15_SESSION_BREAK_RETEST"] = {
                        "side": "BUY", "entry": c, "sl": c - sl_dist, "tp": c + 2.0 * sl_dist,
                        "order_type": "MARKET", "limit_bars": 1,
                    }
                elif h1_tr == "BEAR" and m5["close"][i - 1] < alo and h >= alo - 0.5 and c < alo and c < o:
                    candidates["S4_M15_SESSION_BREAK_RETEST"] = {
                        "side": "SELL", "entry": c, "sl": c + sl_dist, "tp": c - 2.0 * sl_dist,
                        "order_type": "MARKET", "limit_bars": 1,
                    }

        # 5. S5_M5_SWEEP_RECLAIM_SCALP: M5 12-bar liquidity sweep & immediate reclaim
        if 7 <= hr <= 20 and i >= cooldown["S5_M5_SWEEP_RECLAIM_SCALP"] and eff >= 0.48:
            prev_hi = max(m5["high"][i - 12 : i])
            prev_lo = min(m5["low"][i - 12 : i])
            sl_dist = min(0.75 * atr_1h, max(2.50, 1.3 * atr5))
            if l <= prev_lo - 0.60 and c > prev_lo and c > o and (h1_tr in ("BULL", "NEUTRAL")):
                candidates["S5_M5_SWEEP_RECLAIM_SCALP"] = {
                    "side": "BUY", "entry": c, "sl": min(l - 0.40, c - sl_dist), "tp": c + 2.0 * max(sl_dist, c - (l - 0.40)),
                    "order_type": "MARKET", "limit_bars": 1,
                }
            elif h >= prev_hi + 0.60 and c < prev_hi and c < o and (h1_tr in ("BEAR", "NEUTRAL")):
                sl_p = max(h + 0.40, c + sl_dist)
                candidates["S5_M5_SWEEP_RECLAIM_SCALP"] = {
                    "side": "SELL", "entry": c, "sl": sl_p, "tp": c - 2.0 * (sl_p - c),
                    "order_type": "MARKET", "limit_bars": 1,
                }

        for sid, cand in candidates.items():
            sim = _simulate_trade_outcome(m5, i + 1, cand["side"], cand["entry"], cand["sl"], cand["tp"], cand["order_type"], cand["limit_bars"], latency_shift=0)
            if sim is not None:
                net_r, exit_idx = sim
                trades_by_sleeve[sid].append({
                    "bar_idx": i,
                    "day": d_str,
                    "is_oos": bool(mid_day and d_str >= mid_day),
                    "strategy": sid,
                    "side": cand["side"],
                    "net_r": round(net_r, 4),
                    "exit_idx": exit_idx,
                })
                cooldown[sid] = max(cooldown[sid], exit_idx + 2)
                # +1 bar latency stress test on the exact detected setups
                sim_lat = _simulate_trade_outcome(m5, i + 1, cand["side"], cand["entry"], cand["sl"], cand["tp"], cand["order_type"], cand["limit_bars"], latency_shift=1)
                if sim_lat is not None:
                    trades_lat_by_sleeve[sid].append({
                        "bar_idx": i,
                        "day": d_str,
                        "is_oos": bool(mid_day and d_str >= mid_day),
                        "strategy": sid,
                        "net_r": round(sim_lat[0], 4),
                    })

    def _pack(sub_filter_fn, days_cnt):
        out = {}
        comb_active = []
        comb_all5 = []
        for sid in sleeves:
            tr = [t for t in trades_by_sleeve[sid] if sub_filter_fn(t)]
            tr_lat = [t for t in trades_lat_by_sleeve[sid] if sub_filter_fn(t)]
            out[sid] = {
                "baseline": summarize_trades(tr, days_cnt),
                "latency_plus_1_bar": summarize_trades(tr_lat, days_cnt),
            }
            if sid in ("S1_M5_DISP_ACTIVE", "S2_M5_EMA_PULLBACK", "S4_M15_SESSION_BREAK_RETEST", "S5_M5_SWEEP_RECLAIM_SCALP"):
                comb_active.extend(tr)
            comb_all5.extend(tr)
        comb_active.sort(key=lambda x: x["bar_idx"])
        comb_all5.sort(key=lambda x: x["bar_idx"])
        out["PORTFOLIO_A_ACTIVE_SESSION_4SLEEVE"] = summarize_trades(comb_active, days_cnt)
        out["PORTFOLIO_B_ALL_5_SLEEVES"] = summarize_trades(comb_all5, days_cnt)
        return out

    if not is_split:
        return {"active_trading_days": len(active_days_all), "results": _pack(lambda _t: True, len(active_days_all))}
    is_days = sum(1 for d in active_days_all if d < mid_day)
    oos_days = sum(1 for d in active_days_all if d >= mid_day)
    return {
        "split_date_utc": mid_day,
        "is_active_days": is_days,
        "oos_active_days": oos_days,
        "IS": _pack(lambda t: not t["is_oos"], is_days),
        "OOS": _pack(lambda t: t["is_oos"], oos_days),
    }


def main():
    p_18m = os.path.join(GOLD_FIX_DIR, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
    p_40d = os.path.join(GOLD_FIX_DIR, "data", "xauusd-m5-recent-40d.csv")

    print("Loading datasets...")
    m5_18m = load_m5_csv(p_18m)
    m5_40d = load_m5_csv(p_40d)
    print(f"Loaded active M5 bars: 18M={len(m5_18m['close'])}, RECENT_40D={len(m5_40d['close'])}")

    res_18m = evaluate_dataset("HISTORICAL_18M", m5_18m, is_split=True)
    res_40d = evaluate_dataset("RECENT_40D", m5_40d, is_split=False)

    oos_all5 = res_18m["OOS"]["PORTFOLIO_B_ALL_5_SLEEVES"]
    r40_all5 = res_40d["results"]["PORTFOLIO_B_ALL_5_SLEEVES"]
    oos_s1 = res_18m["OOS"]["S1_M5_DISP_ACTIVE"]["baseline"]

    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "cost_model": {
            "spread_active_usd": SPREAD_ACTIVE,
            "spread_asian_usd": SPREAD_ASIAN,
            "slippage_per_side_usd": SLIPPAGE_USD,
            "commission_usd": COMMISSION_USD,
            "intrabar_rule": "SL_BEFORE_TP_CONSERVATIVE",
        },
        "HISTORICAL_18M_IS_OOS": res_18m,
        "RECENT_40D": res_40d,
        "feasibility_verdict": {
            "baseline_s1_oos_signals_per_day": oos_s1["signals_per_active_day"],
            "baseline_s1_oos_pf": oos_s1["profit_factor"],
            "all_5_sleeves_oos_signals_per_day": oos_all5["signals_per_active_day"],
            "all_5_sleeves_oos_pf": oos_all5["profit_factor"],
            "all_5_sleeves_oos_expectancy_r": oos_all5["expectancy_r"],
            "all_5_sleeves_recent40d_signals_per_day": r40_all5["signals_per_active_day"],
            "all_5_sleeves_recent40d_pf": r40_all5["profit_factor"],
            "target_8_to_12_daily_signals_empirically_safe_now": bool(
                oos_all5["signals_per_active_day"] >= 8.0 and oos_all5["profit_factor"] >= 1.15 and oos_all5["expectancy_r"] > 0.0
            ),
        },
    }

    out_json = os.path.join(LOGS_DIR, "daily_10_signal_feasibility.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print("WROTE:", out_json)
    print("18M_OOS S1 baseline:", oos_s1)
    print("18M_OOS All-5:", oos_all5)
    print("RECENT_40D All-5:", r40_all5)
    print("TARGET_8_12_SAFE_NOW:", report["feasibility_verdict"]["target_8_to_12_daily_signals_empirically_safe_now"])


if __name__ == "__main__":
    main()
