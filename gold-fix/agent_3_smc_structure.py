"""
Agent 3: Multi-timeframe SMC Structure (gold)
  4H  : trend (EMA50/EMA200)                        -> side trend ke mutabiq honi chahiye
  1H  : dealing range premium/discount + ATR        -> BUY discount, SELL premium
  15m : liquidity sweep + reclaim, phir MSS, RVOL   -> entry trigger

Sab kuch CLOSED candles par. Koi data na mile to 'tradable': False (fail closed).
"""
from datetime import datetime, timezone
import gold_config as cfg
import time_utils as tu
from indicators import ema, atr, atr_series, rvol, rsi_series, adx, vwap, displacement_metrics
import orderflow


def _hm(s: str) -> int:
    h, m = map(int, s.split(":"))
    return h * 60 + m


def _resolve_profile(concept=None, profile=None):
    if profile in ("strict", "loose"):
        return profile
    profs = getattr(cfg, "DEFINITION_PROFILES", {}) or {}
    if concept and profs.get(concept) in ("strict", "loose"):
        return profs[concept]
    return getattr(cfg, "DEFINITION_PROFILE", "loose")


def evaluate_displacement(bars, idx, atr_val, profile=None):
    """
    Evaluate whether closed candle `idx` is an institutional displacement candle.
    strict: body >= 1.5 * ATR and body/range >= 0.6
    loose:  body >= 1.2 * ATR and body/range >= 0.6
    """
    if not bars or idx is None or idx < 0 or idx >= len(bars.get("close", [])):
        return {"is_displacement": False, "atr_mult": 0.0, "body_range_ratio": 0.0, "direction": "FLAT"}
    prof = _resolve_profile("displacement", profile)
    mult = float(getattr(cfg, "DISPLACEMENT_ATR_MULT_STRICT", 1.5) if prof == "strict"
                 else getattr(cfg, "DISPLACEMENT_ATR_MULT_LOOSE", 1.2))
    eff_min = float(getattr(cfg, "DISPLACEMENT_BODY_RANGE_MIN", 0.6))
    m = displacement_metrics(bars["open"][idx], bars["high"][idx], bars["low"][idx], bars["close"][idx], atr_val)
    m["is_displacement"] = bool(atr_val and atr_val > 0 and m["atr_mult"] >= mult and m["body_range_ratio"] >= eff_min)
    m["profile"] = prof
    return m


def detect_swings(bars, n_left=3, n_right=None, timeframe="M15"):
    """
    Zero-lookahead deterministic fractal swing high/low detector.
    A swing at index `i` is ONLY confirmed when bar `i + n_right` closes (strictly <= last closed bar).
    Adding future bars after t never alters any swing whose confirmed_idx <= t.
    """
    n_right = n_left if n_right is None else n_right
    highs = bars.get("high") or []
    lows = bars.get("low") or []
    times = bars.get("time") or list(range(len(highs)))
    n = len(highs)
    out = []
    if n < n_left + n_right + 1:
        return out
    for i in range(n_left, n - n_right):
        conf_idx = i + n_right
        win_h = highs[i - n_left:i] + highs[i + 1:i + n_right + 1]
        win_l = lows[i - n_left:i] + lows[i + 1:i + n_right + 1]
        a_ts = int(times[i]) if times else i
        c_ts = int(times[conf_idx]) if times else conf_idx
        if all(highs[i] > x for x in win_h):
            out.append({
                "id": f"SH_{timeframe}_{i}", "type": "SWING_HIGH", "kind": "high",
                "direction": "BEAR", "timeframe": timeframe,
                "zone_high": round(highs[i], 2), "zone_low": round(highs[i], 2),
                "price": round(highs[i], 2), "idx": i, "confirmed_idx": conf_idx,
                "anchor_time": a_ts, "confirmed_time": c_ts,
                "status": "active", "touches": 0, "meta": {"n_left": n_left, "n_right": n_right},
            })
        if all(lows[i] < x for x in win_l):
            out.append({
                "id": f"SL_{timeframe}_{i}", "type": "SWING_LOW", "kind": "low",
                "direction": "BULL", "timeframe": timeframe,
                "zone_high": round(lows[i], 2), "zone_low": round(lows[i], 2),
                "price": round(lows[i], 2), "idx": i, "confirmed_idx": conf_idx,
                "anchor_time": a_ts, "confirmed_time": c_ts,
                "status": "active", "touches": 0, "meta": {"n_left": n_left, "n_right": n_right},
            })
    return out


def detect_dual_swings(bars, timeframe="M15"):
    """Track separate internal (minor, N=2) and external (major, N=5) swings plus structure trend."""
    n_int = int(getattr(cfg, "SWING_INTERNAL_N", 2))
    n_ext = int(getattr(cfg, "SWING_EXTERNAL_N", 5))
    internal = detect_swings(bars, n_left=n_int, timeframe=timeframe)
    external = detect_swings(bars, n_left=n_ext, timeframe=timeframe)
    ext_h = [s["price"] for s in external if s["kind"] == "high"]
    ext_l = [s["price"] for s in external if s["kind"] == "low"]
    trend_state = "RANGING"
    if len(ext_h) >= 2 and len(ext_l) >= 2:
        hh = ext_h[-1] > ext_h[-2]
        hl = ext_l[-1] > ext_l[-2]
        lh = ext_h[-1] < ext_h[-2]
        ll = ext_l[-1] < ext_l[-2]
        if hh and hl:
            trend_state = "BULL"
        elif lh and ll:
            trend_state = "BEAR"
    return {"internal": internal, "external": external, "trend_state": trend_state}


