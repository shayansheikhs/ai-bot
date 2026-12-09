"""
SMC Chart API (v4): dashboard ke 'SMC Chart' tab ke liye candles + SMC objects.
Sab objects desk ke apne data source (MT5 / paper web / demo) aur apni logic se bante hain.
Fail closed: data na mile to error, kabhi fake candles nahi.
"""
import threading
import time
from datetime import datetime, timezone

import agent_3_smc_structure as a3
import smc_extras as ex

TF_MAP = {"1m": "M1", "5m": "M5", "15m": "M15", "1h": "H1", "1H": "H1", "4h": "H4", "4H": "H4",
          "1d": "D1", "d": "D1", "D": "D1", "h1": "H1", "h4": "H4", "d1": "D1",
          "M1": "M1", "M5": "M5", "M15": "M15", "H1": "H1", "H4": "H4", "D1": "D1"}
TF_SEC = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}


def _ema_val(values, period):
    if not values or len(values) < period:
        return None
    k = 2.0 / (period + 1.0)
    e = sum(float(v) for v in values[:period]) / float(period)
    for v in values[period:]:
        e = float(v) * k + e * (1.0 - k)
    return e


def _m5_rejection_flags(m5):
    opens = (m5 or {}).get("open") or []
    highs = (m5 or {}).get("high") or []
    lows = (m5 or {}).get("low") or []
    closes = (m5 or {}).get("close") or []
    if len(closes) < 2:
        return False, False, None
    o, h, l, c = float(opens[-1]), float(highs[-1]), float(lows[-1]), float(closes[-1])
    rng = max(h - l, 0.01)
    body = abs(c - o)
    upper_wick = max(0.0, h - max(o, c))
    lower_wick = max(0.0, min(o, c) - l)
    bear_reject = (c < o) and ((body / rng >= 0.35) or (upper_wick / rng >= 0.35))
    bull_reject = (c > o) and ((body / rng >= 0.35) or (lower_wick / rng >= 0.35))
    return bear_reject, bull_reject, {"o": round(o, 2), "h": round(h, 2), "l": round(l, 2), "c": round(c, 2)}


