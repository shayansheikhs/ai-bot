#!/usr/bin/env python3
"""
18-Month Historical Research & Walk-Forward Backtest Harness for live_entry_scanner.py
Data: Dukascopy XAUUSD M5 (2025-05-01 to 2026-11-16, ~135k candles)
Zero lookahead: strictly uses completed M15/H1/H4 bars at each M5 step; conservative SL-first fills; $0.30 spread.
"""
import csv
import math
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import indicators as ind
from replay_backtest import load_dukascopy_csv, _resample

DATA_CSV = os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
TZ_NY = ZoneInfo("America/New_York")
SPREAD = 0.30


def ema_series(values, n):
    out = [None] * len(values)
    if len(values) < n:
        return out
    k = 2.0 / (n + 1)
    e = sum(values[:n]) / n
    out[n - 1] = e
    for i in range(n, len(values)):
        e = values[i] * k + e * (1.0 - k)
        out[i] = e
    return out


def adx_series(high, low, close, n=14):
    length = len(close)
    out = [None] * length
    if length < 2 * n + 1:
        return out
    trs, pdm, mdm = [], [], []
    for i in range(1, length):
        tr = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        up = high[i] - high[i - 1]
        dn = low[i - 1] - low[i]
        trs.append(tr)
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
    sm_tr = sum(trs[:n])
    sm_p = sum(pdm[:n])
    sm_m = sum(mdm[:n])
    dx_vals = []
    for k in range(n - 1, len(trs)):
        if k > n - 1:
            sm_tr = sm_tr - (sm_tr / n) + trs[k]
            sm_p = sm_p - (sm_p / n) + pdm[k]
            sm_m = sm_m - (sm_m / n) + mdm[k]
        pdi = 100.0 * sm_p / sm_tr if sm_tr > 0 else 0.0
        mdi = 100.0 * sm_m / sm_tr if sm_tr > 0 else 0.0
        denom = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0
        dx_vals.append((k + 1, dx))
    if len(dx_vals) < n:
        return out
    adx_val = sum(x[1] for x in dx_vals[:n]) / n
    out[dx_vals[n - 1][0]] = adx_val
    for bar_i, dx in dx_vals[n:]:
        adx_val = (adx_val * (n - 1) + dx) / n
        out[bar_i] = adx_val
    return out


def rvol_series(vol, lookback=20):
    out = [None] * len(vol)
    if len(vol) < lookback + 1:
        return out
    s = sum(vol[:lookback])
    for i in range(lookback, len(vol)):
        avg = s / lookback
        out[i] = (vol[i] / avg) if avg > 0 else None
        s += vol[i] - vol[i - lookback]
    return out


def ny_session_of(ts_utc):
    dt = datetime.fromtimestamp(ts_utc, tz=timezone.utc).astimezone(TZ_NY)
    m = dt.hour * 60 + dt.minute
    wd = dt.weekday()
    if wd == 5 or (wd == 4 and m >= 17 * 60) or (wd == 6 and m < 18 * 60):
        return "WEEKEND", dt
    if 17 * 60 <= m < 18 * 60 + 15:
        return "ROLLOVER", dt
    if 20 * 60 <= m or m < 0:
        return "ASIAN", dt
    if 2 * 60 <= m < 5 * 60:
        return "LONDON", dt
    if 7 * 60 <= m < 10 * 60:
        return "NY_AM", dt
    if 10 * 60 <= m < 12 * 60:
        return "LONDON_CLOSE", dt
    if 13 * 60 + 30 <= m < 16 * 60:
        return "NY_PM", dt
    if 12 * 60 <= m < 13 * 60 + 30:
        return "NY_LUNCH", dt
    return "OFF", dt