def detect_structure_events(bars, atr_val=None, n_swing=3, profile=None, timeframe="M15"):
    """
    Zero-lookahead BOS / CHoCH / MSS state machine on closed candles.
    - BOS: continuation body close beyond last confirmed swing in prevailing trend.
    - CHoCH: first counter-trend body close beyond most recent confirmed opposite swing.
    - MSS: strict = sweep + displacement + body close; loose = CHoCH + displacement.
    """
    prof = _resolve_profile("mss", profile)
    closes = bars.get("close") or []
    highs = bars.get("high") or []
    lows = bars.get("low") or []
    times = bars.get("time") or list(range(len(closes)))
    n = len(closes)
    if n < max(10, 2 * n_swing + 2):
        return []
    atrs = atr_series(highs, lows, closes, 14)
    swings = detect_swings(bars, n_left=n_swing, timeframe=timeframe)
    by_conf = {}
    for s in swings:
        by_conf.setdefault(s["confirmed_idx"], []).append(s)

    last_h = last_l = None
    trend = 0  # 1=BULL, -1=BEAR, 0=RANGING
    events = []
    for j in range(n):
        for s in by_conf.get(j, []):
            if s["kind"] == "high":
                last_h = dict(s, broken=False)
            else:
                last_l = dict(s, broken=False)
        cl = closes[j]
        local_atr = atrs[j] or atr_val or 10.0
        disp = evaluate_displacement(bars, j, local_atr, profile=prof)

        if last_h and not last_h["broken"] and j > last_h["confirmed_idx"] and cl > last_h["price"]:
            last_h["broken"] = True
            prior_sweep = any(lows[k] < (last_l["price"] if last_l else lows[k] + 1) and closes[k] > (last_l["price"] if last_l else 0)
                              for k in range(max(0, j - 6), j)) if last_l else False
            has_fvg = j >= 2 and lows[j] > highs[j - 2]
            if trend == -1:
                ev_type = "CHoCH"
                is_mss = (disp["is_displacement"] and prior_sweep) if prof == "strict" else disp["is_displacement"]
                if is_mss:
                    events.append({
                        "id": f"MSS_BUY_{j}", "type": "MSS", "direction": "BUY", "timeframe": timeframe,
                        "zone_high": round(last_h["price"], 2), "zone_low": round(last_h["price"], 2),
                        "anchor_time": last_h["anchor_time"], "confirmed_time": int(times[j]),
                        "status": "active", "touches": 0,
                        "meta": {"broken_swing": last_h["price"], "sweep": prior_sweep, "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                    })
                events.append({
                    "id": f"CHOCH_BUY_{j}", "type": ev_type, "direction": "BUY", "timeframe": timeframe,
                    "zone_high": round(last_h["price"], 2), "zone_low": round(last_h["price"], 2),
                    "anchor_time": last_h["anchor_time"], "confirmed_time": int(times[j]),
                    "status": "active", "touches": 0,
                    "meta": {"broken_swing": last_h["price"], "sweep": prior_sweep, "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                })
                trend = 1
            else:
                events.append({
                    "id": f"BOS_BUY_{j}", "type": "BOS", "direction": "BUY", "timeframe": timeframe,
                    "zone_high": round(last_h["price"], 2), "zone_low": round(last_h["price"], 2),
                    "anchor_time": last_h["anchor_time"], "confirmed_time": int(times[j]),
                    "status": "active", "touches": 0,
                    "meta": {"broken_swing": last_h["price"], "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                })
                trend = 1

        if last_l and not last_l["broken"] and j > last_l["confirmed_idx"] and cl < last_l["price"]:
            last_l["broken"] = True
            prior_sweep = any(highs[k] > (last_h["price"] if last_h else highs[k] - 1) and closes[k] < (last_h["price"] if last_h else 1e9)
                              for k in range(max(0, j - 6), j)) if last_h else False
            has_fvg = j >= 2 and highs[j] < lows[j - 2]
            if trend == 1:
                is_mss = (disp["is_displacement"] and prior_sweep) if prof == "strict" else disp["is_displacement"]
                if is_mss:
                    events.append({
                        "id": f"MSS_SELL_{j}", "type": "MSS", "direction": "SELL", "timeframe": timeframe,
                        "zone_high": round(last_l["price"], 2), "zone_low": round(last_l["price"], 2),
                        "anchor_time": last_l["anchor_time"], "confirmed_time": int(times[j]),
                        "status": "active", "touches": 0,
                        "meta": {"broken_swing": last_l["price"], "sweep": prior_sweep, "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                    })
                events.append({
                    "id": f"CHOCH_SELL_{j}", "type": "CHoCH", "direction": "SELL", "timeframe": timeframe,
                    "zone_high": round(last_l["price"], 2), "zone_low": round(last_l["price"], 2),
                    "anchor_time": last_l["anchor_time"], "confirmed_time": int(times[j]),
                    "status": "active", "touches": 0,
                    "meta": {"broken_swing": last_l["price"], "sweep": prior_sweep, "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                })
                trend = -1
            else:
                events.append({
                    "id": f"BOS_SELL_{j}", "type": "BOS", "direction": "SELL", "timeframe": timeframe,
                    "zone_high": round(last_l["price"], 2), "zone_low": round(last_l["price"], 2),
                    "anchor_time": last_l["anchor_time"], "confirmed_time": int(times[j]),
                    "status": "active", "touches": 0,
                    "meta": {"broken_swing": last_l["price"], "displacement": disp["is_displacement"], "fvg": has_fvg, "idx": j, "profile": prof},
                })
                trend = -1
    return events


def detect_fvgs_ifvgs_bpr(bars, atr_val=None, timeframe="M15", profile=None):
    """
    Detect Fair Value Gaps (FVG w/ 50% CE + expiry), Inverse FVGs (IFVG), and Balanced Price Ranges (BPR).
    Confirmed strictly at candle 3 close (no look-ahead).
    """
    prof = _resolve_profile("fvg", profile)
    highs = bars.get("high") or []
    lows = bars.get("low") or []
    closes = bars.get("close") or []
    times = bars.get("time") or list(range(len(closes)))
    n = len(closes)
    if n < 3:
        return {"fvgs": [], "ifvgs": [], "bprs": []}

    atrs = atr_series(highs, lows, closes, 14)
    min_mult = float(getattr(cfg, "FVG_MIN_ATR", 0.30) if prof == "strict" else getattr(cfg, "FVG_MIN_SIZE_ATR", 0.05))
    expire_bars = int(getattr(cfg, "FVG_EXPIRE_BARS", 100))

    fvgs, ifvgs = [], []
    for i in range(2, n):
        loc_atr = atrs[i] or atr_val or 10.0
        min_gap = min_mult * loc_atr
        mid_disp = evaluate_displacement(bars, i - 1, loc_atr, profile=prof)
        direction = z_high = z_low = None
        if lows[i] > highs[i - 2] and (lows[i] - highs[i - 2]) >= min_gap:
            direction, z_low, z_high = "BUY", highs[i - 2], lows[i]
        elif highs[i] < lows[i - 2] and (lows[i - 2] - highs[i]) >= min_gap:
            direction, z_low, z_high = "SELL", highs[i], lows[i - 2]
        else:
            continue

        if prof == "strict" and not mid_disp["is_displacement"]:
            continue

        ce = round((z_high + z_low) / 2.0, 2)
        touches = 0
        status = "active"
        mit_idx = inv_idx = None
        for k in range(i + 1, n):
            entered = (lows[k] <= z_high and highs[k] >= z_low)
            if entered:
                touches += 1
                if status == "active":
                    status = "partially_filled"
            if direction == "BUY" and closes[k] < z_low:
                status = "mitigated"
                mit_idx = inv_idx = k
                break
            if direction == "SELL" and closes[k] > z_high:
                status = "mitigated"
                mit_idx = inv_idx = k
                break
        if status in ("active", "partially_filled") and (n - 1 - i) > expire_bars:
            status = "expired"

        fvgs.append({
            "id": f"FVG_{direction}_{timeframe}_{i}", "type": "FVG", "direction": direction, "timeframe": timeframe,
            "zone_high": round(z_high, 2), "zone_low": round(z_low, 2), "ce": ce,
            "from_i": i - 2, "confirmed_idx": i,
            "anchor_time": int(times[i - 2]), "confirmed_time": int(times[i]),
            "mit_time": int(times[mit_idx]) if mit_idx is not None else None,
            "status": status, "touches": touches,
            "meta": {"displacement_mid": mid_disp["is_displacement"], "profile": prof},
        })
        if inv_idx is not None:
            flip_dir = "SELL" if direction == "BUY" else "BUY"
            ifvg_status = "active"
            for m in range(inv_idx + 1, n):
                if flip_dir == "SELL" and closes[m] > z_high:
                    ifvg_status = "invalidated"
                    break
                if flip_dir == "BUY" and closes[m] < z_low:
                    ifvg_status = "invalidated"
                    break
            ifvgs.append({
                "id": f"IFVG_{flip_dir}_{timeframe}_{inv_idx}", "type": "IFVG", "direction": flip_dir, "timeframe": timeframe,
                "zone_high": round(z_high, 2), "zone_low": round(z_low, 2), "ce": ce,
                "from_i": i - 2, "flip_i": inv_idx,
                "anchor_time": int(times[i]), "confirmed_time": int(times[inv_idx]),
                "status": ifvg_status, "touches": 0, "meta": {"orig_dir": direction},
            })

    bprs = []
    bulls = [f for f in fvgs[-24:] if f["direction"] == "BUY"]
    bears = [f for f in fvgs[-24:] if f["direction"] == "SELL"]
    for b in bulls:
        for s in bears:
            if abs(b["confirmed_idx"] - s["confirmed_idx"]) <= 20:
                ov_low = max(b["zone_low"], s["zone_low"])
                ov_high = min(b["zone_high"], s["zone_high"])
                if ov_high > ov_low:
                    conf_t = max(b["confirmed_time"], s["confirmed_time"])
                    bprs.append({
                        "id": f"BPR_{b['from_i']}_{s['from_i']}", "type": "BPR",
                        "direction": "NEUTRAL", "timeframe": timeframe,
                        "zone_high": round(ov_high, 2), "zone_low": round(ov_low, 2),
                        "ce": round((ov_high + ov_low) / 2.0, 2),
                        "anchor_time": min(b["anchor_time"], s["anchor_time"]),
                        "confirmed_time": conf_t, "status": "active", "touches": 0,
                        "meta": {"bull_id": b["id"], "bear_id": s["id"]},
                    })
    return {"fvgs": fvgs, "ifvgs": ifvgs, "bprs": bprs}


def detect_ndog_nwog(m15, boundary=None):
    """
    Detect most recent New Day Opening Gap (NDOG) and New Week Opening Gap (NWOG)
    from M15 closed candles using America/New_York trading-day/week boundaries.
    """
    out = {"ndog": None, "nwog": None}
    if not m15 or len(m15.get("close", [])) < 4:
        return out
    boundary = boundary or getattr(cfg, "TRADING_DAY_BOUNDARY", "18:00_ny")
    times, opens, closes = m15["time"], m15["open"], m15["close"]
    for i in range(1, len(times)):
        d_prev = tu.trading_day_key(times[i - 1], boundary=boundary)
        d_cur = tu.trading_day_key(times[i], boundary=boundary)
        if d_cur != d_prev:
            hi = round(max(closes[i - 1], opens[i]), 2)
            lo = round(min(closes[i - 1], opens[i]), 2)
            gap = round(abs(opens[i] - closes[i - 1]), 2)
            if gap >= 0.05:
                filled = any(m15["low"][k] <= lo and m15["high"][k] >= hi for k in range(i + 1, len(times)))
                out["ndog"] = {
                    "type": "NDOG", "zone_high": hi, "zone_low": lo,
                    "ce": round((hi + lo) / 2.0, 2), "gap": gap,
                    "direction": "BULL" if opens[i] >= closes[i - 1] else "BEAR",
                    "confirmed_time": int(times[i]), "status": "filled" if filled else "active",
                }
        if tu.week_key_ny(times[i]) != tu.week_key_ny(times[i - 1]):
            hi = round(max(closes[i - 1], opens[i]), 2)
            lo = round(min(closes[i - 1], opens[i]), 2)
            gap = round(abs(opens[i] - closes[i - 1]), 2)
            if gap >= 0.10:
                out["nwog"] = {
                    "type": "NWOG", "zone_high": hi, "zone_low": lo,
                    "ce": round((hi + lo) / 2.0, 2), "gap": gap,
                    "direction": "BULL" if opens[i] >= closes[i - 1] else "BEAR",
                    "confirmed_time": int(times[i]), "status": "active",
                }
    return out


def _fail(reason):
    return {"tradable": False, "grade": "GRADE B", "sweep_reclaimed": False, "mss_confirmed": False,
            "rvol_pass": False, "trend_ok": False, "zone_ok": False, "data_ok": False,
            "data_reason": reason, "sweep_reason": reason, "mss_reason": reason}


def check_rsi_divergence(m15, side, sweep_idx):
    """
    Bullish Divergence: Price swept lower low (or equal low), but RSI made a higher low (exhaustion of sellers).
    Bearish Divergence: Price swept higher high (or equal high), but RSI made a lower high (exhaustion of buyers).
    """
    rsi_vals = rsi_series(m15["close"], 14)
    if not rsi_vals or sweep_idx is None or sweep_idx >= len(rsi_vals):
        return False, None

    current_rsi = rsi_vals[sweep_idx]
    lo = cfg.SWING_LOOKBACK_15M
    start_lookback = max(0, sweep_idx - lo)
    if start_lookback >= sweep_idx:
        return False, round(current_rsi, 1)

    if side == "BUY":
        # Prior swing low price and prior RSI in lookback window
        prior_lows = m15["low"][start_lookback:sweep_idx]
        if not prior_lows:
            return False, round(current_rsi, 1)
        min_prior_low = min(prior_lows)
        min_prior_idx = start_lookback + prior_lows.index(min_prior_low)
        prior_rsi = rsi_vals[min_prior_idx]
        # Real Bullish Divergence: Price swept to a lower/equal low, but RSI formed a higher low
        has_div = (m15["low"][sweep_idx] <= min_prior_low + 0.10) and (current_rsi > prior_rsi + 1.0)
        return bool(has_div), round(current_rsi, 1)
    else:
        # Prior swing high price and prior RSI in lookback window
        prior_highs = m15["high"][start_lookback:sweep_idx]
        if not prior_highs:
            return False, round(current_rsi, 1)
        max_prior_high = max(prior_highs)
        max_prior_idx = start_lookback + prior_highs.index(max_prior_high)
        prior_rsi = rsi_vals[max_prior_idx]
        # Real Bearish Divergence: Price swept to a higher/equal high, but RSI formed a lower high
        has_div = (m15["high"][sweep_idx] >= max_prior_high - 0.10) and (current_rsi < prior_rsi - 1.0)
        return bool(has_div), round(current_rsi, 1)


def find_fvg_and_retest(m15, side, sweep_idx, mss_idx, atr_1h=None):
    """
    Fair Value Gap (FVG) aur 50% Equilibrium Retest level nikalta hai.
    Dynamic mitigation check: fresh/unmitigated FVGs prioritize karta hai.
    """
    n = len(m15["close"])
    last_close = m15["close"][-1]
    if sweep_idx is None:
        return {"fvg_found": False, "ideal_entry": last_close, "fvg_top": None, "fvg_bottom": None, "fvg_fresh": False}

    min_size = getattr(cfg, "FVG_MIN_SIZE_ATR", 0.05) * (atr_1h or 15.0)
    check_mit = getattr(cfg, "FVG_CHECK_MITIGATION", True)

    if side == "BUY":
        extreme = min(m15["low"][sweep_idx:mss_idx + 1]) if mss_idx is not None else m15["low"][sweep_idx]
        peak = max(m15["high"][sweep_idx:n])
        equilibrium = round((extreme + peak) / 2.0, 2)

        fvg_top, fvg_bot = None, None
        fvg_fresh = False

        for i in range(sweep_idx, max(sweep_idx, n - 2)):
            if i + 2 < n and m15["low"][i + 2] > m15["high"][i]:
                c_top = m15["low"][i + 2]
                c_bot = m15["high"][i]
                if (c_top - c_bot) >= min_size:
                    is_mitigated = False
                    if check_mit:
                        for k in range(i + 3, n):
                            if m15["low"][k] <= c_bot:
                                is_mitigated = True
                                break
                    if not is_mitigated:
                        fvg_top, fvg_bot = c_top, c_bot
                        fvg_fresh = True
                        break
                    elif fvg_top is None:
                        fvg_top, fvg_bot = c_top, c_bot
                        fvg_fresh = False

        ideal = fvg_top if fvg_top and fvg_top < last_close else equilibrium
        entry = min(last_close, ideal) if ideal else last_close
        return {
            "fvg_found": fvg_top is not None,
            "fvg_fresh": fvg_fresh,
            "fvg_top": round(fvg_top, 2) if fvg_top else None,
            "fvg_bottom": round(fvg_bot, 2) if fvg_bot else None,
            "fvg_ce": round((fvg_top + fvg_bot) / 2.0, 2) if (fvg_top is not None and fvg_bot is not None) else None,
            "equilibrium_50": equilibrium,
            "ideal_entry": round(entry, 2),
            "extreme": extreme
        }
    else:
        extreme = max(m15["high"][sweep_idx:mss_idx + 1]) if mss_idx is not None else m15["high"][sweep_idx]
        trough = min(m15["low"][sweep_idx:n])
        equilibrium = round((extreme + trough) / 2.0, 2)

        fvg_top, fvg_bot = None, None
        fvg_fresh = False

        for i in range(sweep_idx, max(sweep_idx, n - 2)):
            if i + 2 < n and m15["high"][i + 2] < m15["low"][i]:
                c_top = m15["low"][i]
                c_bot = m15["high"][i + 2]
                if (c_top - c_bot) >= min_size:
                    is_mitigated = False
                    if check_mit:
                        for k in range(i + 3, n):
                            if m15["high"][k] >= c_top:
                                is_mitigated = True
                                break
                    if not is_mitigated:
                        fvg_top, fvg_bot = c_top, c_bot
                        fvg_fresh = True
                        break
                    elif fvg_top is None:
                        fvg_top, fvg_bot = c_top, c_bot
                        fvg_fresh = False

        ideal = fvg_bot if fvg_bot and fvg_bot > last_close else equilibrium
        entry = max(last_close, ideal) if ideal else last_close
        return {
            "fvg_found": fvg_bot is not None,
            "fvg_fresh": fvg_fresh,
            "fvg_top": round(fvg_top, 2) if fvg_top else None,
            "fvg_bottom": round(fvg_bot, 2) if fvg_bot else None,
            "fvg_ce": round((fvg_top + fvg_bot) / 2.0, 2) if (fvg_top is not None and fvg_bot is not None) else None,
            "equilibrium_50": equilibrium,
            "ideal_entry": round(entry, 2),
            "extreme": extreme
        }


def find_order_block(m15, side, sweep_idx, mss_idx, fvg_info=None, max_idx=None):
    """
    ICT Institutional Order Block (OB) & Mitigation Block Engine:
    - Bullish OB: Sweep extreme se pehle/douran aakhri down-close (bearish) candle
      jo strong displacement move se pehle aayi thi.
    - Bearish OB: Sweep extreme se pehle/douran aakhri up-close (bullish) candle
      jo strong displacement move se pehle aayi thi.
    Returns:
    - ob_found: bool
    - ob_top, ob_bottom: price bounds
    - ob_mt: 50% Mean Threshold midpoint
    - ob_confluence: bool (agar FVG ke sath overlap kare)
    """
    n = len(m15["close"])
    if sweep_idx is None or sweep_idx < 1:
        return {"ob_found": False, "ob_top": None, "ob_bottom": None, "ob_mt": None, "ob_confluence": False}

    window_start = max(0, sweep_idx - 4)
    window_end = min(n - 1, (mss_idx or sweep_idx) + 1)
    if max_idx is not None:  # chart: OB break candle ke BAAD wali candle nahi ho sakti
        window_end = min(window_end, max_idx)

    ob_idx = None
    if side == "BUY":
        # Dhoondein aakhri bearish candle (close < open) before the displacement up
        for i in range(window_end, window_start - 1, -1):
            if m15["close"][i] < m15["open"][i]:
                ob_idx = i
                break
        if ob_idx is None:
            # Koi asli bearish (down-close) candle nahi mili -> OB nahi (pehle fake OB ban jata tha)
            return {"ob_found": False, "ob_top": None, "ob_bottom": None, "ob_mt": None, "ob_confluence": False}

        ob_top = max(m15["open"][ob_idx], m15["close"][ob_idx])
        ob_bottom = m15["low"][ob_idx]
        ob_mt = round((ob_top + ob_bottom) / 2.0, 2)

        fvg_bot = (fvg_info or {}).get("fvg_bottom")
        fvg_top = (fvg_info or {}).get("fvg_top")
        confluence = bool(fvg_bot and fvg_top and (fvg_bot <= ob_top and fvg_top >= ob_bottom))

        return {
            "ob_found": True,
            "ob_top": round(ob_top, 2),
            "ob_bottom": round(ob_bottom, 2),
            "ob_mt": ob_mt,
            "ob_confluence": confluence,
            "ob_desc": f"Bullish OB [{ob_bottom:.2f} - {ob_top:.2f}] MT: {ob_mt:.2f}",
            "ob_idx": ob_idx
        }
    else:
        # Dhoondein aakhri bullish candle (close > open) before the displacement down
        for i in range(window_end, window_start - 1, -1):
            if m15["close"][i] > m15["open"][i]:
                ob_idx = i
                break
        if ob_idx is None:
            return {"ob_found": False, "ob_top": None, "ob_bottom": None, "ob_mt": None, "ob_confluence": False}

        ob_top = m15["high"][ob_idx]
        ob_bottom = min(m15["open"][ob_idx], m15["close"][ob_idx])
        ob_mt = round((ob_top + ob_bottom) / 2.0, 2)

        fvg_bot = (fvg_info or {}).get("fvg_bottom")
        fvg_top = (fvg_info or {}).get("fvg_top")
        confluence = bool(fvg_bot and fvg_top and (fvg_bot <= ob_top and fvg_top >= ob_bottom))

        return {
            "ob_found": True,
            "ob_top": round(ob_top, 2),
            "ob_bottom": round(ob_bottom, 2),
            "ob_mt": ob_mt,
            "ob_confluence": confluence,
            "ob_desc": f"Bearish OB [{ob_bottom:.2f} - {ob_top:.2f}] MT: {ob_mt:.2f}",
            "ob_idx": ob_idx
        }


def get_major_liquidity_levels(m15, boundary=None):
    """
    Detects Asian Session Range High/Low & Previous Trading Day High/Low.
    Uses configurable trading-day boundary ('18:00_ny' via America/New_York DST or '00:00_utc').
    Today's Asian Range is finalized only after Asian session closes.
    """
    times = m15.get("time", [])
    highs = m15.get("high", [])
    lows = m15.get("low", [])
    if not times:
        return {"asia_high": None, "asia_low": None, "prev_asia_high": None, "prev_asia_low": None,
                "pdh": None, "pdl": None, "today_asian_finalized": False}

    boundary = boundary or getattr(cfg, "TRADING_DAY_BOUNDARY", "18:00_ny")
    now_dt = datetime.fromtimestamp(times[-1], tz=timezone.utc)
    today_day = tu.trading_day_key(times[-1], boundary=boundary)

    today_asia_h, today_asia_l = [], []
    prev_asia_h, prev_asia_l = [], []
    pd_h, pd_l = [], []

    prior_days = sorted({
        tu.trading_day_key(t, boundary=boundary) for t in times
        if tu.trading_day_key(t, boundary=boundary) < today_day
        and tu.trading_day_key(t, boundary=boundary).weekday() < 5
    })
    prev_day = prior_days[-1] if prior_days else None

    for t, h, l in zip(times, highs, lows):
        dt = datetime.fromtimestamp(t, tz=timezone.utc)
        td = tu.trading_day_key(t, boundary=boundary)
        if td == today_day:
            if 0 <= dt.hour < 6:
                today_asia_h.append(h)
                today_asia_l.append(l)
        elif prev_day is not None and td == prev_day:
            pd_h.append(h)
            pd_l.append(l)
            if 0 <= dt.hour < 6:
                prev_asia_h.append(h)
                prev_asia_l.append(l)

    today_finalized = (now_dt.hour >= 6)
    return {
        "asia_high": round(max(today_asia_h), 2) if (today_finalized and today_asia_h) else None,
        "asia_low": round(min(today_asia_l), 2) if (today_finalized and today_asia_l) else None,
        "prev_asia_high": round(max(prev_asia_h), 2) if prev_asia_h else None,
        "prev_asia_low": round(min(prev_asia_l), 2) if prev_asia_l else None,
        "pdh": round(max(pd_h), 2) if pd_h else None,
        "pdl": round(min(pd_l), 2) if pd_l else None,
        "today_asian_finalized": today_finalized,
        "boundary": boundary,
    }


def check_round_number_confluence(price, sweep_extreme, atr_1h):
    """
    Institutional Round Numbers / Big Figures Engine:
    Detects when liquidity sweep or price action is interacting with major
    century ($50 / $100) or quarter ($25) psychological bank magnet levels.
    """
    if not getattr(cfg, "USE_ROUND_NUMBERS", True) or price is None:
        return {"rn_found": False, "rn_level": None, "rn_type": None, "rn_desc": None}
    major_step = float(getattr(cfg, "ROUND_NUMBER_MAJOR_STEP", 50.0))
    minor_step = float(getattr(cfg, "ROUND_NUMBER_MINOR_STEP", 25.0))
    tol = float(getattr(cfg, "ROUND_NUMBER_TOLERANCE_ATR", 0.20)) * (atr_1h or 15.0)

    ref_px = sweep_extreme if sweep_extreme is not None else price
    nearest_major = round(ref_px / major_step) * major_step
    nearest_minor = round(ref_px / minor_step) * minor_step

    if abs(ref_px - nearest_major) <= tol:
        diff = round(abs(ref_px - nearest_major), 2)
        return {
            "rn_found": True,
            "rn_level": nearest_major,
            "rn_type": "MAJOR_CENTURY",
            "rn_desc": f"Major Century Level ${nearest_major:.2f} ({diff:.2f} buffer)"
        }
    elif abs(ref_px - nearest_minor) <= tol:
        diff = round(abs(ref_px - nearest_minor), 2)
        return {
            "rn_found": True,
            "rn_level": nearest_minor,
            "rn_type": "MINOR_QUARTER",
            "rn_desc": f"Quarter Institutional Level ${nearest_minor:.2f} ({diff:.2f} buffer)"
        }
    return {"rn_found": False, "rn_level": None, "rn_type": None, "rn_desc": None}


def check_judas_swing(side, sweep_extreme, levels, now=None):
    """
    ICT London / NY Open Judas Swing Strategy (DST-aware via ZoneInfo + UTC window compatibility):
    Detects false Asian high/low manipulation during London Open or NY Open Judas windows.
    """
    if not getattr(cfg, "JUDAS_SWING_ENABLED", True) or sweep_extreme is None or not levels:
        return {"judas_found": False, "judas_desc": None}
    now = tu.ensure_utc(now)
    cur_hm = now.strftime("%H:%M")
    start_hm = getattr(cfg, "JUDAS_WINDOW_START_UTC", "07:00")
    end_hm = getattr(cfg, "JUDAS_WINDOW_END_UTC", "09:30")
    ict = tu.get_ict_killzones(now)
    in_judas = (start_hm <= cur_hm <= end_hm) or ict.get("in_judas_london") or ict.get("in_judas_ny")
    if not in_judas:
        return {"judas_found": False, "judas_desc": None}

    asia_l = levels.get("asia_low") or levels.get("prev_asia_low")
    asia_h = levels.get("asia_high") or levels.get("prev_asia_high")
    sess_lbl = "NY Open" if ict.get("in_judas_ny") else "London Open"
    if side == "BUY" and asia_l and sweep_extreme <= asia_l:
        return {
            "judas_found": True,
            "judas_desc": f"ICT {sess_lbl} Judas Swing (Asian Low {asia_l:.2f} Swept -> Bullish Reversal)"
        }
    elif side == "SELL" and asia_h and sweep_extreme >= asia_h:
        return {
            "judas_found": True,
            "judas_desc": f"ICT {sess_lbl} Judas Swing (Asian High {asia_h:.2f} Swept -> Bearish Expansion)"
        }
    return {"judas_found": False, "judas_desc": None}


def get_daily_bias_and_open(source, m15=None):
    """
    Daily (D1) Candle Bias & Daily Open Price Engine:
    Prior day close relative to open gives directional bias.
    Computes DST-aware NY Midnight Open (00:00 NY), NY 08:30 Open, and 00:00 UTC Open.
    """
    if not getattr(cfg, "USE_DAILY_BIAS", True) or not hasattr(source, "get_rates"):
        return {"daily_bias": None, "day_open": None, "ny_midnight_open": None, "ny_0830_open": None, "pd_close": None, "bias_desc": None}
    try:
        d1 = source.get_rates("D1", getattr(cfg, "DAILY_BARS", 30))
        if d1 and len(d1["close"]) >= 2:
            pd_o = d1["open"][-1]
            pd_c = d1["close"][-1]
            bias = "BULL" if pd_c > pd_o else "BEAR" if pd_c < pd_o else "NEUTRAL"

            day_open = pd_c
            ny_mid_open = ny_0830_open = None
            if m15 and m15.get("time"):
                now_dt = datetime.fromtimestamp(m15["time"][-1], tz=timezone.utc)
                today_str = now_dt.strftime("%Y-%m-%d")
                ny_mid_ts = tu.ny_open_utc_ts(now_dt, 0, 0)
                ny_0830_ts = tu.ny_open_utc_ts(now_dt, 8, 30)
                utc_mid_set = False
                for t, o in zip(m15["time"], m15["open"]):
                    dt = datetime.fromtimestamp(t, tz=timezone.utc)
                    if not utc_mid_set and dt.strftime("%Y-%m-%d") == today_str and dt.hour == 0:
                        day_open = o
                        utc_mid_set = True
                    if ny_mid_open is None and int(t) >= ny_mid_ts:
                        ny_mid_open = round(o, 2)
                    if ny_0830_open is None and int(t) >= ny_0830_ts:
                        ny_0830_open = round(o, 2)

            desc = f"D1 Bias: {bias} (PD Close {pd_c:.2f} vs Open {pd_o:.2f}) | NY Midnight Open: ${ny_mid_open or day_open:.2f}"
            return {"daily_bias": bias, "day_open": day_open, "ny_midnight_open": ny_mid_open,
                    "ny_0830_open": ny_0830_open, "pd_close": pd_c, "bias_desc": desc}
    except Exception:
        pass
    return {"daily_bias": None, "day_open": None, "ny_midnight_open": None, "ny_0830_open": None, "pd_close": None, "bias_desc": None}


def get_weekly_levels(source, d1=None):
    """
    ICT Weekly Range & Open Engine:
    Dynamically extracts Previous Week High (PWH), Low (PWL), and Weekly Open Anchor.
    Uses calendar week groupings from daily candles (zero hardcoded values).
    """
    if not getattr(cfg, "USE_WEEKLY_LEVELS", True) or not hasattr(source, "get_rates"):
        return {"pwh": None, "pwl": None, "weekly_open": None, "weekly_desc": None}
    try:
        rates = d1 or source.get_rates("D1", getattr(cfg, "WEEKLY_LOOKBACK_BARS", 60))
        if not rates or len(rates["close"]) < 7:
            return {"pwh": None, "pwl": None, "weekly_open": None, "weekly_desc": None}

        now_dt = datetime.fromtimestamp(rates["time"][-1], tz=timezone.utc)
        cur_year, cur_week, _ = now_dt.isocalendar()

        prev_week_highs, prev_week_lows = [], []
        cur_week_opens = []

        for t, o, h, l in zip(rates["time"], rates["open"], rates["high"], rates["low"]):
            dt = datetime.fromtimestamp(t, tz=timezone.utc)
            y, w, _ = dt.isocalendar()
            if (y == cur_year and w == cur_week - 1) or (cur_week == 1 and y == cur_year - 1 and w >= 52):
                prev_week_highs.append(h)
                prev_week_lows.append(l)
            elif y == cur_year and w == cur_week:
                cur_week_opens.append(o)

        pwh = round(max(prev_week_highs), 2) if prev_week_highs else None
        pwl = round(min(prev_week_lows), 2) if prev_week_lows else None
        w_open = round(cur_week_opens[0], 2) if cur_week_opens else None

        desc = f"Weekly POI: PWH {pwh} | PWL {pwl} | Weekly Open ${w_open}" if pwh and pwl else None
        return {"pwh": pwh, "pwl": pwl, "weekly_open": w_open, "weekly_desc": desc}
    except Exception:
        return {"pwh": None, "pwl": None, "weekly_open": None, "weekly_desc": None}


def find_htf_fvg(h4, h1, side, cur_price, atr_1h):
    """
    Higher Timeframe (4H / 1H) Fair Value Gap Engine:
    Detects unmitigated institutional imbalances on H4 and H1.
    A 15M trade entering inside an HTF FVG has an ultra-high institutional probability.
    """
    if not getattr(cfg, "USE_HTF_FVG", True) or not cur_price:
        return {"htf_fvg_found": False, "htf_fvg_desc": None}

    lookback = getattr(cfg, "HTF_FVG_LOOKBACK", 30)
    buf = 0.10 * (atr_1h or 15.0)

    # 1. Scan 4H Chart
    if h4 and len(h4["close"]) >= 5:
        n = len(h4["close"])
        for i in range(n - 2, max(2, n - lookback), -1):
            if side == "BUY":
                bot = h4["high"][i - 2]
                top = h4["low"][i]
                if top - bot >= 0.05 * (atr_1h or 15.0):
                    mitigated = any(h4["close"][k] < bot for k in range(i + 1, n))
                    if not mitigated and (bot - buf <= cur_price <= top + buf):
                        return {
                            "htf_fvg_found": True, "htf_tf": "4H", "top": round(top, 2), "bottom": round(bot, 2),
                            "htf_fvg_desc": f"4H Bullish FVG [{bot:.2f} - {top:.2f}] Institutional POI"
                        }
            else:
                top = h4["low"][i - 2]
                bot = h4["high"][i]
                if top - bot >= 0.05 * (atr_1h or 15.0):
                    mitigated = any(h4["close"][k] > top for k in range(i + 1, n))
                    if not mitigated and (bot - buf <= cur_price <= top + buf):
                        return {
                            "htf_fvg_found": True, "htf_tf": "4H", "top": round(top, 2), "bottom": round(bot, 2),
                            "htf_fvg_desc": f"4H Bearish FVG [{bot:.2f} - {top:.2f}] Institutional POI"
                        }

    # 2. Scan 1H Chart
    if h1 and len(h1["close"]) >= 5:
        n1 = len(h1["close"])
        for i in range(n1 - 2, max(2, n1 - lookback), -1):
            if side == "BUY":
                bot = h1["high"][i - 2]
                top = h1["low"][i]
                if top - bot >= 0.05 * (atr_1h or 15.0):
                    mitigated = any(h1["close"][k] < bot for k in range(i + 1, n1))
                    if not mitigated and (bot - buf <= cur_price <= top + buf):
                        return {
                            "htf_fvg_found": True, "htf_tf": "1H", "top": round(top, 2), "bottom": round(bot, 2),
                            "htf_fvg_desc": f"1H Bullish FVG [{bot:.2f} - {top:.2f}] Institutional POI"
                        }
            else:
                top = h1["low"][i - 2]
                bot = h1["high"][i]
                if top - bot >= 0.05 * (atr_1h or 15.0):
                    mitigated = any(h1["close"][k] > top for k in range(i + 1, n1))
                    if not mitigated and (bot - buf <= cur_price <= top + buf):
                        return {
                            "htf_fvg_found": True, "htf_tf": "1H", "top": round(top, 2), "bottom": round(bot, 2),
                            "htf_fvg_desc": f"1H Bearish FVG [{bot:.2f} - {top:.2f}] Institutional POI"
                        }
    return {"htf_fvg_found": False, "htf_fvg_desc": None}


def find_ote_levels(sweep_extreme, mss_level, side):
    """
    ICT Fibonacci Dealing Range Ladder & Target Extensions:
    Retracements: 0.236, 0.382, 0.500 (EQ), 0.618, 0.705 (OTE sweet spot), 0.786
    Extensions (ERL targets): 1.272, 1.618, 2.000
    """
    if sweep_extreme is None or mss_level is None:
        return None
    rng = abs(mss_level - sweep_extreme)
    if rng <= 0:
        return None
    if side == "BUY":
        return {
            "fib_236": round(mss_level - rng * 0.236, 2),
            "fib_382": round(mss_level - rng * 0.382, 2),
            "fib_500": round(mss_level - rng * 0.500, 2),
            "ote_62": round(mss_level - rng * 0.618, 2),
            "ote_705": round(mss_level - rng * 0.705, 2),
            "ote_79": round(mss_level - rng * 0.786, 2),
            "ext_1272": round(sweep_extreme + rng * 1.272, 2),
            "ext_1618": round(sweep_extreme + rng * 1.618, 2),
            "ext_2000": round(sweep_extreme + rng * 2.000, 2),
        }
    return {
        "fib_236": round(mss_level + rng * 0.236, 2),
        "fib_382": round(mss_level + rng * 0.382, 2),
        "fib_500": round(mss_level + rng * 0.500, 2),
        "ote_62": round(mss_level + rng * 0.618, 2),
        "ote_705": round(mss_level + rng * 0.705, 2),
        "ote_79": round(mss_level + rng * 0.786, 2),
        "ext_1272": round(sweep_extreme - rng * 1.272, 2),
        "ext_1618": round(sweep_extreme - rng * 1.618, 2),
        "ext_2000": round(sweep_extreme - rng * 2.000, 2),
    }


def find_equal_highs_lows(m15, lookback=24):
    """
    Detects Equal Highs (EQH - Buy-side Liquidity Pool) and
    Equal Lows (EQL - Sell-side Liquidity Pool).
    Institutions use these pools as magnets for Take Profit targets.
    """
    highs = m15.get("high", [])[-lookback:]
    lows = m15.get("low", [])[-lookback:]
    if len(highs) < 8:
        return {"eqh": None, "eql": None}
    
    tolerance = 0.45  # $0.45 tolerance on Gold
    eqh, eql = None, None
    nh, nl = len(highs), len(lows)

    def _is_peak(arr, k):
        if k <= 0:
            return False
        left_ok = arr[k] >= arr[k - 1]
        right_ok = True if k == len(arr) - 1 else arr[k] >= arr[k + 1]
        strict = (arr[k] > arr[k - 1]) or (k < len(arr) - 1 and arr[k] > arr[k + 1])
        return left_ok and right_ok and strict

    def _is_trough(arr, k):
        if k <= 0:
            return False
        left_ok = arr[k] <= arr[k - 1]
        right_ok = True if k == len(arr) - 1 else arr[k] <= arr[k + 1]
        strict = (arr[k] < arr[k - 1]) or (k < len(arr) - 1 and arr[k] < arr[k + 1])
        return left_ok and right_ok and strict

    for i in range(nh - 4, 0, -1):
        if not _is_peak(highs, i):
            continue
        for j in range(i + 3, nh):
            if not _is_peak(highs, j):
                continue
            if abs(highs[i] - highs[j]) <= tolerance and highs[i] > max(highs[i+1:j]):
                top_lvl = max(highs[i], highs[j])
                if j < nh - 1 and max(highs[j + 1:]) > top_lvl:
                    continue
                eqh = round((highs[i] + highs[j]) / 2.0, 2)
                break
        if eqh:
            break

    for i in range(nl - 4, 0, -1):
        if not _is_trough(lows, i):
            continue
        for j in range(i + 3, nl):
            if not _is_trough(lows, j):
                continue
            if abs(lows[i] - lows[j]) <= tolerance and lows[i] < min(lows[i+1:j]):
                bot_lvl = min(lows[i], lows[j])
                if j < nl - 1 and min(lows[j + 1:]) < bot_lvl:
                    continue
                eql = round((lows[i] + lows[j]) / 2.0, 2)
                break
        if eql:
            break

    return {"eqh": eqh, "eql": eql}


def find_inducement(m15, side, sweep_idx, mss_idx):
    """
    Inducement (IDM) Engine:
    Sweep extreme aur CHoCH/MSS ke darmiyan jo pehla internal swing pullback banta hai,
    use Inducement (IDM) kehte hain. Banks retail traders ko fasane ke liye isay banate hain.
    Agar market ne IDM sweep kar liya ho to setup Grade A+ ho jata hai.
    """
    if sweep_idx is None or mss_idx is None or mss_idx <= sweep_idx + 1:
        return {"idm_found": False, "idm_level": None, "idm_swept": False}
    
    n = len(m15["close"])
    if side == "BUY":
        pullback_lows = m15["low"][sweep_idx + 1:mss_idx]
        if not pullback_lows:
            return {"idm_found": False, "idm_level": None, "idm_swept": False}
        idm_level = min(pullback_lows)
        swept = any(m15["low"][k] <= idm_level for k in range(mss_idx, n))
        return {
            "idm_found": True,
            "idm_level": round(idm_level, 2),
            "idm_swept": swept,
            "idm_desc": f"Bullish IDM @ {idm_level:.2f} ({'Swept ✔' if swept else 'Unswept'})"
        }
    else:
        pullback_highs = m15["high"][sweep_idx + 1:mss_idx]
        if not pullback_highs:
            return {"idm_found": False, "idm_level": None, "idm_swept": False}
        idm_level = max(pullback_highs)
        swept = any(m15["high"][k] >= idm_level for k in range(mss_idx, n))
        return {
            "idm_found": True,
            "idm_level": round(idm_level, 2),
            "idm_swept": swept,
            "idm_desc": f"Bearish IDM @ {idm_level:.2f} ({'Swept ✔' if swept else 'Unswept'})"
        }


def check_smt_divergence(source, side, m15):
    """
    Timestamp-aligned SMT Divergence Engine (Gold vs Silver / XAUUSD vs XAGUSD):
    Matches M15 timestamps strictly before comparing swing highs/lows across legs.
    """
    if not getattr(cfg, "USE_SMT_SILVER", True):
        return {"smt_found": False, "smt_type": None, "smt_desc": None}

    silver_sym = source.find_optional(getattr(cfg, "SILVER_SYMBOL_CANDIDATES", []))
    if not silver_sym:
        return {"smt_found": False, "smt_type": None, "smt_desc": None}

    silver_rates = source.get_rates("M15", 40, symbol=silver_sym)
    if not silver_rates or len(silver_rates.get("close", [])) < 16 or len(m15.get("close", [])) < 16:
        return {"smt_found": False, "smt_type": None, "smt_desc": None}

    g_times = m15.get("time") or []
    s_times = silver_rates.get("time") or []
    if len(g_times) == len(m15["close"]) and len(s_times) == len(silver_rates["close"]):
        s_map = {int(t) // 900 * 900: i for i, t in enumerate(s_times)}
        pairs = []
        for gi, gt in enumerate(g_times[-24:], start=max(0, len(g_times) - 24)):
            si = s_map.get(int(gt) // 900 * 900)
            if si is not None:
                pairs.append((gi, si))
        if len(pairs) < 10:
            return {"smt_found": False, "smt_type": None, "smt_desc": None}
        pairs = pairs[-16:]
        g_lows = [m15["low"][gi] for gi, _ in pairs]
        g_highs = [m15["high"][gi] for gi, _ in pairs]
        s_lows = [silver_rates["low"][si] for _, si in pairs]
        s_highs = [silver_rates["high"][si] for _, si in pairs]
    else:
        g_lows = m15["low"][-16:]
        g_highs = m15["high"][-16:]
        s_lows = silver_rates["low"][-16:]
        s_highs = silver_rates["high"][-16:]

    mid = len(g_lows) // 2
    if side == "BUY":
        if min(g_lows[mid:]) < min(g_lows[:mid]) and min(s_lows[mid:]) > min(s_lows[:mid]):
            return {
                "smt_found": True,
                "smt_type": "BULLISH_SMT",
                "smt_desc": f"Bullish SMT Divergence (Gold Lower Low vs Silver Higher Low on {silver_sym})"
            }
    else:
        if max(g_highs[mid:]) > max(g_highs[:mid]) and max(s_highs[mid:]) < max(s_highs[:mid]):
            return {
                "smt_found": True,
                "smt_type": "BEARISH_SMT",
                "smt_desc": f"Bearish SMT Divergence (Gold Higher High vs Silver Lower High on {silver_sym})"
            }

    return {"smt_found": False, "smt_type": None, "smt_desc": None}


def find_5m_sniper_setup(source, side, ob_info, fvg_info, m15):
    """
    5M Sniper Re-Entry Engine (config-driven ATR/USD buffers).
    """
    if not getattr(cfg, "SNIPER_ENABLE_M5", True):
        return None
    try:
        m5 = source.get_rates("M5", getattr(cfg, "M5_BARS", 100))
        if not m5 or len(m5["close"]) < 20:
            return None

        n5 = len(m5["close"])
        sniper_ob_top = sniper_ob_bot = None
        min_sl = float(getattr(cfg, "SNIPER_MIN_SL_USD", 3.50))
        zone_buf = float(getattr(cfg, "SNIPER_ZONE_BUFFER_ATR", 0.35)) * 15.0
        sl_buf = float(getattr(cfg, "SNIPER_SL_BUFFER_USD", 0.80))

        z_top = ob_info.get("ob_top") if ob_info else None
        z_bot = ob_info.get("ob_bottom") if ob_info else None

        if side == "BUY":
            for i in range(n5 - 2, max(0, n5 - 12), -1):
                if m5["close"][i] < m5["open"][i] and m5["close"][i + 1] > m5["high"][i]:
                    c_top = max(m5["open"][i], m5["close"][i])
                    c_bot = m5["low"][i]
                    if z_top is not None and z_bot is not None and not (z_bot - zone_buf <= c_top <= z_top + zone_buf):
                        continue
                    sniper_ob_top, sniper_ob_bot = c_top, c_bot
                    break
            if sniper_ob_top and sniper_ob_bot:
                entry = round(sniper_ob_top, 2)
                sl = round(sniper_ob_bot - sl_buf, 2)
                sl_dist = round(entry - sl, 2)
                if min_sl <= sl_dist <= cfg.SNIPER_MAX_SL_USD:
                    tp1 = round(entry + 2.0 * sl_dist, 2)
                    tp2 = round(entry + 4.0 * sl_dist, 2)
                    rr = round((tp2 - entry) / sl_dist, 1)
                    return {
                        "sniper_found": True, "sniper_entry": entry, "sniper_sl": sl,
                        "sniper_sl_dist": sl_dist, "sniper_tp1": tp1, "sniper_tp2": tp2, "sniper_rr": rr,
                        "sniper_desc": f"5M Sniper OB [{sniper_ob_bot:.2f} - {sniper_ob_top:.2f}] SL: ${sl_dist:.2f} | 1:{rr} R:R"
                    }
        else:
            for i in range(n5 - 2, max(0, n5 - 12), -1):
                if m5["close"][i] > m5["open"][i] and m5["close"][i + 1] < m5["low"][i]:
                    c_top = m5["high"][i]
                    c_bot = min(m5["open"][i], m5["close"][i])
                    if z_top is not None and z_bot is not None and not (z_bot - zone_buf <= c_bot <= z_top + zone_buf):
                        continue
                    sniper_ob_top, sniper_ob_bot = c_top, c_bot
                    break
            if sniper_ob_top and sniper_ob_bot:
                entry = round(sniper_ob_bot, 2)
                sl = round(sniper_ob_top + sl_buf, 2)
                sl_dist = round(sl - entry, 2)
                if min_sl <= sl_dist <= cfg.SNIPER_MAX_SL_USD:
                    tp1 = round(entry - 2.0 * sl_dist, 2)
                    tp2 = round(entry - 4.0 * sl_dist, 2)
                    rr = round((entry - tp2) / sl_dist, 1)
                    return {
                        "sniper_found": True, "sniper_entry": entry, "sniper_sl": sl,
                        "sniper_sl_dist": sl_dist, "sniper_tp1": tp1, "sniper_tp2": tp2, "sniper_rr": rr,
                        "sniper_desc": f"5M Sniper OB [{sniper_ob_bot:.2f} - {sniper_ob_top:.2f}] SL: ${sl_dist:.2f} | 1:{rr} R:R"
                    }
    except Exception:
        pass
    return None


def find_sweep(m15, side):
    """Sab se taza liquidity sweep + reclaim dhoondta hai. Returns (index, extreme, level) ya None."""
    n = len(m15["close"])
    lo = cfg.SWING_LOOKBACK_15M
    for s in range(n - 1, n - 1 - cfg.SWEEP_WINDOW_15M, -1):
        if s - lo < 0:
            break
        if side == "BUY":
            level = min(m15["low"][s - lo:s])
            if m15["low"][s] < level:
                if m15["close"][s] > level:
                    return s, m15["low"][s], level
                for k in range(s + 1, min(s + 4, n)):
                    if m15["close"][k] > level:
                        extreme = min(m15["low"][s:k + 1])
                        return k, extreme, level
        else:
            level = max(m15["high"][s - lo:s])
            if m15["high"][s] > level:
                if m15["close"][s] < level:
                    return s, m15["high"][s], level
                for k in range(s + 1, min(s + 4, n)):
                    if m15["close"][k] < level:
                        extreme = max(m15["high"][s:k + 1])
                        return k, extreme, level
    return None


def _last_pivot(series, s, kind, k=2):
    """Sweep se pehle ka sab se taza asli swing (fractal: dono taraf k candles se upar/neeche)."""
    lo = max(k, s - cfg.SWING_LOOKBACK_15M)
    for i in range(s - k - 1, lo - 1, -1):
        win = series[i - k:i] + series[i + 1:i + k + 1]
        if len(win) < 2 * k:
            continue
        if kind == "high" and all(series[i] > x for x in win):
            return series[i]
        if kind == "low" and all(series[i] < x for x in win):
            return series[i]
    return None


def find_mss(m15, side, s):
    """
    CHoCH / MSS Engine (Change of Character / Market Structure Shift):
    SMC traders call it CHoCH, ICT traders call it MSS.
    Sweep ke BAAD ki kisi closed candle ne prior opposing swing point toda?
    Immediate micro-swing point: sweep candle se pehle ki 1-3 bars ka high/low.
    """
    pre = getattr(cfg, "MSS_PRE_BARS", 3)
    n = len(m15["close"])
    look_start = max(0, s - pre)
    if side == "BUY":
        piv = _last_pivot(m15["high"], s, "high")
        prior_highs = m15["high"][look_start:s]
        lvl = piv if piv is not None else (max(prior_highs) if prior_highs else m15["high"][s])
        for j in range(s + 1, n):
            if m15["close"][j] > lvl:
                return True, lvl, j
        return False, lvl, None
    piv = _last_pivot(m15["low"], s, "low")
    prior_lows = m15["low"][look_start:s]
    lvl = piv if piv is not None else (min(prior_lows) if prior_lows else m15["low"][s])
    for j in range(s + 1, n):
        if m15["close"][j] < lvl:
            return True, lvl, j
    return False, lvl, None


def find_bos(m15, side, mss_idx, mss_level):
    """
    BOS (Break of Structure - Trend Continuation) Engine:
    CHoCH / MSS confirm hone ke baad, agar price next interim swing level ko tod kar
    trend ki direction mein body close kar de, to yeh strong BOS continuation hai.
    """
    if mss_idx is None:
        return False, None
    n = len(m15["close"])
    if mss_idx >= n - 1:
        return False, None
    
    if side == "BUY":
        interim_high = max(m15["high"][mss_idx:min(mss_idx + 4, n)])
        for j in range(mss_idx + 1, n):
            if m15["close"][j] > interim_high and interim_high > mss_level:
                return True, round(interim_high, 2)
        return False, round(interim_high, 2)
    else:
        interim_low = min(m15["low"][mss_idx:min(mss_idx + 4, n)])
        for j in range(mss_idx + 1, n):
            if m15["close"][j] < interim_low and interim_low < mss_level:
                return True, round(interim_low, 2)
        return False, round(interim_low, 2)


def find_trend_continuation(m15, side, atr_1h):
    """
    Institutional 4H-Aligned Trend Continuation Engine:
    Jab 4H trend mazboot BULL/BEAR ho aur price 20-bar (5h) outer extreme ko sweep kiye baghair
    pullback karke trend ki direction mein continuation de:
      1) BOS + Pullback: pullback ke baad local swing break + strong displacement close
      2) INT_SW: internal 5-bar pullback high/low ka sweep + reclaim
      3) FVG_PB: recent M15 Fair Value Gap test karke trend direction mein engulfing close
    Returns dict {idx, extreme, level, tag, disp, trigger_idx} ya None.
    """
    n = len(m15.get("close", []))
    if n < 30 or not atr_1h or atr_1h <= 0:
        return None
    i = n - 1
    c, o = m15["close"][i], m15["open"][i]
    disp = (c - o) if side == "BUY" else (o - c)
    min_disp = getattr(cfg, "CONTINUATION_MIN_DISPLACEMENT_ATR", 0.30) * atr_1h

    lb_pb = getattr(cfg, "CONTINUATION_PB_LOOKBACK", 4)
    lb_bos = getattr(cfg, "CONTINUATION_BOS_LOOKBACK", 6)
    lb_sw = getattr(cfg, "CONTINUATION_INT_SWEEP_LOOKBACK", 5)
    lb_fvg = getattr(cfg, "CONTINUATION_FVG_LOOKBACK", 10)
    min_pb_pct = getattr(cfg, "CONTINUATION_MIN_PB_RANGE_PCT", 20.0)

    rh_6h = max(m15["high"][i - 24:i + 1])
    rl_6h = min(m15["low"][i - 24:i + 1])
    rng_6h = rh_6h - rl_6h
    if rng_6h <= 0:
        return None

    buy = (side == "BUY")
    pb_slice = (m15["low"] if buy else m15["high"])[i - lb_pb:i + 1]
    pb_ext = min(pb_slice) if buy else max(pb_slice)
    pb_depth = ((rh_6h - pb_ext) if buy else (pb_ext - rl_6h)) / rng_6h * 100.0
    pb_ok = pb_depth >= min_pb_pct

    cand = None
    trig_i = i
    used_disp = disp
    # 1) Pullback + local BOS breakout/breakdown (immediate closed bar)
    if disp >= min_disp and pb_ok and getattr(cfg, "ENABLE_CONT_BOS", True):
        if buy:
            had_pb = any(m15["close"][k] < m15["open"][k] for k in range(i - lb_pb, i))
            prev_lvl = max(m15["high"][i - lb_bos:i])
            if had_pb and c > prev_lvl >= m15["close"][i - 1]:
                sw_i = (i - lb_pb) + pb_slice.index(pb_ext)
                cand = (sw_i, pb_ext, prev_lvl, "BOS")
        else:
            had_pb = any(m15["close"][k] > m15["open"][k] for k in range(i - lb_pb, i))
            prev_lvl = min(m15["low"][i - lb_bos:i])
            if had_pb and c < prev_lvl <= m15["close"][i - 1]:
                sw_i = (i - lb_pb) + pb_slice.index(pb_ext)
                cand = (sw_i, pb_ext, prev_lvl, "BOS")

    # 1b) Delayed 1-2 bar pullback retest after strong BOS displacement candle
    if cand is None and getattr(cfg, "ENABLE_CONT_BOS", True) and getattr(cfg, "ENABLE_CONT_BOS_PULLBACK", True):
        min_bos_disp = max(min_disp, getattr(cfg, "CONTINUATION_BOS_PB_DISP_ATR", 0.35) * atr_1h)
        for j in (i - 1, i - 2):
            if j < 24 or j - lb_bos < 0 or j - lb_pb < 0:
                continue
            jc, jo = m15["close"][j], m15["open"][j]
            j_disp = (jc - jo) if buy else (jo - jc)
            if j_disp < min_bos_disp:
                continue
            j_rh = max(m15["high"][j - 24:j + 1])
            j_rl = min(m15["low"][j - 24:j + 1])
            if j_rh <= j_rl:
                continue
            j_pb_slice = (m15["low"] if buy else m15["high"])[j - lb_pb:j + 1]
            j_ext = min(j_pb_slice) if buy else max(j_pb_slice)
            j_depth = ((j_rh - j_ext) if buy else (j_ext - j_rl)) / (j_rh - j_rl) * 100.0
            if j_depth < min_pb_pct:
                continue
            if buy:
                had_pb_j = any(m15["close"][k] < m15["open"][k] for k in range(j - lb_pb, j))
                prev_lvl_j = max(m15["high"][j - lb_bos:j])
                retested = min(m15["low"][j + 1:i + 1]) <= prev_lvl_j + 0.35 * atr_1h
                if had_pb_j and jc > prev_lvl_j >= m15["close"][j - 1] and retested and c > j_ext and c >= prev_lvl_j - 0.35 * atr_1h:
                    sw_i = (j - lb_pb) + j_pb_slice.index(j_ext)
                    cand = (sw_i, min(j_ext, min(m15["low"][j + 1:i + 1])), prev_lvl_j, "BOS")
                    trig_i = j
                    used_disp = j_disp
                    break
            else:
                had_pb_j = any(m15["close"][k] > m15["open"][k] for k in range(j - lb_pb, j))
                prev_lvl_j = min(m15["low"][j - lb_bos:j])
                retested = max(m15["high"][j + 1:i + 1]) >= prev_lvl_j - 0.35 * atr_1h
                if had_pb_j and jc < prev_lvl_j <= m15["close"][j - 1] and retested and c < j_ext and c <= prev_lvl_j + 0.35 * atr_1h:
                    sw_i = (j - lb_pb) + j_pb_slice.index(j_ext)
                    cand = (sw_i, max(j_ext, max(m15["high"][j + 1:i + 1])), prev_lvl_j, "BOS")
                    trig_i = j
                    used_disp = j_disp
                    break

    # 2) Internal pullback sweep + reclaim
    if cand is None and disp >= min_disp and pb_ok and getattr(cfg, "ENABLE_CONT_INT_SW", True):
        if buy:
            lvl = min(m15["low"][i - lb_sw:i])
            prev_sw_lvl = min(m15["low"][i - 1 - lb_sw:i - 1])
            if m15["low"][i] < lvl and c > lvl:
                cand = (i, m15["low"][i], lvl, "INT_SW")
            elif m15["low"][i - 1] < prev_sw_lvl and c > m15["high"][i - 1]:
                cand = (i - 1, min(m15["low"][i - 1], m15["low"][i]), prev_sw_lvl, "INT_SW")
        else:
            lvl = max(m15["high"][i - lb_sw:i])
            prev_sw_lvl = max(m15["high"][i - 1 - lb_sw:i - 1])
            if m15["high"][i] > lvl and c < lvl:
                cand = (i, m15["high"][i], lvl, "INT_SW")
            elif m15["high"][i - 1] > prev_sw_lvl and c < m15["low"][i - 1]:
                cand = (i - 1, max(m15["high"][i - 1], m15["high"][i]), prev_sw_lvl, "INT_SW")

    # 3) Pullback tap into recent M15 FVG + strong engulfing rejection
    if cand is None and disp >= min_disp and pb_ok and getattr(cfg, "ENABLE_CONT_FVG_PB", True):
        for f in range(i - 4, max(-1, i - lb_fvg - 1), -1):
            if buy:
                if m15["low"][f + 2] > m15["high"][f]:
                    gap_bot, gap_top = m15["high"][f], m15["low"][f + 2]
                    pb_lo = min(m15["low"][i - 2:i + 1])
                    if any(m15["low"][k] <= gap_top for k in range(i - 2, i + 1)) and c > m15["high"][i - 1]:
                        if pb_lo >= gap_bot - 0.5 * atr_1h:
                            sw_i = (i - 2) + m15["low"][i - 2:i + 1].index(pb_lo)
                            cand = (sw_i, pb_lo, gap_top, "FVG_PB")
                            break
            else:
                if m15["high"][f + 2] < m15["low"][f]:
                    gap_bot, gap_top = m15["high"][f + 2], m15["low"][f]
                    pb_hi = max(m15["high"][i - 2:i + 1])
                    if any(m15["high"][k] >= gap_bot for k in range(i - 2, i + 1)) and c < m15["low"][i - 1]:
                        if pb_hi <= gap_top + 0.5 * atr_1h:
                            sw_i = (i - 2) + m15["high"][i - 2:i + 1].index(pb_hi)
                            cand = (sw_i, pb_hi, gap_bot, "FVG_PB")
                            break

    if cand is None:
        return None

    sw_idx, ext, lvl, tag = cand
    buf = max(getattr(cfg, "SL_STRUCT_BUFFER_ATR", 0.15) * atr_1h, 0.30)
    sl_dist = max(getattr(cfg, "SWING_15M_MIN_SL_ATR", 0.35) * atr_1h, (c - ext + buf) if buy else (ext - c + buf))
    if sl_dist > getattr(cfg, "CONTINUATION_MAX_SL_ATR", 1.60) * atr_1h:
        return None
    return {
        "idx": sw_idx, "trigger_idx": trig_i, "extreme": float(ext),
        "level": float(lvl), "tag": tag, "disp": round(used_disp, 2)
    }


def classify_h4_trend_7tier(h4, h1=None):
    """
    7-Tier Non-Lookahead H4 Trend & Transition Classifier:
      STRONG_BULL | BULL | EMERGING_BULL | NEUTRAL_RANGE | EMERGING_BEAR | BEAR | STRONG_BEAR
    Combines EMA50/EMA200 alignment & slope, confirmed H4 swings (HH/HL vs LH/LL),
    ATR-normalized displacement, and H1 structural confirmation.
    """
    if not h4 or len(h4.get("close") or []) < 205:
        return {"tier": "NEUTRAL_RANGE", "legacy_trend": "NEUTRAL", "reasons": ["Insufficient H4 history (<205 bars)"]}
    cl = h4["close"]
    e50 = ema(cl, cfg.EMA_FAST)
    e200 = ema(cl, cfg.EMA_SLOW)
    e50_prev = ema(cl[:-4], cfg.EMA_FAST) if len(cl) >= cfg.EMA_FAST + 5 else e50
    c4 = cl[-1]
    atr4 = atr(h4["high"], h4["low"], cl, 14) or 20.0

    sw = detect_swings(h4, n_left=3, n_right=3, timeframe="H4")
    hi_sw = [s["price"] for s in sw if (s.get("kind") == "high" or s.get("type") == "SWING_HIGH")]
    lo_sw = [s["price"] for s in sw if (s.get("kind") == "low" or s.get("type") == "SWING_LOW")]
    hh_hl = len(hi_sw) >= 2 and len(lo_sw) >= 2 and hi_sw[-1] > hi_sw[-2] and lo_sw[-1] > lo_sw[-2]
    lh_ll = len(hi_sw) >= 2 and len(lo_sw) >= 2 and hi_sw[-1] < hi_sw[-2] and lo_sw[-1] < lo_sw[-2]
    hl_only = len(lo_sw) >= 2 and lo_sw[-1] > lo_sw[-2]
    lh_only = len(hi_sw) >= 2 and hi_sw[-1] < hi_sw[-2]

    h1_bull = h1_bear = False
    if h1 and len(h1.get("close") or []) >= 55:
        h1_e20 = ema(h1["close"], 20)
        h1_e50 = ema(h1["close"], 50)
        if h1_e20 and h1_e50:
            h1_bull = h1["close"][-1] > h1_e20 > h1_e50
            h1_bear = h1["close"][-1] < h1_e20 < h1_e50

    slope_up = e50_prev is not None and e50 > e50_prev
    slope_dn = e50_prev is not None and e50 < e50_prev
    disp_up = (c4 - cl[-4]) >= 0.8 * atr4 if len(cl) >= 4 else False
    disp_dn = (cl[-4] - c4) >= 0.8 * atr4 if len(cl) >= 4 else False

    reasons = [
        f"H4 Close={c4:.2f}", f"EMA50={e50:.2f}", f"EMA200={e200:.2f}",
        f"Swings={'HH/HL' if hh_hl else ('LH/LL' if lh_ll else ('HL' if hl_only else ('LH' if lh_only else 'MIXED')))}",
        f"H1={'BULL' if h1_bull else ('BEAR' if h1_bear else 'NEUTRAL')}",
    ]

    if c4 > e50 > e200:
        tier = "STRONG_BULL" if (hh_hl and slope_up and (h1_bull or disp_up)) else "BULL"
        return {"tier": tier, "legacy_trend": "BULL", "reasons": reasons}
    if c4 < e50 < e200:
        tier = "STRONG_BEAR" if (lh_ll and slope_dn and (h1_bear or disp_dn)) else "BEAR"
        return {"tier": tier, "legacy_trend": "BEAR", "reasons": reasons}
    if c4 > e50 and (slope_up or hl_only or h1_bull):
        reasons.append("Price > H4 EMA50 with emerging bullish structure/slope despite EMA200 overhead")
        return {"tier": "EMERGING_BULL", "legacy_trend": "NEUTRAL", "reasons": reasons}
    if c4 < e50 and (slope_dn or lh_only or h1_bear):
        reasons.append("Price < H4 EMA50 with emerging bearish structure/slope despite EMA200 below")
        return {"tier": "EMERGING_BEAR", "legacy_trend": "NEUTRAL", "reasons": reasons}
    return {"tier": "NEUTRAL_RANGE", "legacy_trend": "NEUTRAL", "reasons": reasons}


def audit_candidate_zones(m15, side, atr_1h, current_price, fvg_deep=None, struct_events=None):
    """
    Audits ALL chart-visible unmitigated FVGs and Order Blocks against execution rules:
      creation timestamp, mitigation status, expiry, actual closed-bar retest after creation,
      distance in ATR, and priority — returning exact rejection reasons per zone instead of 'zone nahi'.
    """
    n = len(m15.get("close") or [])
    if n < 10 or atr_1h is None or atr_1h <= 0:
        return {"actionable_zone": None, "zone_retested": False, "candidate_zones": [], "summary_reason": "Insufficient M15 candles"}

    fvg_deep = fvg_deep or detect_fvgs_ifvgs_bpr(m15, atr_val=atr_1h, timeframe="M15")
    struct_events = struct_events or detect_structure_events(m15, atr_val=atr_1h, timeframe="M15")
    exp_bars = int(getattr(cfg, "FVG_EXPIRE_BARS", 100))
    candidates = []

    for f in (fvg_deep.get("fvgs") or []):
        if f.get("direction") != side:
            continue
        f_idx = int(f.get("confirmed_idx") if f.get("confirmed_idx") is not None else (f.get("idx") or (n - 3)))
        top = float(f.get("zone_high") if f.get("zone_high") is not None else f.get("top", 0.0))
        bot = float(f.get("zone_low") if f.get("zone_low") is not None else f.get("bottom", 0.0))
        mid = round(0.5 * (top + bot), 2)
        age = (n - 1) - f_idx
        st_f = str(f.get("status") or "").lower()
        mitigated = bool(f.get("mitigated", st_f == "mitigated"))
        retested = any(
            m15["low"][j] <= top and m15["high"][j] >= bot
            for j in range(min(n, f_idx + 1), n)
        )
        dist_atr = round(abs(current_price - mid) / atr_1h, 2)
        rejs = []
        if mitigated:
            rejs.append("Already mitigated")
        if age > exp_bars or st_f == "expired":
            rejs.append(f"Expired ({age} > {exp_bars} bars)")
        if not retested:
            rejs.append(f"Price has not retested zone [${bot:.2f}-${top:.2f}] (cur {current_price:.2f}, {dist_atr}x ATR away)")
        elif dist_atr > 1.25:
            rejs.append(f"Too far from zone ({dist_atr}x ATR > 1.25x)")
        candidates.append({
            "type": "FVG",
            "side": side,
            "top": round(top, 2),
            "bottom": round(bot, 2),
            "created_ts": int(m15["time"][f_idx]) if 0 <= f_idx < n else None,
            "age_bars": age,
            "mitigated": mitigated,
            "retested": retested,
            "distance_atr": dist_atr,
            "actionable": len(rejs) == 0,
            "rejection_reasons": rejs,
        })

    for ev in struct_events[-8:]:
        if ev.get("direction") != side:
            continue
        b_idx = int(ev.get("confirmed_idx") or ev.get("idx") or (n - 2))
        ob = find_order_block(m15, side, max(1, b_idx - 6), b_idx, max_idx=max(1, b_idx - 1))
        if not ob.get("ob_found"):
            continue
        ob_idx = int(ob.get("ob_idx") or max(0, b_idx - 1))
        top, bot = float(ob["ob_top"]), float(ob["ob_bottom"])
        mid = round(0.5 * (top + bot), 2)
        age = (n - 1) - ob_idx
        retested = any(
            m15["low"][j] <= top and m15["high"][j] >= bot
            for j in range(min(n, b_idx + 1), n)
        )
        mitigated = any(
            (m15["low"][j] < bot if side == "BUY" else m15["high"][j] > top)
            for j in range(min(n, b_idx + 1), n)
        )
        dist_atr = round(abs(current_price - mid) / atr_1h, 2)
        rejs = []
        if mitigated:
            rejs.append("OB invalidated/broken past far edge")
        if age > exp_bars:
            rejs.append(f"OB expired ({age} > {exp_bars} bars)")
        if not retested:
            rejs.append(f"Chart OB [${bot:.2f}-${top:.2f}] awaiting pullback retest ({dist_atr}x ATR away)")
        candidates.append({
            "type": "OB",
            "side": side,
            "top": round(top, 2),
            "bottom": round(bot, 2),
            "created_ts": int(m15["time"][ob_idx]) if 0 <= ob_idx < n else None,
            "age_bars": age,
            "mitigated": mitigated,
            "retested": retested,
            "distance_atr": dist_atr,
            "actionable": len(rejs) == 0,
            "rejection_reasons": rejs,
        })

    act = next((c for c in reversed(candidates) if c["actionable"]), None)
    any_retested = any(c["retested"] and not c["mitigated"] for c in candidates)
    if act:
        summary = f"Actionable {act['type']} [${act['bottom']}-${act['top']}] confirmed retest"
    elif candidates:
        last_c = candidates[-1]
        summary = f"{len(candidates)} chart zone(s) found — top {last_c['type']} rejected: {'; '.join(last_c['rejection_reasons'])}"
    else:
        summary = f"No unmitigated M15 {side} FVG/OB zone currently formed"
    return {
        "actionable_zone": act,
        "zone_retested": any_retested,
        "candidate_zones": candidates[-6:],
        "summary_reason": summary,
    }


def evaluate_intraday_transition_setup(h4_tier, h1, m15, m5, side, atr_1h, spread=0.30, news_blocked=False):
    """
    Symmetrical Research Strategy for H4 EMERGING / NEUTRAL_RANGE Transitions (Section 4).
    Strictly research-only unless ENABLE_INTRADAY_TRANSITION_LIVE is approved post-OOS validation.
    """
    out = {"detected": False, "side": side, "status": "REJECTED", "reasons": [], "plan": None}
    if news_blocked:
        out["reasons"].append("News blackout / fail-closed block")
        return out
    if float(spread or 0.0) > float(getattr(cfg, "MAX_SPREAD_USD", 1.50)):
        out["reasons"].append(f"Spread ${spread:.2f} too wide")
        return out
    if side == "BUY" and h4_tier in ("BEAR", "STRONG_BEAR"):
        out["reasons"].append(f"Opposing H4 pressure ({h4_tier})")
        return out
    if side == "SELL" and h4_tier in ("BULL", "STRONG_BULL"):
        out["reasons"].append(f"Opposing H4 pressure ({h4_tier})")
        return out

    if not m15 or len(m15.get("close") or []) < 25 or not m5 or len(m5.get("close") or []) < 10:
        out["reasons"].append("Insufficient M15/M5 candles")
        return out

    h1_ok = False
    if h1 and len(h1.get("close") or []) >= 55:
        e20, e50 = ema(h1["close"], 20), ema(h1["close"], 50)
        if e20 and e50:
            h1_ok = (h1["close"][-1] > e20 > e50) if side == "BUY" else (h1["close"][-1] < e20 < e50)

    ev15 = detect_structure_events(m15, atr_val=atr_1h, timeframe="M15")
    bos15 = any(e.get("direction") == side and (e.get("type") or e.get("event")) in ("BOS", "CHoCH") for e in ev15[-4:])
    if not (h1_ok or bos15):
        out["reasons"].append(f"No H1/M15 {side} structure transition yet (H4={h4_tier})")
        out["status"] = "WAITING FOR CONFIRMATION"
        return out

    sw15 = detect_swings(m15, n_left=2, n_right=2, timeframe="M15")
    same_sw = [
        s["price"] for s in sw15
        if (s.get("kind") == ("low" if side == "BUY" else "high")
            or s.get("type") == ("SWING_LOW" if side == "BUY" else "SWING_HIGH"))
    ]
    seq_ok = len(same_sw) >= 2 and ((same_sw[-1] > same_sw[-2]) if side == "BUY" else (same_sw[-1] < same_sw[-2]))
    if not seq_ok:
        out["reasons"].append("Confirmed HL (for BUY) / LH (for SELL) pending on M15")
        out["status"] = "WAITING FOR CONFIRMATION"
        return out

    c15, o15 = m15["close"][-1], m15["open"][-1]
    disp = ((c15 - o15) >= 0.30 * atr_1h) if side == "BUY" else ((o15 - c15) >= 0.30 * atr_1h)
    z_aud = audit_candidate_zones(m15, side, atr_1h, m15["close"][-1])
    if not z_aud["zone_retested"] and not z_aud["candidate_zones"]:
        out["reasons"].append("No valid FVG/OB pullback zone detected")
        out["status"] = "WAITING FOR CONFIRMATION"
        return out
    if not z_aud["zone_retested"]:
        out["reasons"].append(z_aud["summary_reason"])
        out["status"] = "WAITING FOR RETEST"
        return out

    c5, o5 = m5["close"][-1], m5["open"][-1]
    m5_conf = (c5 > o5) if side == "BUY" else (c5 < o5)
    if not (disp or m5_conf):
        out["reasons"].append("Awaiting M5/M15 bullish/bearish displacement confirmation")
        out["status"] = "WAITING FOR CONFIRMATION"
        return out

    entry = round(float(c5), 2)
    sl_ref = min(m15["low"][-6:]) if side == "BUY" else max(m15["high"][-6:])
    sl = round(sl_ref - 1.50 if side == "BUY" else sl_ref + 1.50, 2)
    sl_dist = abs(entry - sl)
    if sl_dist < max(3.0, 0.50 * atr_1h) or sl_dist > max(22.0, 1.65 * atr_1h):
        out["reasons"].append(f"SL distance ${sl_dist:.2f} outside ATR bounds")
        out["status"] = "REJECTED"
        return out

    tp1 = round(entry + (1.5 * sl_dist if side == "BUY" else -1.5 * sl_dist), 2)
    tp2 = round(entry + (2.5 * sl_dist if side == "BUY" else -2.5 * sl_dist), 2)
    out.update({
        "detected": True,
        "status": "APPROVED" if getattr(cfg, "ENABLE_INTRADAY_TRANSITION_LIVE", False) else "DETECTED",
        "reasons": [] if getattr(cfg, "ENABLE_INTRADAY_TRANSITION_LIVE", False) else ["Research-only mode (requires OOS validation pass before live auto-activation)"],
        "plan": {"entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2, "sl_dist": round(sl_dist, 2), "net_rr": 1.5},
    })
    return out


def run_agent_3(source, side, in_killzone=True, session_name=None):
    h4 = source.get_rates("H4", cfg.H4_BARS)
    h1 = source.get_rates("H1", cfg.H1_BARS)
    m15 = source.get_rates("M15", cfg.M15_BARS)
    if not h4 or not h1 or not m15:
        return _fail("MT5 se H4/H1/M15 data nahi mila (fail closed)")

    now_dt = datetime.fromtimestamp(m15["time"][-1], tz=timezone.utc) if m15.get("time") else datetime.now(timezone.utc)
    if session_name is None:
        mins = now_dt.hour * 60 + now_dt.minute
        if _hm(getattr(cfg, "ASIAN_START_UTC", "00:00")) <= mins < _hm(getattr(cfg, "ASIAN_END_UTC", "06:00")):
            session_name = "ASIAN"
        elif _hm(cfg.LONDON_START_UTC) <= mins < _hm(cfg.LONDON_END_UTC):
            session_name = "LONDON"
        elif _hm(cfg.NY_START_UTC) <= mins < _hm(cfg.NY_END_UTC):
            session_name = "NEW YORK"
        else:
            session_name = "OFF-SESSION"

    e50, e200 = ema(h4["close"], cfg.EMA_FAST), ema(h4["close"], cfg.EMA_SLOW)
    atr_1h = atr(h1["high"], h1["low"], h1["close"], cfg.ATR_PERIOD)
    if e50 is None or e200 is None:
        return _fail(f"4H trend ke liye {cfg.EMA_SLOW}+ candles chahiye (mile {len(h4['close'])})")
    if atr_1h is None or len(h1["close"]) < cfg.DEALING_RANGE_BARS_1H:
        return _fail("1H ATR/range ke liye kafi candles nahi")

    c4 = h4["close"][-1]
    h4_7tier = classify_h4_trend_7tier(h4, h1=h1)
    trend = h4_7tier["legacy_trend"]
    trend_detailed = h4_7tier["tier"]
    strict = getattr(cfg, "REQUIRE_4H_TREND_STRICT", False)
    if strict:
        trend_ok = (side == "BUY" and trend == "BULL") or (side == "SELL" and trend == "BEAR")
    else:
        # Balanced Institutional SMC Rule:
        # 1) Counter-trend traps strictly blocked:
        #    - 4H BEAR completely blocks BUY (no buying into macro downtrend)
        #    - 4H BULL completely blocks SELL (no selling into macro uptrend)
        # 2) 4H NEUTRAL (Consolidation / Dealing Range):
        #    - In a 4H dealing range, Smart Money trades the extremes:
        #      BUY at Discount (<40%) and SELL at Premium (>60%).
        #    - Both sides are valid at their respective range extremes once liquidity is swept.
        if side == "BUY":
            trend_ok = (trend != "BEAR")
        else:
            trend_ok = (trend != "BULL")

    rng_h = max(h1["high"][-cfg.DEALING_RANGE_BARS_1H:])
    rng_l = min(h1["low"][-cfg.DEALING_RANGE_BARS_1H:])
    if rng_h <= rng_l:
        return _fail("1H dealing range invalid")
    pos = (m15["close"][-1] - rng_l) / (rng_h - rng_l) * 100.0

    use_rev_sweep = bool(getattr(cfg, "ENABLE_SWEEP_MSS_REVERSAL", True))
    sw = find_sweep(m15, side) if use_rev_sweep else None
    sweep_ok, mss_ok = False, False
    sweep_reason = (f"Pichli {cfg.SWEEP_WINDOW_15M} closed 15m candles mein liquidity sweep+reclaim nahi"
                    if use_rev_sweep else "Trend Continuation BOS pullback setup ka wait hai")
    mss_reason = "Sweep nahi, isliye CHoCH / MSS nahi" if use_rev_sweep else "4H Trend Continuation BOS confirmation abhi nahi"
    sweep_idx = sweep_extreme = sweep_level = mss_level = mss_idx = None
    bos_ok, bos_level = False, None
    if sw:
        sweep_idx, sweep_extreme, sweep_level = sw
        sweep_ok = True
        sweep_reason = f"{'Sell-side' if side == 'BUY' else 'Buy-side'} liquidity {sweep_level:.2f} sweep + reclaim (extreme {sweep_extreme:.2f})"
        mss_ok, mss_level, mss_idx = find_mss(m15, side, sweep_idx)
        if mss_ok:
            # Guardrail 1: MSS age limit (stale signal prevention)
            mss_age_bars = (len(m15["close"]) - 1) - mss_idx
            max_age_bars = getattr(cfg, "MSS_MAX_AGE_BARS", 6)
            if mss_age_bars > max_age_bars:
                mss_ok = False
                mss_reason = f"CHoCH / MSS purana ho chuka hai ({mss_age_bars} candles = {mss_age_bars * 15} min pehle). Fresh setup ka wait karein."
            else:
                # Guardrail 2: Distance limit (chasing prevention)
                cur_px = m15["close"][-1]
                mss_dist = abs(cur_px - mss_level)
                max_dist = getattr(cfg, "MSS_MAX_ATR_DIST", 1.0) * atr_1h
                if mss_dist > max_dist:
                    mss_ok = False
                    mss_reason = f"Price CHoCH level se bohot door nikal chuki hai (${mss_dist:.2f} > {getattr(cfg, 'MSS_MAX_ATR_DIST', 1.0)}x ATR = ${max_dist:.2f}). Chasing strictly blocked!"
                else:
                    mss_reason = f"15m CHoCH / MSS: candle ne {mss_level:.2f} {'ke upar' if side == 'BUY' else 'ke neeche'} close kiya ({mss_age_bars} bars ago)"
                    bos_ok, bos_level = find_bos(m15, side, mss_idx, mss_level)
        else:
            mss_reason = f"CHoCH / MSS abhi nahi: {mss_level:.2f} {'ke upar' if side == 'BUY' else 'ke neeche'} close chahiye"

    cont_ok, cont_tag = False, None
    cont_candidate = find_trend_continuation(m15, side, atr_1h)
    continuation_status = "APPROVED" if cont_candidate else "WAITING FOR CONFIRMATION"
    continuation_reasons = []
    if cont_candidate and not (side == "BUY" and trend == "BULL") and not (side == "SELL" and trend == "BEAR"):
        continuation_status = "REJECTED"
        continuation_reasons.append(f"H4 legacy EMA alignment is {trend} ({trend_detailed}), strict continuation requires BULL/BEAR")
    elif not cont_candidate:
        continuation_reasons.append("No M15 BOS/pullback continuation displacement candle formed")

    in_strict_trend = (side == "BUY" and trend == "BULL") or (side == "SELL" and trend == "BEAR")
    if not (sweep_ok and mss_ok) and in_strict_trend and getattr(cfg, "ENABLE_TREND_CONTINUATION", True):
        cont = cont_candidate
        if cont:
            cont_ok = True
            cont_tag = cont["tag"]
            sweep_ok = True
            mss_ok = True
            sweep_idx = cont["idx"]
            sweep_extreme = cont["extreme"]
            sweep_level = cont["level"]
            mss_idx = cont["trigger_idx"]
            mss_level = cont["level"]
            if cont_tag == "BOS":
                bos_ok = True
                bos_level = round(cont["level"], 2)
            sweep_reason = (f"Trend Continuation ({cont_tag}): {'Bullish' if side == 'BUY' else 'Bearish'} pullback @ "
                            f"{sweep_extreme:.2f} (lvl {sweep_level:.2f})")
            mss_reason = f"4H {trend} Continuation {cont_tag} @ {mss_level:.2f} (Disp ${cont['disp']:.2f})"

    rv = rvol(m15["vol"], cfg.RVOL_LOOKBACK)
    best_rv = rv
    if sweep_idx is not None:
        cand = []
        # Sirf sweep candle aur MSS candle ka RVOL (pehle sweep ke baad ki har candle ka max liya jata tha = cherry-picking)
        for j in sorted({sweep_idx, mss_idx if mss_idx is not None else sweep_idx}):
            avg = sum(m15["vol"][j - cfg.RVOL_LOOKBACK:j]) / cfg.RVOL_LOOKBACK if j >= cfg.RVOL_LOOKBACK else 0
            if avg > 0:
                cand.append(m15["vol"][j] / avg)
        if cand:
            best_rv = max(cand)
    rvol_pass = best_rv is not None and best_rv >= cfg.RVOL_MIN

    # Major Institutional Liquidity Check (Asian High/Low, PDH/PDL & PWH/PWL)
    levels = get_major_liquidity_levels(m15)
    w_levels = get_weekly_levels(source)
    major_sweep_tag = None
    if sweep_extreme is not None:
        # v8.3 (MAJOR_SWEEP_STRICT=True): level sach mein SWEEP hua ho = extreme ne level cross kiya AUR reclaim close level ke andar wapas.
        # Pehle sirf "extreme >= level" tha: price level se $100+ upar ho to bhi (e.g. Prior Asian High 4009 vs
        # extreme 4138) 'swept' maan liya jata tha.
        rc = m15["close"][sweep_idx]
        strict_major = getattr(cfg, "MAJOR_SWEEP_STRICT", False)   # default False = purana behaviour (approval pending)
        if side == "BUY":
            cands = [("Asian Low", levels.get("asia_low")), ("Prior Asian Low", levels.get("prev_asia_low")),
                     ("Previous Week Low", w_levels.get("pwl")), ("Previous Day Low", levels.get("pdl"))]
            hit = (lambda L: sweep_extreme <= L < rc) if strict_major else (lambda L: sweep_extreme <= L)
        else:
            cands = [("Asian High", levels.get("asia_high")), ("Prior Asian High", levels.get("prev_asia_high")),
                     ("Previous Week High", w_levels.get("pwh")), ("Previous Day High", levels.get("pdh"))]
            hit = (lambda L: rc < L <= sweep_extreme) if strict_major else (lambda L: sweep_extreme >= L)
        for nm, L in cands:
            if L and hit(L):
                major_sweep_tag = f"{nm} ({L:.2f}) Swept"
                break

    # Higher Timeframe (4H / 1H) Fair Value Gap Engine
    htf_fvg = find_htf_fvg(h4, h1, side, m15["close"][-1], atr_1h)

    # RSI Momentum Divergence
    has_rsi_div, sweep_rsi = check_rsi_divergence(m15, side, sweep_idx)

    # FVG / 50% Equilibrium Retest Entry with Dynamic Mitigation Check
    fvg_info = find_fvg_and_retest(m15, side, sweep_idx, mss_idx, atr_1h)

    # ICT Institutional Order Block (OB) Engine — max_idx=mss_idx prevents post-MSS candle leakage
    ob_info = find_order_block(m15, side, sweep_idx, mss_idx, fvg_info, max_idx=mss_idx)

    # Deterministic SMC Structure, ADX, VWAP, IFVG/BPR, NDOG/NWOG & Displacement telemetry
    adx_1h_info = adx(h1["high"], h1["low"], h1["close"], int(getattr(cfg, "ADX_PERIOD", 14))) or {}
    vwap_15m_val = vwap(m15, start_ts=int(tu.trading_day_start_utc(now_dt, getattr(cfg, "TRADING_DAY_BOUNDARY", "18:00_ny")).timestamp()))
    atr_15m = atr(m15["high"], m15["low"], m15["close"], 14) or (atr_1h * 0.5)
    disp_info = evaluate_displacement(m15, mss_idx, atr_15m) if mss_idx is not None else {"atr_mult": None, "body_range_ratio": None, "is_displacement": False}
    fvg_deep = detect_fvgs_ifvgs_bpr(m15, atr_val=atr_1h, timeframe="M15")
    gaps_info = detect_ndog_nwog(m15, boundary=getattr(cfg, "TRADING_DAY_BOUNDARY", "18:00_ny"))
    dual_swings = detect_dual_swings(m15, timeframe="M15")
    struct_events = detect_structure_events(m15, atr_val=atr_1h, n_swing=int(getattr(cfg, "SWING_N_M15", 3)), timeframe="M15")
    zone_audit = audit_candidate_zones(m15, side, atr_1h, m15["close"][-1], fvg_deep=fvg_deep, struct_events=struct_events)
    m5_rates = source.get_rates("M5", 12) if hasattr(source, "get_rates") else None
    transition_eval = evaluate_intraday_transition_setup(trend_detailed, h1, m15, m5_rates, side, atr_1h)
    sb_win = tu.get_silver_bullet_window(now_dt)
    fill_delay_bars = ((len(m15["close"]) - 1) - mss_idx) if mss_idx is not None else None

    # Institutional Round Numbers / Big Figures Engine
    rn_info = check_round_number_confluence(m15["close"][-1], sweep_extreme, atr_1h)

    # ICT London Open Judas Swing Engine
    judas_info = check_judas_swing(side, sweep_extreme, levels, now=now_dt)  # bar time, wall-clock nahi

    # Daily (D1) Candle Bias & True Midnight Open Anchor
    daily_info = get_daily_bias_and_open(source, m15)

    # Institutional Dealing Range check (Anti Catch-22 Engine):
    # Sweep origin, current close, aur ideal FVG/OB entry teeno consider hote hain
    pos_sweep = round((sweep_extreme - rng_l) / (rng_h - rng_l) * 100.0, 1) if sweep_extreme is not None else pos
    ideal_px = fvg_info.get("ideal_entry") or m15["close"][-1]
    pos_ideal = round((ideal_px - rng_l) / (rng_h - rng_l) * 100.0, 1)
    if side == "BUY":
        zone_ok = (pos <= cfg.DISCOUNT_MAX_PCT) or (pos_sweep <= cfg.DISCOUNT_MAX_PCT) or (pos_ideal <= cfg.DISCOUNT_MAX_PCT + 5.0)
        # Dynamic Trend Continuation: Strong BULL trend continuation buys allowed up to 65% on OB / BOS
        if not zone_ok and trend == "BULL" and (bos_ok or ob_info.get("ob_found")) and pos <= 65.0:
            zone_ok = True
    else:
        zone_ok = (pos >= cfg.PREMIUM_MIN_PCT) or (pos_sweep >= cfg.PREMIUM_MIN_PCT) or (pos_ideal >= cfg.PREMIUM_MIN_PCT - 5.0)
        # Dynamic Trend Continuation: Strong BEAR trend continuation sells allowed down to 35% on OB / BOS
        if not zone_ok and trend == "BEAR" and (bos_ok or ob_info.get("ob_found")) and pos >= 35.0:
            zone_ok = True

    # Pullback-validated 4H Trend Continuation: 48h range ke andar ya breakout par chase cap already check ho chuka hai
    if cont_ok:
        zone_ok = True

    a_plus_zone = (pos <= cfg.A_PLUS_DISCOUNT_PCT or pos_sweep <= cfg.A_PLUS_DISCOUNT_PCT) if side == "BUY" else (pos >= cfg.A_PLUS_PREMIUM_PCT or pos_sweep >= cfg.A_PLUS_PREMIUM_PCT)

    # Session-Aware Major Institutional Reversal Unlock:
    # 1. Asian session / low volume mein counter-trend knife catching strictly blocked (ALLOW_ASIAN_REVERSALS = False)
    # 2. Reversal is strictly blocked if opposing BOTH 4H Trend AND D1 Bias simultaneously
    is_asian_window = (session_name == "ASIAN") or (0 <= now_dt.hour < 6)
    allow_asian_rev = getattr(cfg, "ALLOW_ASIAN_REVERSALS", False)
    d1_b = (daily_info or {}).get("daily_bias")

    if getattr(cfg, "ALLOW_MAJOR_REVERSALS", True) and not trend_ok:
        can_reverse = True
        if is_asian_window and not allow_asian_rev:
            can_reverse = False  # Asian session mein knife-catching blocked
        
        # Hard Veto: Do not reverse against BOTH 4H Trend AND D1 Bias simultaneously
        if (side == "BUY" and trend == "BEAR" and d1_b == "BEAR"):
            can_reverse = False
        elif (side == "SELL" and trend == "BULL" and d1_b == "BULL"):
            can_reverse = False

        if can_reverse:
            if side == "BUY" and (major_sweep_tag is not None or (has_rsi_div and sweep_ok)):
                trend_ok = True
            elif side == "SELL" and (major_sweep_tag is not None or (has_rsi_div and sweep_ok)):
                trend_ok = True

    # ICT Optimal Trade Entry (OTE Fib Retracement 62% - 79%)
    ote_info = find_ote_levels(sweep_extreme, mss_level, side)

    # Liquidity Pools (Equal Highs EQH / Equal Lows EQL)
    eq_pools = find_equal_highs_lows(m15)

    # Inducement (IDM) Filter
    idm_info = find_inducement(m15, side, sweep_idx, mss_idx)

    # SMT Divergence Engine (Gold vs Silver)
    smt_info = check_smt_divergence(source, side, m15)

    # 5M Sniper Re-Entry Setup
    sniper_info = find_5m_sniper_setup(source, side, ob_info, fvg_info, m15)

    tradable = trend_ok and zone_ok and sweep_ok and mss_ok and rvol_pass
    of_info = orderflow.analyze(source, m15, side, sweep_idx, sweep_extreme,
                                fvg_info.get("ideal_entry") or m15["close"][-1], fvg_info, atr_1h)
    of_fails = orderflow.filter_failures(of_info) if sweep_ok else []
    if of_fails:
        tradable = False
    grade = "GRADE B"
    n_conf = 0
    bias_block = None
    if tradable:
        # A+ = major liquidity sweep + kam az kam A_PLUS_MIN_CONFLUENCES extra confluences + (volume ya killzone).
        # Pehle 11 cheezon ka OR tha, isliye taqreeban har signal A+ ban jata tha.
        confluences = [a_plus_zone, has_rsi_div, rn_info.get("rn_found"), judas_info.get("judas_found"),
                       fvg_info.get("fvg_fresh"), ob_info.get("ob_confluence"), bos_ok, smt_info.get("smt_found"),
                       idm_info.get("idm_swept"), htf_fvg.get("htf_fvg_found")]
        n_conf = sum(1 for c in confluences if c)
        is_a_plus = (major_sweep_tag is not None and n_conf >= getattr(cfg, "A_PLUS_MIN_CONFLUENCES", 2)
                     and (best_rv >= cfg.RVOL_A_PLUS or in_killzone))
        # D1 bias ke khilaf trade: extra confluences laazmi (Oct 16 jaisa BULL day par weak SELL block)
        against_bias = (side == "SELL" and d1_b == "BULL") or (side == "BUY" and d1_b == "BEAR")
        if against_bias and n_conf < getattr(cfg, "COUNTER_BIAS_MIN_CONFLUENCES", 3):
            tradable = False
            bias_block = (f"D1 bias {d1_b} ke khilaf {side} ke liye {getattr(cfg, 'COUNTER_BIAS_MIN_CONFLUENCES', 3)}+ "
                          f"confluences chahiye (mile {n_conf})")
        grade = ("GRADE A+" if is_a_plus else "GRADE A") if tradable else "GRADE B"

    return {
        "data_ok": True, "tradable": tradable, "grade": grade, "side": side, "in_killzone": bool(in_killzone),
        "session_name": session_name, "is_continuation": cont_ok,
        "setup_type": f"CONTINUATION_{cont_tag}" if cont_ok else "REVERSAL_SWEEP",
        "liquidity_levels": levels, "asia_high": levels.get("asia_high"), "asia_low": levels.get("asia_low"),
        "pdh": levels.get("pdh"), "pdl": levels.get("pdl"),
        "weekly_levels": w_levels, "pwh": w_levels.get("pwh"), "pwl": w_levels.get("pwl"), "weekly_open": w_levels.get("weekly_open"),
        "htf_fvg": htf_fvg, "htf_fvg_desc": htf_fvg.get("htf_fvg_desc"),
        "trend_4h": trend, "trend_4h_detailed": trend_detailed,
        "h4_classification_reasons": h4_7tier["reasons"],
        "continuation_status": continuation_status, "continuation_reasons": continuation_reasons,
        "zone_retested": bool(zone_audit.get("zone_retested")),
        "candidate_zones": zone_audit.get("candidate_zones", []),
        "zone_audit_summary": zone_audit.get("summary_reason"),
        "intraday_transition": transition_eval,
        "trend_ok": trend_ok, "ema50_4h": round(e50, 2), "ema200_4h": round(e200, 2),
        "range_pos_1h_pct": round(pos, 1), "zone_ok": zone_ok, "range_high_1h": rng_h, "range_low_1h": rng_l,
        "atr_1h": atr_1h, "last_close_15m": m15["close"][-1],
        "sweep_reclaimed": sweep_ok, "sweep_reason": sweep_reason,
        "sweep_extreme": sweep_extreme, "sweep_bar_time": m15["time"][sweep_idx] if sweep_idx is not None else None,
        "mss_confirmed": mss_ok, "mss_reason": mss_reason, "mss_level": mss_level,
        "choch_confirmed": mss_ok, "choch_reason": mss_reason, "choch_level": mss_level,
        "bias_block": bias_block, "orderflow": of_info, "of_fails": of_fails, "bos_confirmed": bos_ok, "a_plus_confluences": (n_conf if tradable else 0), "bos_level": bos_level,
        "bos_desc": f"BOS Trend Continuation @ {bos_level:.2f}" if bos_ok else None,
        "rvol_15m": round(best_rv, 2) if best_rv is not None else None, "rvol_pass": rvol_pass,
        "rsi_divergence": has_rsi_div, "rsi_val": sweep_rsi, "major_liquidity": major_sweep_tag,
        "round_number": rn_info, "rn_desc": rn_info.get("rn_desc"),
        "judas_swing": judas_info, "judas_desc": judas_info.get("judas_desc"),
        "daily_bias": daily_info, "bias_desc": daily_info.get("bias_desc"),
        "fvg_found": fvg_info.get("fvg_found", False), "fvg_fresh": fvg_info.get("fvg_fresh", False),
        "fvg_top": fvg_info.get("fvg_top"),
        "fvg_bottom": fvg_info.get("fvg_bottom"), "ideal_entry": fvg_info.get("ideal_entry"),
        "equilibrium_50": fvg_info.get("equilibrium_50"),
        "ob_found": ob_info.get("ob_found", False),
        "ob_top": ob_info.get("ob_top"),
        "ob_bottom": ob_info.get("ob_bottom"),
        "ob_mt": ob_info.get("ob_mt"),
        "ob_confluence": ob_info.get("ob_confluence", False),
        "ob_desc": ob_info.get("ob_desc"),
        "ob_info": ob_info,
        "ote_info": ote_info,
        "ote_705": ote_info.get("ote_705") if ote_info else None,
        "eq_pools": eq_pools,
        "eqh": eq_pools.get("eqh"),
        "eql": eq_pools.get("eql"),
        "idm_info": idm_info,
        "idm_swept": idm_info.get("idm_swept", False),
        "idm_desc": idm_info.get("idm_desc"),
        "smt_info": smt_info,
        "smt_found": smt_info.get("smt_found", False),
        "smt_desc": smt_info.get("smt_desc"),
        "sniper_info": sniper_info,
        "sniper_found": bool(sniper_info and sniper_info.get("sniper_found")),
        "sniper_entry": sniper_info.get("sniper_entry") if sniper_info else None,
        "sniper_sl": sniper_info.get("sniper_sl") if sniper_info else None,
        "sniper_sl_dist": sniper_info.get("sniper_sl_dist") if sniper_info else None,
        "sniper_rr": sniper_info.get("sniper_rr") if sniper_info else None,
        "sniper_desc": sniper_info.get("sniper_desc") if sniper_info else None,
        "mss_idx": mss_idx,
        "sweep_idx": sweep_idx,
        "disp_atr": disp_info.get("atr_mult"),
        "disp_efficiency": disp_info.get("body_range_ratio"),
        "disp_confirmed": disp_info.get("is_displacement", False),
        "fill_delay": fill_delay_bars,
        "definition_profile": _resolve_profile(),
        "adx_1h": adx_1h_info.get("adx"),
        "plus_di_1h": adx_1h_info.get("plus_di"),
        "minus_di_1h": adx_1h_info.get("minus_di"),
        "vwap_15m": vwap_15m_val,
        "fvg_ce": fvg_info.get("fvg_ce"),
        "ifvg_list": [x for x in fvg_deep.get("ifvgs", []) if x.get("status") == "active"][-4:],
        "bpr_list": fvg_deep.get("bprs", [])[-3:],
        "ndog": gaps_info.get("ndog"),
        "nwog": gaps_info.get("nwog"),
        "dual_swings": {"trend_state": dual_swings.get("trend_state"),
                        "internal_count": len(dual_swings.get("internal", [])),
                        "external_count": len(dual_swings.get("external", []))},
        "structure_events": struct_events[-8:],
        "silver_bullet": sb_win,
        "ny_midnight_open": daily_info.get("ny_midnight_open"),
        "ny_0830_open": daily_info.get("ny_0830_open"),
    }