def build_conditional_scenarios(source, m15_candles=None, fvgs_m15=None, tk=None):
    """
    Build live data-driven Scenario A (Pullback SELL) & Scenario B (Confirmation BUY)
    from live Biquote/MT5 tick, M5, M15, and H1 structure. Advisory only (never places orders).
    """
    if source is None:
        return []
    try:
        tk = tk if isinstance(tk, dict) else (source.get_tick() or {})
        m5 = source.get_rates("M5", 120) or {}
        m15 = m15_candles if (m15_candles and len(m15_candles.get("close") or []) >= 20) else (source.get_rates("M15", 120) or {})
        h1 = source.get_rates("H1", 120) or {}
    except Exception:
        return []

    m5_cl = [float(x) for x in (m5.get("close") or [])]
    m15_op = [float(x) for x in (m15.get("open") or [])]
    m15_cl = [float(x) for x in (m15.get("close") or [])]
    m15_hi = [float(x) for x in (m15.get("high") or [])]
    m15_lo = [float(x) for x in (m15.get("low") or [])]
    h1_cl = [float(x) for x in (h1.get("close") or [])]
    if len(m5_cl) < 20 or len(m15_cl) < 20 or len(h1_cl) < 20:
        return []

    bid = tk.get("bid")
    ask = tk.get("ask")
    if bid is not None and ask is not None:
        mid = round((float(bid) + float(ask)) / 2.0, 2)
        spread = round(max(0.0, float(ask) - float(bid)), 2)
    else:
        mid = round(m5_cl[-1], 2)
        spread = 0.0

    m5_hi = [float(x) for x in (m5.get("high") or [])]
    m5_lo = [float(x) for x in (m5.get("low") or [])]
    atr_m5 = max(1.5, _atr(m5, 14) or 4.0)
    atr_m15 = max(3.0, _atr(m15, 14) or 8.0)
    m5_e50 = _ema_val(m5_cl, 50)
    m5_e200 = _ema_val(m5_cl, 200) if len(m5_cl) >= 200 else None
    m15_e20 = _ema_val(m15_cl, 20) or mid
    m15_e50 = _ema_val(m15_cl, 50) or m15_e20
    m15_e200 = _ema_val(m15_cl, 200) if len(m15_cl) >= 200 else None
    h1_e20 = _ema_val(h1_cl, 20)
    h1_e50 = _ema_val(h1_cl, 50)
    h1_bias = "BULL" if (h1_e20 and h1_e50 and h1_e20 > h1_e50) else ("BEAR" if (h1_e20 and h1_e50 and h1_e20 < h1_e50) else "NEUTRAL")

    sw_hi12 = max(m15_hi[-12:])
    sw_lo12 = min(m15_lo[-12:])
    hi_24 = max(m15_hi[-24:]) if len(m15_hi) >= 24 else sw_hi12
    m5_lo12 = min(m5_lo[-12:])
    last_m15_close = round(m15_cl[-1], 2)
    last_m15_open = round(m15_op[-1], 2) if m15_op else last_m15_close
    m5_times = m5.get("time") or []
    bar_t = int(m5_times[-1]) if m5_times else int(time.time())

    # RVOL 15m (safe if tick_volume is 0)
    vols15 = [float(v) for v in (m15.get("vol") or m15.get("tick_volume") or [])]
    rvol15 = None
    if len(vols15) >= 21:
        avg20 = sum(vols15[-21:-1]) / 20.0
        if avg20 > 0 and vols15[-1] >= 0:
            rvol15 = round(vols15[-1] / avg20, 2)
    rvol_ok = True if rvol15 is None else (rvol15 >= 0.70)
    rvol_strong = True if rvol15 is None else (rvol15 >= 1.0)
    low_vol_note = f" (Low-Vol RVOL {rvol15:.2f}x — Caution)" if (rvol15 is not None and 0.70 <= rvol15 < 1.0) else ""

    # Nearest active Bearish FVG on M15 at or above current mid
    if fvgs_m15 is None:
        fvgs_m15 = find_fvgs(m15, _atr(m15, 14))
    bear_fvgs = sorted(
        [f for f in (fvgs_m15 or []) if not f.get("mitigated") and f.get("side") == "SELL" and float(f.get("top", 0)) >= mid - 1.0],
        key=lambda f: float(f.get("bottom", 0)),
    )
    near_bear_fvg = bear_fvgs[0] if bear_fvgs else None
    local_bear_fvg = near_bear_fvg if (near_bear_fvg and float(near_bear_fvg["bottom"]) <= mid + 15.0) else None

    bear_reject, bull_reject, last_m5_ohlc = _m5_rejection_flags(m5)

    # --- Scenario A: Pullback SELL (local resistance anchored; SL capped <= max($12, 2.2*ATR_M5)) ---
    anchors_sell = [x for x in (m15_e20, m5_e50, float(local_bear_fvg["bottom"]) if local_bear_fvg else None) if x is not None and x >= mid - 4.0]
    sell_anchor = sum(anchors_sell) / len(anchors_sell) if anchors_sell else max(m15_e20, mid + atr_m5)
    sell_low = round(sell_anchor - 0.75, 2)
    sell_high = round(max(sell_low + 2.20, float(local_bear_fvg["bottom"]) if local_bear_fvg else sell_anchor + 1.50), 2)
    if sell_high - sell_low > 4.50:
        sell_high = round(sell_low + 4.00, 2)

    inval_candidates = [m15_e50, sell_high + 2.50]
    if local_bear_fvg:
        inval_candidates.append(float(local_bear_fvg["top"]) + 0.35)
    if m5_e200 and m5_e200 > sell_high and m5_e200 - sell_high <= 12.0:
        inval_candidates.append(m5_e200)
    sell_inval = round(max(inval_candidates) + 0.50, 2)
    sell_sl = round(max(sell_inval + 1.50, sell_high + max(4.50, 0.90 * atr_m5)), 2)
    max_sell_sl = round(sell_high + max(12.0, 2.2 * atr_m5), 2)
    if sell_sl > max_sell_sl:
        sell_sl = max_sell_sl
        sell_inval = round(min(sell_inval, sell_sl - 1.50), 2)

    sell_risk_min = round(max(1.0, sell_sl - sell_high), 2)
    sell_risk_max = round(max(1.0, sell_sl - sell_low), 2)
    sell_tp1 = round(min(sw_lo12, sell_low - 1.8 * sell_risk_min), 2)
    demand_floors = [x for x in (h1_e50, m15_e200) if x is not None and x < sell_tp1 - 4.0]
    sell_tp2 = round(max(demand_floors) + 1.50, 2) if demand_floors else round(sell_low - 3.2 * sell_risk_min, 2)
    if sell_tp2 >= sell_tp1 - 2.0:
        sell_tp2 = round(sell_tp1 - max(6.0, sell_risk_min * 1.2), 2)

    sell_dist = round(max(0.0, sell_low - mid), 2) if mid < sell_low else (0.0 if mid <= sell_high else round(mid - sell_high, 2))
    in_sell_zone = (sell_low - 0.50) <= mid <= (sell_high + 0.50)
    tapped_sell_zone = (
        (last_m5_ohlc is not None)
        and (last_m5_ohlc["h"] >= sell_low - 0.50)
        and (last_m5_ohlc["c"] < sell_low)
        and ((sell_low - last_m5_ohlc["c"]) <= 3.50)
        and (mid >= sell_low - 4.00)
    )

    if last_m15_close > sell_inval:
        sell_status = "INVALIDATED"
        sell_verdict = f"CANCEL SELL — M15 close (${last_m15_close:.2f}) > invalidation (${sell_inval:.2f})"
    elif (in_sell_zone or tapped_sell_zone) and bear_reject and rvol_ok:
        sell_status = "TRIGGER_READY"
        tap_lbl = "Zone tap + " if (tapped_sell_zone and not in_sell_zone) else "Zone + "
        sell_verdict = f"ENTRY READY (CAUTION) — {tap_lbl}M5 bearish rejection confirmed{low_vol_note}"
    elif in_sell_zone:
        sell_status = "AT_ZONE_WAIT_CONFIRM"
        wait_bits = []
        if not bear_reject:
            wait_bits.append("M5 bearish rejection")
        if rvol15 is not None and not rvol_ok:
            wait_bits.append(f"RVOL15 >= 0.70 (now {rvol15:.2f}x)")
        sell_verdict = f"IN SELL ZONE — Wait {' & '.join(wait_bits) or 'candle close'}"
    elif mid > sell_high:
        sell_status = "ABOVE_ZONE_CAUTION"
        sell_verdict = f"PRICE ABOVE ZONE (+${sell_dist:.2f}) — Wait M15 reject below ${sell_inval:.2f}"
    else:
        sell_status = "WATCHING"
        sell_verdict = f"WAIT — Price ${sell_dist:.2f} below zone (${sell_low:.2f}–${sell_high:.2f})"

    zone_parts_a = [f"M15 EMA20 ${m15_e20:.2f}"]
    if m5_e50:
        zone_parts_a.append(f"M5 EMA50 ${m5_e50:.2f}")
    if local_bear_fvg:
        zone_parts_a.append(f"M15 Bear FVG ${local_bear_fvg['bottom']:.2f}–${local_bear_fvg['top']:.2f}")

    scen_a = {
        "id": "SCENARIO_A_PULLBACK_SELL",
        "title": "Scenario A — Pullback SELL",
        "side": "SELL",
        "bias_tag": "Counter-H1 Scalp · High Caution" if h1_bias == "BULL" else f"H1 {h1_bias}-Aligned",
        "status": sell_status,
        "trigger_rule": f"Bounce to ${sell_low:.2f}–${sell_high:.2f} + M5 bearish rejection" + (" (RVOL15 >= 0.70 + zone tap/close)" if rvol15 is not None else " (zone tap/close)"),
        "zone_basis": " + ".join(zone_parts_a),
        "zone_low": sell_low,
        "zone_high": sell_high,
        "sl": sell_sl,
        "tp1": sell_tp1,
        "tp2": sell_tp2,
        "invalidation": sell_inval,
        "invalidation_rule": f"M15 close > ${sell_inval:.2f} cancels SELL",
        "partial_rule": "55% partial at TP1 + SL breakeven",
        "risk_min": sell_risk_min,
        "risk_max": sell_risk_max,
        "rr_tp1": round((sell_low - sell_tp1) / sell_risk_min, 2),
        "rr_tp2": round((sell_low - sell_tp2) / sell_risk_min, 2),
        "distance_usd": sell_dist,
        "rvol15": rvol15,
        "rvol_ok": rvol_ok,
        "rvol_strong": rvol_strong,
        "m5_confirm_ok": bear_reject,
        "verdict": sell_verdict,
        "live_mid": mid,
        "spread": spread,
        "h1_bias": h1_bias,
        "bar_time_sec": bar_t,
        "last_m5": last_m5_ohlc,
    }

    # --- Scenario B: Confirmation BUY (decoupled from distant FVGs; never confirm on red dump candles) ---
    demand_low = round(min(m5_lo12, sw_lo12), 2)
    demand_high = round(demand_low + 2.50, 2)
    local_fvg_top = float(local_bear_fvg["top"]) if (local_bear_fvg and float(local_bear_fvg["top"]) <= mid + 12.0) else None
    prev_m15_hi = max(m15_hi[-10:-1]) if len(m15_hi) >= 10 else sw_hi12
    local_res_cands = [x for x in (m15_e50, h1_e20, local_fvg_top) if x is not None]
    confirm_close = round((max(local_res_cands) + 0.50) if local_res_cands else (mid + atr_m5), 2)
    if prev_m15_hi <= confirm_close + 6.0:
        confirm_close = round(max(confirm_close, prev_m15_hi + 0.30), 2)
    if confirm_close > mid + 15.0:
        confirm_close = round(min(confirm_close, max(m15_e50, h1_e20 or m15_e50) + 0.50), 2)
    if (sw_hi12 - last_m15_close >= atr_m15) and (last_m15_close < last_m15_open):
        confirm_close = round(max(confirm_close, last_m15_close + 0.55 * atr_m15), 2)

    m5_red_dump = False
    if last_m5_ohlc is not None:
        m5_o, m5_h, m5_l, m5_c = last_m5_ohlc["o"], last_m5_ohlc["h"], last_m5_ohlc["l"], last_m5_ohlc["c"]
        m5_body_drop = max(0.0, m5_o - m5_c)
        m5_rng = max(0.01, m5_h - m5_l)
        m5_hi2 = max(m5_hi[-2:]) if len(m5_hi) >= 2 else m5_h
        if (
            (m5_body_drop >= max(5.0, 0.75 * atr_m5) and (m5_body_drop / m5_rng) >= 0.50)
            or ((m5_o - mid) >= max(6.0, 0.85 * atr_m5))
            or (m5_c < m5_o and (m5_hi2 - mid) >= max(14.0, 1.8 * atr_m5))
        ):
            m5_red_dump = True

    m15_confirmed_bull = (not m5_red_dump) and (last_m15_close > confirm_close) and (last_m15_close > last_m15_open) and (mid > confirm_close - 1.0)
    anchor_buy = max(m15_e20, m5_e50 or m15_e20)
    if m15_confirmed_bull:
        anchor_buy = min(anchor_buy, mid - 1.20)
    else:
        anchor_buy = min(anchor_buy, confirm_close - 1.75)
    buy_low = round(max(demand_high + 1.50, anchor_buy - 1.25), 2)
    buy_high = round(min(confirm_close + 0.50, buy_low + 2.50), 2)
    if buy_high <= buy_low:
        buy_low = round(confirm_close - 4.00, 2)
        buy_high = round(confirm_close - 1.50, 2)

    buy_sl = round(min(demand_low - 1.00, buy_low - max(6.50, 1.3 * atr_m5)), 2)
    # Keep SL tightly bounded near swing low so risk sits in crisp $6-$12 range when possible
    if buy_low - buy_sl > max(12.0, 2.2 * atr_m5):
        buy_sl = round(buy_low - max(8.50, 1.5 * atr_m5), 2)

    buy_risk_min = round(max(1.0, buy_low - buy_sl), 2)
    buy_risk_max = round(max(1.0, buy_high - buy_sl), 2)
    buy_tp1 = round(max(confirm_close + 4.0, buy_high + 1.4 * buy_risk_min), 2)
    buy_tp2 = round(max(buy_tp1 + 10.0, hi_24), 2)
    buy_inval = round(demand_low - 1.50, 2)

    in_buy_zone = (buy_low - 0.50) <= mid <= (buy_high + 0.50)
    tapped_buy_zone = (
        (last_m5_ohlc is not None)
        and (last_m5_ohlc["l"] <= buy_high + 0.50)
        and (last_m5_ohlc["c"] > buy_high)
        and ((last_m5_ohlc["c"] - buy_high) <= 3.50)
        and (mid <= buy_high + 4.00)
    )
    dist_to_confirm = round(max(0.0, confirm_close - mid), 2)

    if mid < buy_inval:
        buy_status = "DEMAND_BROKEN"
        buy_verdict = f"DEMAND BROKEN (< ${buy_inval:.2f}) — Wait new base before BUY"
    elif m15_confirmed_bull and (in_buy_zone or tapped_buy_zone) and bull_reject and rvol_ok:
        buy_status = "TRIGGER_READY"
        tap_b = "zone tap & pullback" if (tapped_buy_zone and not in_buy_zone) else "pullback in zone"
        buy_verdict = f"BUY READY — M15 confirmed > ${confirm_close:.2f} & {tap_b}{low_vol_note}"
    elif m15_confirmed_bull:
        buy_status = "CONFIRMED_WAIT_PULLBACK"
        buy_verdict = f"M15 CONFIRMED > ${confirm_close:.2f} — Wait pullback to ${buy_low:.2f}–${buy_high:.2f}"
    elif m5_red_dump:
        buy_status = "WATCHING"
        buy_verdict = f"WAIT (M5 RED DUMP GUARD) — Sharp M5 selloff active; wait new base & M15 close > ${confirm_close:.2f}"
    else:
        buy_status = "WATCHING"
        buy_verdict = f"WAIT — Need hold ${demand_low:.2f} & M15 close > ${confirm_close:.2f} (${dist_to_confirm:.2f} away)"

    scen_b = {
        "id": "SCENARIO_B_CONFIRMATION_BUY",
        "title": "Scenario B — Confirmation BUY",
        "side": "BUY",
        "bias_tag": "H1 Trend-Aligned · Higher Prob" if h1_bias == "BULL" else f"Reversal BUY · H1 {h1_bias}",
        "status": buy_status,
        "trigger_rule": f"Hold ${demand_low:.2f}–${demand_high:.2f} & M15 close > ${confirm_close:.2f}; pullback ${buy_low:.2f}–${buy_high:.2f} (RVOL15 >= 0.70 + tap/close)",
        "zone_basis": f"Broken M15 EMA20/Resistance retest after M15 close > ${confirm_close:.2f}",
        "demand_low": demand_low,
        "demand_high": demand_high,
        "confirm_m15_close": confirm_close,
        "zone_low": buy_low,
        "zone_high": buy_high,
        "sl": buy_sl,
        "tp1": buy_tp1,
        "tp2": buy_tp2,
        "invalidation": buy_inval,
        "invalidation_rule": f"Break below demand ${buy_inval:.2f} invalidates reversal",
        "partial_rule": "55% partial at TP1 + SL breakeven",
        "risk_min": buy_risk_min,
        "risk_max": buy_risk_max,
        "rr_tp1": round((buy_tp1 - buy_high) / buy_risk_max, 2),
        "rr_tp2": round((buy_tp2 - buy_high) / buy_risk_max, 2),
        "distance_usd": dist_to_confirm if not m15_confirmed_bull else round(max(0.0, mid - buy_high), 2),
        "rvol15": rvol15,
        "rvol_ok": rvol_ok,
        "rvol_strong": rvol_strong,
        "m5_confirm_ok": m15_confirmed_bull and bull_reject,
        "m5_red_dump_guard": m5_red_dump,
        "verdict": buy_verdict,
        "live_mid": mid,
        "spread": spread,
        "h1_bias": h1_bias,
        "bar_time_sec": bar_t,
        "last_m5": last_m5_ohlc,
    }
    return [scen_a, scen_b]