def prepare_market():
    t0 = time.time()
    m5 = load_dukascopy_csv(DATA_CSV)
    m15 = _resample(m5, 15)
    h1 = _resample(m5, 60)
    h4 = _resample(m5, 240)

    # Precompute higher-timeframe indicators
    h4_e50 = ema_series(h4["close"], 50)
    h4_e200 = ema_series(h4["close"], 200)
    h4_trend = []
    for c, e50, e200 in zip(h4["close"], h4_e50, h4_e200):
        if e50 is None or e200 is None:
            h4_trend.append("NEUTRAL")
        elif c > e50 and e50 > e200:
            h4_trend.append("BULL")
        elif c < e50 and e50 < e200:
            h4_trend.append("BEAR")
        else:
            h4_trend.append("NEUTRAL")

    h1_atr = ind.atr_series(h1["high"], h1["low"], h1["close"], 14)
    h1_adx = adx_series(h1["high"], h1["low"], h1["close"], 14)
    h1_e50 = ema_series(h1["close"], 50)

    m15_rvol = rvol_series(m15["vol"], 20)
    m5_rvol = rvol_series(m5["vol"], 20)
    m5_atr = ind.atr_series(m5["high"], m5["low"], m5["close"], 14)
    m5_e20 = ema_series(m5["close"], 20)

    # Bar delta proxy on M15: (2*(c-l)/(h-l) - 1) * vol
    m15_delta = []
    for h, l, c, v in zip(m15["high"], m15["low"], m15["close"], m15["vol"]):
        rng = h - l
        pos = (2.0 * (c - l) / rng - 1.0) if rng > 1e-9 else 0.0
        m15_delta.append(pos * v)

    # Align strictly COMPLETED HTF indices to each M5 bar i (at close time = m5_time[i] + 300)
    n5 = len(m5["time"])
    m15_idx = [-1] * n5
    m15_just_closed = [False] * n5
    h1_idx = [-1] * n5
    h4_idx = [-1] * n5

    k15 = kh1 = kh4 = -1
    nm15, nh1, nh4 = len(m15["time"]), len(h1["time"]), len(h4["time"])
    prev_k15 = -1
    sessions = []
    day_ids = []
    for i in range(n5):
        close_t = m5["time"][i] + 300
        while k15 + 1 < nm15 and m15["time"][k15 + 1] + 900 <= close_t:
            k15 += 1
        while kh1 + 1 < nh1 and h1["time"][kh1 + 1] + 3600 <= close_t:
            kh1 += 1
        while kh4 + 1 < nh4 and h4["time"][kh4 + 1] + 14400 <= close_t:
            kh4 += 1
        m15_idx[i] = k15
        m15_just_closed[i] = (k15 != prev_k15 and k15 >= 0)
        prev_k15 = k15
        h1_idx[i] = kh1
        h4_idx[i] = kh4
        sess, dt_ny = ny_session_of(m5["time"][i])
        sessions.append(sess)
        # Trading day starts 18:00 NY
        shifted = dt_ny.timestamp() + 6 * 3600
        day_ids.append(int((dt_ny.toordinal() * 24 + dt_ny.hour + 6) // 24))

    print(f"Loaded & aligned {n5} M5 bars ({len(m15['time'])} M15, {nh1} H1, {nh4} H4) in {time.time()-t0:.2f}s")
    return {
        "m5": m5, "m15": m15, "h1": h1, "h4": h4,
        "h4_trend": h4_trend, "h1_atr": h1_atr, "h1_adx": h1_adx, "h1_e50": h1_e50,
        "m15_rvol": m15_rvol, "m15_delta": m15_delta, "m5_rvol": m5_rvol,
        "m5_atr": m5_atr, "m5_e20": m5_e20,
        "m15_idx": m15_idx, "m15_just_closed": m15_just_closed,
        "h1_idx": h1_idx, "h4_idx": h4_idx,
        "sessions": sessions, "day_ids": day_ids,
    }


def simulate_trade(m5, start_idx, side, entry, sl, cfg_sim):
    """
    Simulate trade starting at M5 bar start_idx.
    If cfg_sim['entry_mode'] == 'retrace', wait up to limit_bars for limit touch at `entry`.
    Conservative: SL checked BEFORE TP inside every bar. Deducts SPREAD ($0.30).
    """
    n5 = len(m5["close"])
    sl_dist = abs(entry - sl)
    if sl_dist <= 0.5:
        return None
    sgn = 1 if side == "BUY" else -1
    be_r = cfg_sim.get("be_r", 1.0)
    tp1_r = cfg_sim.get("tp1_r", 1.5)
    tp2_r = cfg_sim.get("tp2_r", 2.5)
    fixed_tp_r = cfg_sim.get("fixed_tp_r", None)
    partial_tp1 = cfg_sim.get("partial_tp1", 0.5 if fixed_tp_r is None else 1.0)
    trail_trig_r = cfg_sim.get("trail_trig_r", None)
    trail_lock_r = cfg_sim.get("trail_lock_r", 1.0)
    max_hold = cfg_sim.get("max_hold_bars", 144)  # 12h default timeout
    limit_bars = cfg_sim.get("limit_bars", 0)

    fill_idx = start_idx
    if limit_bars > 0:
        filled = False
        for j in range(start_idx, min(start_idx + limit_bars, n5)):
            # Cancel limit if stop level hit before fill
            if (side == "BUY" and m5["low"][j] <= sl) or (side == "SELL" and m5["high"][j] >= sl):
                return None
            if m5["low"][j] <= entry <= m5["high"][j]:
                fill_idx = j + 1  # conservative: cannot fill & hit same-bar TP earlier than close; start managing next bar
                filled = True
                break
        if not filled or fill_idx >= n5:
            return None

    tp1 = entry + sgn * (fixed_tp_r if fixed_tp_r else tp1_r) * sl_dist
    tp2 = entry + sgn * tp2_r * sl_dist
    be_px = entry + sgn * be_r * sl_dist if be_r else None
    trail_trig_px = entry + sgn * trail_trig_r * sl_dist if trail_trig_r else None
    trail_sl_px = entry + sgn * trail_lock_r * sl_dist if trail_trig_r else None

    cur_sl = sl
    rem_weight = 1.0
    realized_r = 0.0
    tp1_hit = False
    spread_r = SPREAD / sl_dist

    end_j = min(fill_idx + max_hold, n5)
    exit_idx = end_j - 1
    outcome = "TIMEOUT"

    for j in range(fill_idx, end_j):
        hi, lo, cl = m5["high"][j], m5["low"][j], m5["close"][j]
        # 1. Conservative SL check first
        if (side == "BUY" and lo <= cur_sl) or (side == "SELL" and hi >= cur_sl):
            exit_r = (cur_sl - entry) / sl_dist if side == "BUY" else (entry - cur_sl) / sl_dist
            realized_r += rem_weight * (exit_r - spread_r)
            exit_idx = j
            outcome = "BE" if abs(exit_r) < 0.05 else ("WIN" if realized_r > 0 else "LOSS")
            return {"r": realized_r, "exit_idx": exit_idx, "outcome": outcome, "sl_dist": sl_dist}

        # 2. Check fixed TP or TP1 partial
        if not tp1_hit and ((side == "BUY" and hi >= tp1) or (side == "SELL" and lo <= tp1)):
            tp_r_val = fixed_tp_r if fixed_tp_r else tp1_r
            realized_r += partial_tp1 * (tp_r_val - spread_r)
            rem_weight -= partial_tp1
            tp1_hit = True
            if rem_weight <= 1e-6:
                exit_idx = j
                return {"r": realized_r, "exit_idx": exit_idx, "outcome": "WIN", "sl_dist": sl_dist}
            if cfg_sim.get("move_be_on_tp1", True):
                cur_sl = entry  # zero-loss lock after TP1

        # 3. Check TP2
        if not fixed_tp_r and ((side == "BUY" and hi >= tp2) or (side == "SELL" and lo <= tp2)):
            realized_r += rem_weight * (tp2_r - spread_r)
            exit_idx = j
            return {"r": realized_r, "exit_idx": exit_idx, "outcome": "WIN", "sl_dist": sl_dist}

        # 4. Update BE / Trail at bar close for NEXT bars
        if be_px is not None:
            if (side == "BUY" and hi >= be_px) or (side == "SELL" and lo <= be_px):
                if (side == "BUY" and entry > cur_sl) or (side == "SELL" and entry < cur_sl):
                    cur_sl = entry
        if trail_trig_px is not None:
            if (side == "BUY" and hi >= trail_trig_px) or (side == "SELL" and lo <= trail_trig_px):
                if (side == "BUY" and trail_sl_px > cur_sl) or (side == "SELL" and trail_sl_px < cur_sl):
                    cur_sl = trail_sl_px

    # Timeout exit at last close
    last_c = m5["close"][exit_idx]
    close_r = ((last_c - entry) / sl_dist) if side == "BUY" else ((entry - last_c) / sl_dist)
    realized_r += rem_weight * (close_r - spread_r)
    return {"r": realized_r, "exit_idx": exit_idx, "outcome": "WIN" if realized_r > 0 else "LOSS", "sl_dist": sl_dist}


def calc_metrics(trades):
    if not trades:
        return {"n": 0, "win_pct": 0.0, "pf": 0.0, "total_r": 0.0, "avg_r": 0.0, "max_dd_r": 0.0}
    wins = sum(1 for t in trades if t["r"] > 0.05)
    gross_p = sum(t["r"] for t in trades if t["r"] > 0)
    gross_l = -sum(t["r"] for t in trades if t["r"] < 0)
    pf = (gross_p / gross_l) if gross_l > 0 else (99.0 if gross_p > 0 else 0.0)
    tot = sum(t["r"] for t in trades)
    eq = peak = dd = 0.0
    for t in trades:
        eq += t["r"]
        if eq > peak:
            peak = eq
        if peak - eq > dd:
            dd = peak - eq
    return {
        "n": len(trades),
        "win_pct": round(100.0 * wins / len(trades), 1),
        "pf": round(pf, 2),
        "total_r": round(tot, 2),
        "avg_r": round(tot / len(trades), 3),
        "max_dd_r": round(dd, 2),
    }


def near_century(px, side, buffer_usd):
    """Check if a $50 century wall sits within buffer_usd in the direction of the trade."""
    if buffer_usd <= 0:
        return False
    if side == "SELL":
        nxt = math.floor(px / 50.0) * 50.0
        return 0 <= (px - nxt) <= buffer_usd
    else:
        nxt = math.ceil(px / 50.0) * 50.0
        return 0 <= (nxt - px) <= buffer_usd


def run_strategy(mkt, cfg_sim):
    m5 = mkt["m5"]
    m15 = mkt["m15"]
    n5 = len(m5["close"])
    mid_idx = n5 // 2

    trades = []
    busy_until = -1
    last_trigger_bar = defaultdict(lambda: -999)
    day_losses = defaultdict(int)

    enabled = set(cfg_sim["triggers"])
    allowed_sess = set(cfg_sim.get("allowed_sessions", ("ASIAN", "LONDON", "NY_AM", "LONDON_CLOSE", "NY_PM", "NY_LUNCH", "OFF")))
    require_trend_4h = cfg_sim.get("require_trend_4h", True)
    allow_neutral_4h = cfg_sim.get("allow_neutral_4h", False)
    require_1h_ema = cfg_sim.get("require_1h_ema", False)
    min_adx_1h = cfg_sim.get("min_adx_1h", 0.0)
    min_rvol_15m = cfg_sim.get("min_rvol_15m", 0.0)
    min_rvol_5m = cfg_sim.get("min_rvol_5m", 0.0)
    require_cvd = cfg_sim.get("require_cvd", False)
    century_buf = cfg_sim.get("century_buffer", 0.0)
    max_day_losses = cfg_sim.get("max_day_losses", 99)
    cooldown_bars = cfg_sim.get("cooldown_bars", 6)  # 30 mins default
    entry_mode = cfg_sim.get("entry_mode", "market")  # market | retrace
    retrace_pct = cfg_sim.get("retrace_pct", 0.40)
    sl_mode = cfg_sim.get("sl_mode", "swing_cap")  # v2_buggy | swing_reject | atr_fixed
    min_sl_atr = cfg_sim.get("min_sl_atr", 0.50)
    max_sl_atr = cfg_sim.get("max_sl_atr", 1.35)
    atr_sl_mult = cfg_sim.get("atr_sl_mult", 1.2)
    m5_body_atr = cfg_sim.get("m5_body_atr", 0.28)
    m5_eff_min = cfg_sim.get("m5_eff_min", 0.55)
    delay_bars = cfg_sim.get("candle_delay_bars", 0)  # simulate 1-bar feed lag sensitivity

    for i in range(500, n5 - 15):
        if i <= busy_until:
            continue
        sess = mkt["sessions"][i]
        if sess == "WEEKEND" or sess == "ROLLOVER" or sess not in allowed_sess:
            continue
        d_id = mkt["day_ids"][i]
        if day_losses[d_id] >= max_day_losses:
            continue

        k15 = mkt["m15_idx"][i]
        kh1 = mkt["h1_idx"][i]
        kh4 = mkt["h4_idx"][i]
        if k15 < 25 or kh1 < 55 or kh4 < 205:
            continue

        trend4h = mkt["h4_trend"][kh4]
        atr1h = mkt["h1_atr"][kh1] or 15.0
        adx1h = mkt["h1_adx"][kh1] or 0.0
        e50_1h = mkt["h1_e50"][kh1]
        rvol15 = mkt["m15_rvol"][k15] or 1.0
        rvol5 = mkt["m5_rvol"][i] or 1.0
        cvd3 = mkt["m15_delta"][k15] + mkt["m15_delta"][k15 - 1] + mkt["m15_delta"][k15 - 2]

        o5, h5, l5, c5 = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
        rng5 = max(h5 - l5, 1e-6)
        body5 = abs(c5 - o5)
        eff5 = body5 / rng5
        prev_m5_low = min(m5["low"][i - 6:i])
        prev_m5_high = max(m5["high"][i - 6:i])
        true_swing_hi6 = max(m5["high"][i - 5:i + 1])
        true_swing_lo6 = min(m5["low"][i - 5:i + 1])

        cand = None  # (trigger_name, side, trigger_hi, trigger_lo, close_px, swing_ext)

        # --- M5 Triggers ---
        if "M5_FAST_SELL" in enabled and i - last_trigger_bar["M5_FAST_SELL"] >= cooldown_bars:
            min_b = max(4.5, m5_body_atr * atr1h) if cfg_sim.get("scale_body_atr") else 4.5
            if c5 < o5 and body5 >= min_b and eff5 >= m5_eff_min and c5 < prev_m5_low:
                sw = h5 if sl_mode == "v2_buggy" else true_swing_hi6
                cand = ("M5_FAST_SELL", "SELL", h5, l5, c5, sw)

        if cand is None and "M5_FAST_BUY" in enabled and i - last_trigger_bar["M5_FAST_BUY"] >= cooldown_bars:
            min_b = max(5.5, m5_body_atr * atr1h) if cfg_sim.get("scale_body_atr") else 5.5
            if c5 > o5 and body5 >= min_b and eff5 >= max(m5_eff_min, 0.60) and c5 > prev_m5_high:
                sw = l5 if sl_mode == "v2_buggy" else true_swing_lo6
                cand = ("M5_FAST_BUY", "BUY", h5, l5, c5, sw)

        if cand is None and "M5_SWEEP_SELL" in enabled and i - last_trigger_bar["M5_SWEEP_SELL"] >= cooldown_bars:
            if h5 > prev_m5_high and c5 < o5 and c5 <= h5 - 0.55 * rng5 and rng5 >= max(4.0, 0.25 * atr1h if cfg_sim.get("scale_body_atr") else 4.0):
                sw = h5 if sl_mode == "v2_buggy" else true_swing_hi6
                cand = ("M5_SWEEP_SELL", "SELL", h5, l5, c5, sw)

        if cand is None and "M5_SWEEP_BUY" in enabled and i - last_trigger_bar["M5_SWEEP_BUY"] >= cooldown_bars:
            if l5 < prev_m5_low and c5 > o5 and c5 >= l5 + 0.55 * rng5 and rng5 >= max(4.0, 0.25 * atr1h if cfg_sim.get("scale_body_atr") else 4.0):
                sw = l5 if sl_mode == "v2_buggy" else true_swing_lo6
                cand = ("M5_SWEEP_BUY", "BUY", h5, l5, c5, sw)

        # --- M15 Close Triggers ---
        if cand is None and mkt["m15_just_closed"][i]:
            mo, mh, ml, mc = m15["open"][k15], m15["high"][k15], m15["low"][k15], m15["close"][k15]
            mrng = max(mh - ml, 1e-6)
            mbody = abs(mc - mo)
            meff = mbody / mrng
            mprev_lo = min(m15["low"][k15 - 8:k15])
            mprev_hi = max(m15["high"][k15 - 8:k15])

            if "STAIR_STEP_SELL" in enabled and i - last_trigger_bar["STAIR_STEP_SELL"] >= cooldown_bars:
                c3_red = all(m15["close"][k15 - j] < m15["open"][k15 - j] for j in (0, 1, 2))
                c3_lh = m15["high"][k15] < m15["high"][k15 - 1] < m15["high"][k15 - 2]
                c3_drop = m15["open"][k15 - 2] - mc
                if c3_red and c3_lh and c3_drop >= max(6.0, 0.4 * atr1h if cfg_sim.get("scale_body_atr") else 6.0) and mc < mprev_lo:
                    cand = ("STAIR_STEP_SELL", "SELL", mh, ml, mc, m15["high"][k15 - 1])

            if cand is None and "STAIR_STEP_BUY" in enabled and i - last_trigger_bar["STAIR_STEP_BUY"] >= cooldown_bars:
                c3_grn = all(m15["close"][k15 - j] > m15["open"][k15 - j] for j in (0, 1, 2))
                c3_hl = m15["low"][k15] > m15["low"][k15 - 1] > m15["low"][k15 - 2]
                c3_rise = mc - m15["open"][k15 - 2]
                if c3_grn and c3_hl and c3_rise >= max(6.0, 0.4 * atr1h if cfg_sim.get("scale_body_atr") else 6.0) and mc > mprev_hi:
                    cand = ("STAIR_STEP_BUY", "BUY", mh, ml, mc, m15["low"][k15 - 1])

            if cand is None and "M15_DISP_SELL" in enabled and i - last_trigger_bar["M15_DISP_SELL"] >= cooldown_bars:
                if mc < mo and mbody >= max(0.60 * atr1h, 10.0) and meff >= 0.55 and mc < mprev_lo:
                    cand = ("M15_DISP_SELL", "SELL", mh, ml, mc, mh)

            if cand is None and "M15_DISP_BUY" in enabled and i - last_trigger_bar["M15_DISP_BUY"] >= cooldown_bars:
                if mc > mo and mbody >= max(0.60 * atr1h, 10.0) and meff >= 0.55 and mc > mprev_hi:
                    cand = ("M15_DISP_BUY", "BUY", mh, ml, mc, ml)

            if cand is None and "CLIMACTIC_V_BUY" in enabled and i - last_trigger_bar["CLIMACTIC_V_BUY"] >= cooldown_bars:
                if mc > mo and mbody >= max(0.70 * atr1h, 14.0) and meff >= 0.65 and mc > mprev_hi:
                    cand = ("CLIMACTIC_V_BUY", "BUY", mh, ml, mc, ml)

        # --- Dynamic M15 8-bar Breakdown/Breakout ---
        if cand is None and "DYNAMIC_BREAK_SELL" in enabled and i - last_trigger_bar["DYNAMIC_BREAK_SELL"] >= cooldown_bars * 2:
            m15_lo8 = min(m15["low"][k15 - 7:k15 + 1])
            m15_hi3 = max(m15["high"][k15 - 2:k15 + 1])
            if m5["close"][i - 1] > m15_lo8 - 1.50 and c5 <= m15_lo8 - 1.50:
                cand = ("DYNAMIC_BREAK_SELL", "SELL", h5, l5, c5, m15_hi3)

        if cand is None and "DYNAMIC_BREAK_BUY" in enabled and i - last_trigger_bar["DYNAMIC_BREAK_BUY"] >= cooldown_bars * 2:
            m15_hi8 = max(m15["high"][k15 - 7:k15 + 1])
            m15_lo3 = min(m15["low"][k15 - 2:k15 + 1])
            if m5["close"][i - 1] < m15_hi8 + 1.50 and c5 >= m15_hi8 + 1.50:
                cand = ("DYNAMIC_BREAK_BUY", "BUY", h5, l5, c5, m15_lo3)

        if cand is None:
            continue

        trig, side, t_hi, t_lo, t_cl, sw_ext = cand

        # --- Gate Filters ---
        # Trend filter (skip for CLIMACTIC_V_BUY unless explicitly set)
        if trig != "CLIMACTIC_V_BUY" or cfg_sim.get("filter_climactic_by_trend", False):
            if require_trend_4h:
                if allow_neutral_4h:
                    if (side == "BUY" and trend4h == "BEAR") or (side == "SELL" and trend4h == "BULL"):
                        continue
                else:
                    if (side == "BUY" and trend4h != "BULL") or (side == "SELL" and trend4h != "BEAR"):
                        continue
        if cfg_sim.get("block_unconstrained_v2_buy") is False and trig == "M5_FAST_BUY":
            pass  # intentionally allow in baseline to measure its bleed!
        elif require_1h_ema and e50_1h is not None:
            if (side == "BUY" and c5 < e50_1h) or (side == "SELL" and c5 > e50_1h):
                continue

        if adx1h < min_adx_1h:
            continue
        if rvol15 < min_rvol_15m:
            continue
        if rvol5 < min_rvol_5m:
            continue
        if require_cvd:
            if (side == "SELL" and cvd3 > 0) or (side == "BUY" and cvd3 < 0):
                continue
        if near_century(c5, side, century_buf):
            continue

        # Entry & SL computation
        fill_start = i + 1 + delay_bars
        if fill_start >= n5 - 5:
            continue

        if entry_mode == "retrace":
            # Pullback entry inside trigger candle body/range
            rng_t = max(t_hi - t_lo, 1.0)
            entry_px = (t_cl - retrace_pct * (t_cl - t_lo)) if side == "BUY" else (t_cl + retrace_pct * (t_hi - t_cl))
            sim_cfg = dict(cfg_sim, limit_bars=cfg_sim.get("limit_bars", 4))
        else:
            entry_px = m5["open"][fill_start]
            sim_cfg = dict(cfg_sim, limit_bars=0)

        if sl_mode == "atr_fixed":
            sl_dist = max(8.0, atr_sl_mult * atr1h)
            sl_px = entry_px - sl_dist if side == "BUY" else entry_px + sl_dist
        elif sl_mode == "swing_reject":
            raw_dist = ((entry_px - sw_ext) if side == "BUY" else (sw_ext - entry_px)) + 1.50
            min_d = max(5.0, min_sl_atr * atr1h)
            max_d = max(12.0, max_sl_atr * atr1h)
            if raw_dist > max_d:
                continue  # Reject chased entry instead of shrinking SL inside swing!
            sl_dist = max(raw_dist, min_d)
            sl_px = entry_px - sl_dist if side == "BUY" else entry_px + sl_dist
        else:  # v2_buggy: silently drops swing SL back to tight ATR if > 1.35 ATR
            base_sl = max(0.50 * atr1h, 6.5)
            raw = ((entry_px - sw_ext) if side == "BUY" else (sw_ext - entry_px)) + 1.50
            if 0 < raw <= 1.35 * atr1h:
                sl_dist = raw
            else:
                sl_dist = base_sl
            sl_px = entry_px - sl_dist if side == "BUY" else entry_px + sl_dist

        res = simulate_trade(m5, fill_start, side, entry_px, sl_px, sim_cfg)
        if res is None:
            continue

        last_trigger_bar[trig] = i
        busy_until = res["exit_idx"]
        if res["r"] < -0.1:
            day_losses[d_id] += 1
        elif res["r"] > 0.1:
            day_losses[d_id] = 0

        res["trig"] = trig
        res["side"] = side
        res["half"] = "H1" if i < mid_idx else "H2"
        trades.append(res)

    return trades


def summarize_variant(name, trades):
    all_m = calc_metrics(trades)
    h1_m = calc_metrics([t for t in trades if t["half"] == "H1"])
    h2_m = calc_metrics([t for t in trades if t["half"] == "H2"])
    print(f"{name:38s} | N={all_m['n']:4d} Win={all_m['win_pct']:4.1f}% PF={all_m['pf']:4.2f} TotR={all_m['total_r']:+7.2f} AvgR={all_m['avg_r']:+6.3f} DD={all_m['max_dd_r']:5.2f}R | H1: N={h1_m['n']:3d} PF={h1_m['pf']:4.2f} ({h1_m['total_r']:+6.2f}R) | H2: N={h2_m['n']:3d} PF={h2_m['pf']:4.2f} ({h2_m['total_r']:+6.2f}R)")
    return all_m, h1_m, h2_m


if __name__ == "__main__":
    mkt = prepare_market()

    # Baseline matching live_entry_scanner v2.0/v2.1 (where M5_FAST_BUY had no 4H trend check!)
    base_cfg = {
        "triggers": ["M5_FAST_SELL", "M5_FAST_BUY", "M5_SWEEP_SELL", "STAIR_STEP_SELL", "CLIMACTIC_V_BUY", "DYNAMIC_BREAK_SELL"],
        "require_trend_4h": True,
        "block_unconstrained_v2_buy": False,
        "sl_mode": "v2_buggy",
        "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
    }
    print("\n=== BASELINE (v2.0/v2.1 LIVE SCANNER LOGIC) ===")
    # Note: simulate v2.0 M5_FAST_BUY bug accurately by running M5_FAST_BUY without trend gate in custom pass or testing each trigger
    t_base = run_strategy(mkt, base_cfg)
    summarize_variant("Baseline (Symmetric 4H Gate)", t_base)
    by_t = defaultdict(list)
    for t in t_base:
        by_t[t["trig"]].append(t)
    for k, arr in sorted(by_t.items()):
        summarize_variant(f"  -> {k}", arr)

    # Now test Round 1 variants!
    variants = [
        ("R1A: Only M5+M15 Sell/Buy Sym, SwingRej", {
            "triggers": ["M5_FAST_SELL", "M5_FAST_BUY", "M5_SWEEP_SELL", "M5_SWEEP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.65, "max_sl_atr": 1.50,
            "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1B: R1A + scale_body_atr + RVOL>=1.2", {
            "triggers": ["M5_FAST_SELL", "M5_FAST_BUY", "M5_SWEEP_SELL", "M5_SWEEP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.65, "max_sl_atr": 1.50,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1C: R1B + Retrace 40% Entry (4 bars)", {
            "triggers": ["M5_FAST_SELL", "M5_FAST_BUY", "M5_SWEEP_SELL", "M5_SWEEP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.65, "max_sl_atr": 1.50,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 4,
            "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1D: M15_DISP + STAIR_STEP (No M5 noise)", {
            "triggers": ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1E: R1D + Retrace 40% (6 bars) + BE Off", {
            "triggers": ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "entry_mode": "retrace", "retrace_pct": 0.40, "limit_bars": 6,
            "be_r": None, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1F: Pure M5_SWEEP Sym + 4H + RVOL1.2", {
            "triggers": ["M5_SWEEP_SELL", "M5_SWEEP_BUY"],
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.60, "max_sl_atr": 1.40,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "be_r": 1.0, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1G: Best ICT Sessions (NY+ASIAN) + R1D", {
            "triggers": ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY"],
            "allowed_sessions": ("ASIAN", "NY_AM", "NY_PM"),
            "require_trend_4h": True, "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80,
            "scale_body_atr": True, "min_rvol_15m": 1.2,
            "be_r": None, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
        ("R1H: NY+ASIAN + CVD + Century$8 + R1D", {
            "triggers": ["M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL", "STAIR_STEP_BUY", "M5_SWEEP_SELL", "M5_SWEEP_BUY"],
            "allowed_sessions": ("ASIAN", "NY_AM", "NY_PM"),
            "require_trend_4h": True, "require_cvd": True, "century_buffer": 8.0,
            "sl_mode": "swing_reject", "min_sl_atr": 0.80, "max_sl_atr": 1.80,
            "scale_body_atr": True, "min_rvol_15m": 1.2, "max_day_losses": 2,
            "be_r": None, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.5,
        }),
    ]
    print("\n=== ROUND 1 RESEARCH VARIANTS ===")
    for name, c in variants:
        tr = run_strategy(mkt, c)
        summarize_variant(name, tr)