def _atr(c, p=14):
    tr = []
    for i in range(1, len(c["close"])):
        h, l, pc = c["high"][i], c["low"][i], c["close"][i - 1]
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
    tr = tr[-p:]
    return sum(tr) / len(tr) if tr else 0.0


def find_swings(c, k=2):
    hi, lo, out = c["high"], c["low"], []
    for i in range(k, len(hi) - k):
        win_h = hi[i - k:i] + hi[i + 1:i + k + 1]
        win_l = lo[i - k:i] + lo[i + 1:i + k + 1]
        if all(hi[i] > x for x in win_h):
            out.append({"i": i, "type": "high", "price": hi[i]})
        if all(lo[i] < x for x in win_l):
            out.append({"i": i, "type": "low", "price": lo[i]})
    return out


def find_structure(c, swings):
    """BOS/CHoCH: close ne last confirmed swing toda. Trend ke khilaf pehla break = CHoCH, warna BOS."""
    events, trend = [], 0
    last_h = last_l = None
    sw_by_conf = {}
    for s in swings:
        sw_by_conf.setdefault(s["i"] + 2, []).append(s)  # fractal 2 bar baad confirm hota hai
    for j in range(len(c["close"])):
        for s in sw_by_conf.get(j, []):
            if s["type"] == "high":
                last_h = dict(s, used=False)
            else:
                last_l = dict(s, used=False)
        cl = c["close"][j]
        if last_h and not last_h["used"] and j > last_h["i"] and cl > last_h["price"]:
            kind = "CHoCH" if trend == -1 else "BOS"
            events.append({"kind": kind, "side": "BUY", "from_i": last_h["i"], "to_i": j, "price": last_h["price"]})
            last_h["used"], trend = True, 1
        if last_l and not last_l["used"] and j > last_l["i"] and cl < last_l["price"]:
            kind = "CHoCH" if trend == 1 else "BOS"
            events.append({"kind": kind, "side": "SELL", "from_i": last_l["i"], "to_i": j, "price": last_l["price"]})
            last_l["used"], trend = True, -1
    return events


def find_fvgs(c, atr, keep_mitigated=False, max_n=12):
    n, out = len(c["close"]), []
    min_size = 0.05 * (atr or 0)
    for i in range(2, n):
        if c["low"][i] > c["high"][i - 2] and c["low"][i] - c["high"][i - 2] >= min_size:
            top, bot, side = c["low"][i], c["high"][i - 2], "BUY"
            mit_i = next((j for j in range(i + 1, n) if c["low"][j] <= bot), None)
            filled = mit_i is not None
        elif c["high"][i] < c["low"][i - 2] and c["low"][i - 2] - c["high"][i] >= min_size:
            top, bot, side = c["low"][i - 2], c["high"][i], "SELL"
            mit_i = next((j for j in range(i + 1, n) if c["high"][j] >= top), None)
            filled = mit_i is not None
        else:
            continue
        if filled and not keep_mitigated:
            continue
        out.append({"side": side, "from_i": i - 2, "top": round(top, 2), "bottom": round(bot, 2), "mitigated": filled,
                    "mit_i": mit_i})
    return out[-max_n:]


def find_obs(c, events, max_n=8):
    """Har BOS/CHoCH ke liye desk ka find_order_block (aakhri opposite candle before displacement)."""
    n, out, seen = len(c["close"]), [], set()
    for e in events:
        # FIX: OB sirf break candle se PEHLE (max_idx); box asli OB candle se shuru (pehle break candle se)
        ob = a3.find_order_block(c, e["side"], max(1, e["from_i"]), e["to_i"], max_idx=e["to_i"] - 1)
        if not ob.get("ob_found"):
            continue
        key = (ob["ob_top"], ob["ob_bottom"])
        if key in seen:
            continue
        seen.add(key)
        after = range(e["to_i"] + 1, n)
        if e["side"] == "BUY":
            mit_i = next((j for j in after if c["low"][j] <= ob["ob_bottom"]), None)
        else:
            mit_i = next((j for j in after if c["high"][j] >= ob["ob_top"]), None)
        out.append({"side": e["side"], "from_i": ob.get("ob_idx", e["to_i"]), "break_i": e["to_i"], "top": ob["ob_top"], "bottom": ob["ob_bottom"],
                    "mitigated": mit_i is not None, "mit_i": mit_i})
    return out[-max_n:]


def _plan_from_audit(r):
    if not r:
        return None
    s3, s4 = r.get("agent_3") or {}, r.get("agent_4") or {}
    side = r.get("side")
    zone = None
    if s3.get("fvg_found") and s3.get("fvg_top"):
        zone = {"type": "FVG", "top": s3["fvg_top"], "bottom": s3["fvg_bottom"]}
    elif s3.get("ob_found") and s3.get("ob_top"):
        zone = {"type": "OB", "top": s3["ob_top"], "bottom": s3["ob_bottom"]}
    return {
        "side": side, "approved": bool(r.get("approved")), "status": r.get("decision"),
        "grade": r.get("grade"), "zone": zone,
        "entry": s4.get("entry"), "sl": s4.get("sl"), "tp1": s4.get("tp1"), "tp2": s4.get("tp2"),
        "tp3": s4.get("tp3"), "units": s4.get("units"),
        "order_type": s4.get("order_type"), "plan_type": s4.get("plan_type"),
        "risk_note": s4.get("status_reason") if s4 and not s4.get("risk_pass", True) else None,
        "sweep_extreme": s3.get("sweep_extreme"), "sweep_time": s3.get("sweep_bar_time"),
        "sweep_reason": s3.get("sweep_reason"), "mss_level": s3.get("mss_level"),
        "mss_confirmed": s3.get("mss_confirmed"),
        "trend_4h_detailed": s3.get("trend_4h_detailed"),
        "candidate_zones": s3.get("candidate_zones", []),
        "zone_audit_summary": s3.get("zone_audit_summary"),
        "data_quality_block": r.get("data_quality_block"),   # delayed/proxy feed: plan live actionable nahi
    }


def plan_text(p):
    if not p:
        return None
    z = p.get("zone")
    zs = f"{z['bottom']}-{z['top']} ({z['type']}) zone me aaye to entry" if z else "zone abhi nahi"
    lv = f"Entry {p['entry']} | SL {p['sl']} | TP1 {p['tp1']} | TP2 {p['tp2']}" if p.get("entry") else "levels abhi nahi"
    cf = p.get("confluence")
    cs = f" | Confluence {cf['score']}/{cf['total']}" if cf else ""
    return f"{p['side']}: price {zs} | {lv}{cs} | Status: {p.get('status')}"


_live_cache = {}
_live_lock = threading.Lock()


def live_bar(source, tf="15m"):
    """Halka endpoint: abhi ki forming candle + bid/ask. Scan lock nahi leta. Source ka get_forming_bar ho to
    wahi (MT5: copy_rates_from_pos 0,1 + tick), warna tick se per-TF bar banate hain (web source)."""
    tfk = TF_MAP.get(tf)
    if not tfk:
        return {"ok": False, "error": f"Unknown TF {tf}"}
    if source is None:
        return {"ok": False, "error": "Data source connected nahi"}
    if hasattr(source, "get_forming_bar"):
        b = source.get_forming_bar(tfk)
        if not b:
            return {"ok": False, "error": "Forming bar nahi mila"}
        return {"ok": True, "tf": tfk, "bar": {k: b[k] for k in ("time", "open", "high", "low", "close")},
                "bars": [{k: x[k] for k in ("time", "open", "high", "low", "close")} for x in (b.get("bars") or [])],
                "feed": b.get("feed"), "bid": b.get("bid"), "ask": b.get("ask"), "server_utc": int(time.time())}
    tk = source.get_tick() or {}
    bid = tk.get("bid")
    if not bid:
        return {"ok": False, "error": "Tick nahi mila"}
    sec = TF_SEC[tfk]
    bt = int(time.time()) // sec * sec
    with _live_lock:
        key = (id(source), tfk)
        c = _live_cache.get(key)
        if not c or c["time"] != bt:
            o = c["close"] if c and c["time"] < bt else bid
            c = {"time": bt, "open": o, "high": max(o, bid), "low": min(o, bid), "close": bid}
        c["close"] = bid
        c["high"], c["low"] = max(c["high"], bid), min(c["low"], bid)
        _live_cache[key] = c
        bar = dict(c)
    return {"ok": True, "tf": tfk, "bar": bar, "bid": bid, "ask": tk.get("ask"), "server_utc": int(time.time())}


def build_chart(source, tf="15m", audit_buy=None, audit_sell=None, n=300):
    tfk = TF_MAP.get(tf)
    if not tfk:
        return {"ok": False, "error": f"Unknown TF {tf}"}
    if source is None:
        return {"ok": False, "error": "Data source connected nahi"}
    c = source.get_rates(tfk, n)
    if not c or len(c.get("close", [])) < 10:
        return {"ok": False, "error": f"{tfk} candles nahi mile (fail closed)"}
    t = c["time"]
    T = lambda i: int(t[max(0, min(i, len(t) - 1))])
    atr = _atr(c)
    swings = find_swings(c)
    events = find_structure(c, swings)
    fvgs = find_fvgs(c, atr)
    obs = find_obs(c, events)

    m15 = c if tfk == "M15" else source.get_rates("M15", 300)
    liq = a3.get_major_liquidity_levels(m15) if m15 else {}
    wk = a3.get_weekly_levels(source) or {}
    eq = a3.find_equal_highs_lows(m15) if m15 else {}
    levels = []
    for key, label in (("asia_high", "Asian H"), ("asia_low", "Asian L"), ("prev_asia_high", "Prev Asian H"),
                       ("prev_asia_low", "Prev Asian L"), ("pdh", "PDH"), ("pdl", "PDL")):
        if liq.get(key) is not None:
            levels.append({"kind": "asia" if "asia" in key else "pd", "label": label, "price": liq[key]})
    for key, label in (("pwh", "PWH"), ("pwl", "PWL")):
        if wk.get(key) is not None:
            levels.append({"kind": "pw", "label": label, "price": wk[key]})
    for key, label in (("eqh", "EQH"), ("eql", "EQL")):
        if eq.get(key) is not None:
            levels.append({"kind": "eq", "label": label, "price": eq[key]})

    plans = [p for p in (_plan_from_audit(audit_buy), _plan_from_audit(audit_sell)) if p]
    sweeps = []
    for p in plans:
        if p.get("sweep_time") and p.get("sweep_extreme"):
            st = int(p["sweep_time"]) // TF_SEC[tfk] * TF_SEC[tfk]
            sweeps.append({"time": st, "price": p["sweep_extreme"], "side": p["side"],
                           "text": "Sweep " + ("SSL" if p["side"] == "BUY" else "BSL")})
    pd_mid = None
    a = (audit_buy or audit_sell or {}).get("agent_3") or {}
    if a.get("range_high_1h") and a.get("range_low_1h"):
        pd_mid = {"high": a["range_high_1h"], "low": a["range_low_1h"],
                  "mid": round((a["range_high_1h"] + a["range_low_1h"]) / 2, 2)}
    else:
        rh, rl = max(c["high"][-48:]), min(c["low"][-48:])
        pd_mid = {"high": rh, "low": rl, "mid": round((rh + rl) / 2, 2), "approx": True}

    # ---- v5 extras ----
    tsec = TF_SEC[tfk]
    obs_all = find_obs(c, events, max_n=30)
    fvgs_all = find_fvgs(c, atr, keep_mitigated=True, max_n=200)
    trend = ex.trend_lines(c, swings, tsec)
    brk = ex.breaker_mitigation(c, obs_all)
    ote = ex.ote_zone(c, events, swings)
    pois = [x for x in fvgs + obs if not x.get("mitigated")]
    idm = ex.inducement(c, pois, find_swings(c, k=1))
    kz = ex.killzones(c, tsec)
    sess_lv, sess_sw = ex.session_levels(m15)
    opn = ex.opens(m15, None, wk.get("weekly_open"))
    ndogs = ex.ndog_nwog_zones(m15)
    fvgs_ext = a3.detect_fvgs_ifvgs_bpr(c, atr, tfk)
    ifvgs = [{"side": x["direction"], "t1": x["confirmed_time"], "t2": None, "top": x["zone_high"],
              "bottom": x["zone_low"], "ce": x["ce"], "status": x["status"]}
             for x in fvgs_ext.get("ifvgs", [])[-12:]]
    bprs = [{"side": x["direction"], "t1": x["confirmed_time"], "t2": None, "top": x["zone_high"],
             "bottom": x["zone_low"], "ce": x["ce"]}
            for x in fvgs_ext.get("bprs", [])[-8:]]
    voids = ex.liquidity_voids(c, fvgs_all)
    poc = ex.poc_levels(m15)
    htf = []
    if tsec < 3600:
        for htk in ("H1", "H4"):
            hc = source.get_rates(htk, 200)
            if not hc or len(hc["close"]) < 20:
                continue
            hatr = _atr(hc)
            for f in find_fvgs(hc, hatr, max_n=4):
                htf.append({"tf": htk, "type": "FVG", "side": f["side"], "t1": int(hc["time"][f["from_i"]]), "top": f["top"], "bottom": f["bottom"]})
            for o in find_obs(hc, find_structure(hc, find_swings(hc)), max_n=10):
                if not o["mitigated"]:
                    htf.append({"tf": htk, "type": "OB", "side": o["side"], "t1": int(hc["time"][o["from_i"]]), "top": o["top"], "bottom": o["bottom"]})
    now_m = datetime.now(timezone.utc); nm = now_m.hour * 60 + now_m.minute
    in_kz = any(a <= nm < b for name, a, b in ex._sessions() if name != "ASIAN")
    for p in plans:
        aud = audit_buy if p["side"] == "BUY" else audit_sell
        p["confluence"] = ex.confluence(p, (aud or {}).get("agent_3"), ote, poc, in_kz)

    fvgs_for_scen = fvgs if tfk == "M15" else (find_fvgs(m15, _atr(m15)) if m15 and len(m15.get("close") or []) >= 20 else [])
    conditional_scenarios = build_conditional_scenarios(source, m15_candles=m15, fvgs_m15=fvgs_for_scen)

    return {
        "trendlines": trend, "breakers": brk, "ote": ote, "inducement": idm, "killzones": kz,
        "session_levels": sess_lv, "session_sweeps": sess_sw, "opens": opn, "ndogs": ndogs, "voids": voids, "poc": poc,
        "htf": htf, "ifvgs": ifvgs, "bprs": bprs,
        "ok": True, "tf": tfk, "source": getattr(source, "name", "?"), "symbol": getattr(source, "symbol", "XAUUSD"),
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "candles": [{"time": T(i), "open": c["open"][i], "high": c["high"][i], "low": c["low"][i], "close": c["close"][i]}
                    for i in range(len(t))],
        "swings": [{"time": T(s["i"]), "type": s["type"], "price": s["price"]} for s in swings[-40:]],
        "structure": [{"kind": e["kind"], "side": e["side"], "t1": T(e["from_i"]), "t2": T(e["to_i"]), "price": e["price"]}
                      for e in events[-15:]],
        # t2 = mitigation candle (zone wahan khatam), None = abhi active (right edge tak)
        "fvgs": [dict(f, t1=T(f["from_i"]), t2=T(f["mit_i"]) if f.get("mit_i") is not None else None) for f in fvgs],
        "obs": [dict(o, t1=T(o["from_i"]), t2=T(o["mit_i"]) if o.get("mit_i") is not None else None) for o in obs],
        "levels": levels, "sweeps": sweeps, "premium_discount": pd_mid,
        "plans": [dict(p, text=plan_text(p)) for p in plans],
        "conditional_scenarios": conditional_scenarios,
        "data_quality": getattr(source, "data_quality", None),
        "plan_note": None if plans else "Abhi scan result nahi - pehla scan complete hone do",
    }
