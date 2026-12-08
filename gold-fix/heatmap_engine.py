"""
heatmap_engine.py - Honest Bookmap-Inspired XAU/USD Liquidity, Sweep, Volume & Absorption Engine
Uses ONLY the existing OANDA / Web / MT5 market data connection without claiming a
centralized Gold order book or fabricating executed buy/sell delta.
"""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import indicators as ind

TZ_NY = ZoneInfo("America/New_York")

_TF_MAP = {
    "1m": "M1",
    "m1": "M1",
    "5m": "M5",
    "m5": "M5",
    "15m": "M15",
    "m15": "M15",
    "30m": "M30",
    "m30": "M30",
    "1h": "H1",
    "h1": "H1",
    "4h": "H4",
    "h4": "H4",
    "d": "D1",
    "1d": "D1",
    "d1": "D1",
}

DATA_LIMITATIONS = (
    "OTC Spot XAU/USD (OANDA/Broker Feed): Centralized COMEX Level-2 resting limit orders "
    "and executed bid/ask trade classifications are unavailable. Liquidity levels are "
    "Price-Based Liquidity Zones & Historical Tick-Volume Concentration Estimates only; "
    "sweep/absorption signals are Price-Activity-Based Estimates (not genuine L2 order-flow delta)."
)


def _resample_bars(bars, target_minutes):
    if not bars or not bars.get("time"):
        return None
    sec = int(target_minutes) * 60
    keys = ("time", "open", "high", "low", "close", "vol")
    out = {k: [] for k in keys}
    cur = None
    vols = bars.get("vol") or [0.0] * len(bars["time"])
    for i, t in enumerate(bars["time"]):
        b = (int(t) // sec) * sec
        if b != cur:
            cur = b
            out["time"].append(b)
            out["open"].append(float(bars["open"][i]))
            out["high"].append(float(bars["high"][i]))
            out["low"].append(float(bars["low"][i]))
            out["close"].append(float(bars["close"][i]))
            out["vol"].append(float(vols[i] or 0.0))
        else:
            out["high"][-1] = max(out["high"][-1], float(bars["high"][i]))
            out["low"][-1] = min(out["low"][-1], float(bars["low"][i]))
            out["close"][-1] = float(bars["close"][i])
            out["vol"][-1] += float(vols[i] or 0.0)
    return out


def _ema_series(values, period):
    n = len(values)
    out = [None] * n
    if n < period or period <= 0:
        return out
    k = 2.0 / (period + 1)
    e = sum(values[:period]) / float(period)
    out[period - 1] = round(e, 2)
    for i in range(period, n):
        e = values[i] * k + e * (1.0 - k)
        out[i] = round(e, 2)
    return out


def _session_vwap_series(bars):
    """Tick-volume-weighted typical price proxy reset at daily rollover (18:00 NY)."""
    times = bars["time"]
    highs = bars["high"]
    lows = bars["low"]
    closes = bars["close"]
    vols = bars.get("vol") or [1.0] * len(times)
    out = []
    cum_pv = 0.0
    cum_v = 0.0
    prev_day = None
    for t, h, l, c, v in zip(times, highs, lows, closes, vols):
        dt_ny = datetime.fromtimestamp(int(t), tz=timezone.utc).astimezone(TZ_NY)
        day_id = int((dt_ny.toordinal() * 24 + dt_ny.hour + 6) // 24)  # 18:00 NY boundary
        if day_id != prev_day:
            cum_pv = 0.0
            cum_v = 0.0
            prev_day = day_id
        tp = (h + l + c) / 3.0
        w = max(float(v or 0.0), 1.0)
        cum_pv += tp * w
        cum_v += w
        out.append(round(cum_pv / cum_v, 2) if cum_v > 0 else round(c, 2))
    return out


def validate_market_data(source, bars, tick):
    """Verify feed health, instrument, timestamps, OHLC integrity, and spread before signals."""
    issues = []
    src_name = getattr(source, "name", "Unknown") if source else "Disconnected"
    symbol = str(getattr(source, "symbol", "") or "") if source else ""
    is_sim = bool(getattr(source, "is_demo", False) or getattr(source, "is_replay", False)) if source else False

    if source is None:
        return {
            "valid": False,
            "issues": ["Market data source disconnected"],
            "data_source": src_name,
            "instrument": "XAUUSD",
            "is_stale": True,
            "spread": None,
        }

    sym_u = symbol.upper()
    if sym_u and ("XAU" not in sym_u and "GOLD" not in sym_u and "GC" not in sym_u):
        issues.append(f"Instrument mismatch: expected XAU/USD, got {symbol}")

    if not bars or len(bars.get("close") or []) < 30:
        issues.append("Insufficient historical candles (< 30 bars)")
    else:
        times = bars["time"]
        opens, highs, lows, closes = bars["open"], bars["high"], bars["low"], bars["close"]
        for i in range(len(closes)):
            if lows[i] > min(opens[i], closes[i]) + 1e-6 or max(opens[i], closes[i]) > highs[i] + 1e-6:
                issues.append(f"Invalid OHLC geometry at bar index {i}")
                break
            if i > 0 and times[i] <= times[i - 1]:
                issues.append(f"Non-monotonic bar timestamp at index {i}")
                break

    spread = None
    is_stale = False
    if not tick or tick.get("bid") is None or tick.get("ask") is None:
        issues.append("Missing live Bid/Ask tick")
        is_stale = True
    else:
        spread = round(float(tick["ask"]) - float(tick["bid"]), 3)
        age = float(tick.get("age_sec") or 0.0)
        if spread < 0 or spread > 3.50:
            issues.append(f"Abnormal XAU/USD spread (${spread:.2f})")
        if not is_sim and age > 120.0:
            issues.append(f"Stale live tick ({int(age)}s old)")
            is_stale = True

    return {
        "valid": len(issues) == 0,
        "issues": issues,
        "data_source": src_name,
        "instrument": symbol or "XAU/USD",
        "is_stale": is_stale,
        "spread": spread,
    }


def _inspect_volume_series(bars):
    """
    Never substitute missing/zero market volume with artificial volume silently.
    Returns (vols_for_calc, volume_estimated, volume_missing_pct, volume_source).
    """
    closes = bars.get("close") or []
    n = len(closes)
    raw_vols = bars.get("vol")
    if not raw_vols or len(raw_vols) != n or n == 0:
        return [1.0] * n, True, 100.0, "ESTIMATED_UNIT_FALLBACK (Missing Broker Tick Volume)"

    missing_cnt = sum(1 for v in raw_vols if v is None or float(v) <= 0.0)
    missing_pct = round(100.0 * missing_cnt / float(n), 1)
    is_estimated = (missing_cnt / float(n)) >= 0.20
    clean = [float(v) if (v is not None and float(v) > 0.0) else 1.0 for v in raw_vols]
    src_label = (
        f"ESTIMATED_UNIT_FALLBACK ({missing_pct:.0f}% Missing/Zero Volume)"
        if is_estimated
        else "Broker Tick-Volume (OTC Proxy)"
    )
    return clean, is_estimated, missing_pct, src_label


def _build_profile_buckets(bars, n_buckets=48):
    """Build strictly honest Historical Tick-Volume Concentration buckets (no fabricated buy/sell split)."""
    lows = bars["low"]
    highs = bars["high"]
    closes = bars["close"]
    vols, _v_est, _v_mpct, _v_src = _inspect_volume_series(bars)

    lo_px = min(lows)
    hi_px = max(highs)
    span = max(hi_px - lo_px, 1.0)
    step = span / float(n_buckets)
    buckets = [
        {
            "idx": b,
            "low": round(lo_px + b * step, 2),
            "high": round(lo_px + (b + 1) * step, 2),
            "mid": round(lo_px + (b + 0.5) * step, 2),
            "total_tick_vol": 0.0,
            "touches": 0,
            "intensity": 0.0,
        }
        for b in range(n_buckets)
    ]

    for h, l, v in zip(highs, lows, vols):
        vol = max(float(v or 0.0), 1.0)
        b0 = max(0, min(n_buckets - 1, int((l - lo_px) / step)))
        b1 = max(0, min(n_buckets - 1, int((h - lo_px) / step)))
        cnt = max(1, b1 - b0 + 1)
        per_v = vol / float(cnt)
        for bi in range(b0, b1 + 1):
            buckets[bi]["total_tick_vol"] += per_v
            buckets[bi]["touches"] += 1

    max_v = max((b["total_tick_vol"] for b in buckets), default=1.0) or 1.0
    total_all = sum(b["total_tick_vol"] for b in buckets) or 1.0
    poc_idx = max(range(n_buckets), key=lambda k: buckets[k]["total_tick_vol"])
    poc = buckets[poc_idx]["mid"]

    va_vol = buckets[poc_idx]["total_tick_vol"]
    target_va = 0.70 * total_all
    li = ri = poc_idx
    while va_vol < target_va and (li > 0 or ri < n_buckets - 1):
        lv = buckets[li - 1]["total_tick_vol"] if li > 0 else -1.0
        rv = buckets[ri + 1]["total_tick_vol"] if ri < n_buckets - 1 else -1.0
        if rv >= lv and ri < n_buckets - 1:
            ri += 1
            va_vol += rv
        elif li > 0:
            li -= 1
            va_vol += lv
        else:
            break

    vah = buckets[ri]["high"]
    val = buckets[li]["low"]
    for b in buckets:
        b["total_tick_vol"] = round(b["total_tick_vol"], 1)
        b["intensity"] = round(b["total_tick_vol"] / max_v, 3)

    return buckets, round(poc, 2), round(vah, 2), round(val, 2), round(lo_px, 2), round(hi_px, 2)


def analyze_sessions(bars):
    """DST-aware (America/New_York) session highs, lows, ranges, and relative tick-volume activity."""
    times = bars["time"]
    highs = bars["high"]
    lows = bars["low"]
    vols = [max(float(v or 0.0), 1.0) for v in (bars.get("vol") or [1.0] * len(times))]
    avg_vol_all = sum(vols) / float(len(vols)) if vols else 1.0

    # Group bars from the most recent NY trading day & active session
    sessions_data = {
        "ASIAN": {"hi": None, "lo": None, "vols": [], "bars": 0},
        "LONDON": {"hi": None, "lo": None, "vols": [], "bars": 0},
        "NEW_YORK": {"hi": None, "lo": None, "vols": [], "bars": 0},
        "LONDON_NY_OVERLAP": {"hi": None, "lo": None, "vols": [], "bars": 0},
    }

    last_dt_ny = datetime.fromtimestamp(int(times[-1]), tz=timezone.utc).astimezone(TZ_NY)
    last_t = int(times[-1])

    def _classify_ny(dt):
        m = dt.hour * 60 + dt.minute
        names = []
        if m >= 18 * 60 or m < 2 * 60:
            names.append("ASIAN")
        if 2 * 60 <= m < 8 * 60:
            names.append("LONDON")
        if 8 * 60 <= m < 12 * 60:
            names.append("LONDON_NY_OVERLAP")
            names.append("NEW_YORK")
        elif 12 * 60 <= m < 17 * 60:
            names.append("NEW_YORK")
        return names

    for t, h, l, v in zip(times, highs, lows, vols):
        if last_t - int(t) > 30 * 3600:
            continue
        dt_ny = datetime.fromtimestamp(int(t), tz=timezone.utc).astimezone(TZ_NY)
        for sname in _classify_ny(dt_ny):
            s = sessions_data[sname]
            s["hi"] = h if s["hi"] is None else max(s["hi"], h)
            s["lo"] = l if s["lo"] is None else min(s["lo"], l)
            s["vols"].append(v)
            s["bars"] += 1

    active_names = _classify_ny(last_dt_ny)
    current_session = " & ".join(active_names) if active_names else "ROLLOVER / OFF-SESSION"

    summary = {}
    for k, s in sessions_data.items():
        if s["hi"] is not None and s["lo"] is not None:
            sv = sum(s["vols"]) / float(len(s["vols"])) if s["vols"] else avg_vol_all
            summary[k] = {
                "high": round(s["hi"], 2),
                "low": round(s["lo"], 2),
                "range": round(s["hi"] - s["lo"], 2),
                "rel_tick_vol": round(sv / avg_vol_all, 2) if avg_vol_all > 0 else 1.0,
                "bars": s["bars"],
            }
        else:
            summary[k] = {"high": None, "low": None, "range": None, "rel_tick_vol": None, "bars": 0}

    return {
        "current_session": current_session,
        "ny_time": last_dt_ny.strftime("%Y-%m-%d %H:%M NY"),
        "sessions": summary,
    }


def _extract_liquidity_walls(source, bars, sess_info, lo_px, hi_px):
    walls = []
    highs = bars["high"]
    lows = bars["low"]
    closes = bars["close"]
    atr_s = ind.atr_series(highs, lows, closes, 14)
    atr_val = float(atr_s[-1] or 10.0) if atr_s else 10.0

    # Session Highs & Lows
    for sname in ("ASIAN", "LONDON", "NEW_YORK"):
        sd = (sess_info.get("sessions") or {}).get(sname) or {}
        if sd.get("high") is not None:
            walls.append({"label": f"{sname.title()} High", "price": sd["high"], "kind": "BUY_SIDE", "strength": "MEDIUM", "liquidity_type": "Session Liquidity"})
        if sd.get("low") is not None:
            walls.append({"label": f"{sname.title()} Low", "price": sd["low"], "kind": "SELL_SIDE", "strength": "MEDIUM", "liquidity_type": "Session Liquidity"})

    # PDH / PDL & PWH / PWL from D1/W1 rates if available
    try:
        d1 = source.get_rates("D1", 10) if source else None
        if d1 and len(d1.get("high") or []) >= 2:
            pdh = round(float(d1["high"][-2]), 2)
            pdl = round(float(d1["low"][-2]), 2)
            walls.append({"label": "PDH", "price": pdh, "kind": "BUY_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
            walls.append({"label": "PDL", "price": pdl, "kind": "SELL_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
            if len(d1["high"]) >= 7:
                pwh = round(max(float(x) for x in d1["high"][-7:-2]), 2)
                pwl = round(min(float(x) for x in d1["low"][-7:-2]), 2)
                walls.append({"label": "PWH", "price": pwh, "kind": "BUY_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
                walls.append({"label": "PWL", "price": pwl, "kind": "SELL_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
    except Exception:
        pass

    # Swing Highs / Lows & Equal Highs / Equal Lows
    tol = 0.15 * atr_val
    sw_h, sw_l = [], []
    for i in range(2, len(highs) - 2):
        if highs[i] >= highs[i - 1] and highs[i] >= highs[i - 2] and highs[i] >= highs[i + 1] and highs[i] >= highs[i + 2]:
            sw_h.append(highs[i])
        if lows[i] <= lows[i - 1] and lows[i] <= lows[i - 2] and lows[i] <= lows[i + 1] and lows[i] <= lows[i + 2]:
            sw_l.append(lows[i])

    if sw_h:
        walls.append({"label": "Recent Swing High", "price": round(sw_h[-1], 2), "kind": "BUY_SIDE", "strength": "MEDIUM", "liquidity_type": "Swing Liquidity"})
    if sw_l:
        walls.append({"label": "Recent Swing Low", "price": round(sw_l[-1], 2), "kind": "SELL_SIDE", "strength": "MEDIUM", "liquidity_type": "Swing Liquidity"})

    for i in range(len(sw_h)):
        for j in range(i + 1, len(sw_h)):
            if abs(sw_h[i] - sw_h[j]) <= tol:
                px = round((sw_h[i] + sw_h[j]) / 2.0, 2)
                walls.append({"label": "EQH Pool", "price": px, "kind": "BUY_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
                break
        if sum(1 for w in walls if w["label"] == "EQH Pool") >= 2:
            break

    for i in range(len(sw_l)):
        for j in range(i + 1, len(sw_l)):
            if abs(sw_l[i] - sw_l[j]) <= tol:
                px = round((sw_l[i] + sw_l[j]) / 2.0, 2)
                walls.append({"label": "EQL Pool", "price": px, "kind": "SELL_SIDE", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
                break
        if sum(1 for w in walls if w["label"] == "EQL Pool") >= 2:
            break

    # $50 Century psychological levels inside visible window
    c_start = math.ceil(lo_px / 50.0) * 50.0
    px_c = c_start
    while px_c <= hi_px:
        walls.append({"label": f"${int(px_c)} Century", "price": round(px_c, 2), "kind": "CENTURY", "strength": "HIGH", "liquidity_type": "Price-Based Liquidity Zone"})
        px_c += 50.0

    seen = set()
    unique_walls = []
    for w in walls:
        key = (w["label"], round(w["price"], 1))
        if key not in seen:
            seen.add(key)
            unique_walls.append(w)
    return unique_walls, atr_val


def detect_contextual_sweeps(bars, walls):
    """
    Detect contextual Liquidity Sweeps against identified liquidity_walls (not arbitrary wicks).
    Classifies: Rejection After Sweep, Breakout Acceptance, Unconfirmed Sweep, Potential Stop-Run Behavior.
    """
    n = len(bars["close"])
    vols = [max(float(v or 0.0), 1.0) for v in (bars.get("vol") or [1.0] * n)]
    sweeps = []
    start_i = max(20, n - 24)
    seen_levels = set()

    for i in range(start_i, n):
        o, h, l, c = bars["open"][i], bars["high"][i], bars["low"][i], bars["close"][i]
        rng = max(h - l, 1e-6)
        win = vols[max(0, i - 20) : i]
        avg20 = sum(win) / float(len(win)) if win else vols[i]
        rvol = vols[i] / avg20 if avg20 > 0 else 1.0

        up_wick = (h - max(o, c)) / rng
        dn_wick = (min(o, c) - l) / rng

        for w in walls:
            lvl = w["price"]
            kind = w["kind"]
            if (i, w["label"]) in seen_levels:
                continue

            if kind in ("BUY_SIDE", "CENTURY") and h > lvl and o < lvl:
                if c < lvl and (up_wick >= 0.35 or (i + 1 < n and bars["close"][i + 1] < lvl)) and rvol >= 1.05:
                    cls = "Potential Stop-Run Behavior" if rvol >= 1.60 else "Rejection After Sweep"
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(h, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Buy-Side Liquidity Sweep",
                        "outcome": cls,
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break
                elif c > lvl and i + 1 < n and bars["close"][i + 1] > lvl and rvol >= 1.15:
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(c, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Buy-Side Liquidity Sweep",
                        "outcome": "Breakout Acceptance",
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break
                elif i == n - 1 and c > lvl:
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(h, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Buy-Side Liquidity Sweep",
                        "outcome": "Unconfirmed Sweep",
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break

            elif kind in ("SELL_SIDE", "CENTURY") and l < lvl and o > lvl:
                if c > lvl and (dn_wick >= 0.35 or (i + 1 < n and bars["close"][i + 1] > lvl)) and rvol >= 1.05:
                    cls = "Potential Stop-Run Behavior" if rvol >= 1.60 else "Rejection After Sweep"
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(l, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Sell-Side Liquidity Sweep",
                        "outcome": cls,
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break
                elif c < lvl and i + 1 < n and bars["close"][i + 1] < lvl and rvol >= 1.15:
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(c, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Sell-Side Liquidity Sweep",
                        "outcome": "Breakout Acceptance",
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break
                elif i == n - 1 and c < lvl:
                    sweeps.append({
                        "idx": i,
                        "time": int(bars["time"][i]),
                        "price": round(l, 2),
                        "zone": w["label"],
                        "zone_price": lvl,
                        "sweep_type": "Potential Sell-Side Liquidity Sweep",
                        "outcome": "Unconfirmed Sweep",
                        "rvol": round(rvol, 2),
                    })
                    seen_levels.add((i, w["label"]))
                    break
    return sweeps


def detect_absorption_and_volume(bars, walls, atr_val):
    """
    Honest Broker Tick-Volume Analysis & Price-Activity-Based Absorption Estimate.
    Zero fabricated bid/ask delta or CVD! Explicitly flags missing/estimated volume.
    """
    n = len(bars["close"])
    vols, vol_estimated, vol_missing_pct, vol_source = _inspect_volume_series(bars)
    anomalies = []
    absorptions = []

    for i in range(n):
        o, h, l, c = bars["open"][i], bars["high"][i], bars["low"][i], bars["close"][i]
        v = vols[i]
        win = vols[max(0, i - 20) : i]
        avg20 = sum(win) / float(len(win)) if win else v
        rvol = v / avg20 if avg20 > 0 else 1.0
        rng = max(h - l, 1e-6)
        body_ratio = abs(c - o) / rng
        near_wall = next((w for w in walls if abs(h - w["price"]) <= 0.30 * atr_val or abs(l - w["price"]) <= 0.30 * atr_val), None)

        if not vol_estimated and rvol >= 1.35:
            anomalies.append({
                "idx": i,
                "time": int(bars["time"][i]),
                "price": round(c, 2),
                "tick_vol": round(v, 1),
                "rvol": round(rvol, 2),
                "near_zone": near_wall["label"] if near_wall else None,
            })

        if not vol_estimated and i >= max(0, n - 24) and rvol >= 1.40 and body_ratio <= 0.35:
            # High tick activity with compressed body progress -> price-activity absorption estimate
            close_pos = (c - l) / rng
            if close_pos >= 0.55:
                lbl = "Potential Buyer Absorption" if near_wall else "Possible Selling Exhaustion"
            elif close_pos <= 0.45:
                lbl = "Potential Seller Absorption" if near_wall else "Possible Buying Exhaustion"
            else:
                lbl = "Unconfirmed Absorption"
            absorptions.append({
                "idx": i,
                "time": int(bars["time"][i]),
                "price": round(c, 2),
                "label": lbl,
                "method": "Price-Activity-Based Absorption Estimate",
                "rvol": round(rvol, 2),
                "body_ratio": round(body_ratio, 2),
                "zone": near_wall["label"] if near_wall else "Mid-Range",
            })

    cur_v = vols[-1] if vols else 0.0
    avg20_now = sum(vols[-21:-1]) / 20.0 if len(vols) >= 21 else (sum(vols) / max(len(vols), 1))
    rvol_now = round(cur_v / avg20_now, 2) if avg20_now > 0 else 1.0

    vol_analysis = {
        "label": "ESTIMATED Tick-Volume Fallback (Missing Broker Volume)" if vol_estimated else "Broker Tick-Volume Data (Not Centralized Exchange Volume)",
        "volume_estimated": vol_estimated,
        "volume_missing_pct": vol_missing_pct,
        "volume_source": vol_source,
        "current_tick_vol": round(cur_v, 1),
        "avg20_tick_vol": round(avg20_now, 1),
        "rvol": rvol_now,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[-20:],
        "volume_near_zone": any(a["near_zone"] is not None for a in anomalies[-5:]),
        "volume_during_sweep": any(ab["zone"] != "Mid-Range" for ab in absorptions[-5:]),
    }
    return vol_analysis, absorptions


def compute_mtf_matrix(source):
    """
    Analyze 7 Gold timeframes (1m, 5m, 15m, 30m, 1h, 4h, D) without forcing missing feeds.
    Uses higher timeframes (D, 4H, 1H) for bias and lower timeframes for alignment.
    """
    tf_list = [("1m", "M1"), ("5m", "M5"), ("15m", "M15"), ("30m", "M30"), ("1h", "H1"), ("4h", "H4"), ("d", "D1")]
    rows = []
    if not source:
        return {"timeframes": [], "htf_bias": "NEUTRAL", "alignment_pct": 0, "summary": "Source disconnected"}

    weights = {"d": 3, "4h": 3, "1h": 2, "30m": 1, "15m": 1, "5m": 1, "1m": 1}
    bull_w = bear_w = avail_w = 0
    htf_bull = htf_bear = 0

    for label, api_tf in tf_list:
        raw = source.get_rates(api_tf, 80)
        if (not raw or len(raw.get("close") or []) < 25) and api_tf == "M30":
            raw = _resample_bars(source.get_rates("M15", 160), 30)
        if not raw or len(raw.get("close") or []) < 22:
            rows.append({"tf": label, "api_tf": api_tf, "available": False, "bias": "UNAVAILABLE", "structure": "UNAVAILABLE"})
            continue

        c = raw["close"]
        h = raw["high"]
        l = raw["low"]
        e20 = _ema_series(c, 20)[-1]
        e50_list = _ema_series(c, 50)
        e50 = e50_list[-1] if len(c) >= 50 else None
        hi_rec, hi_prev = max(h[-10:]), max(h[-22:-10])
        lo_rec, lo_prev = min(l[-10:]), min(l[-22:-10])

        if hi_rec > hi_prev and lo_rec > lo_prev:
            struct = "BULLISH (HH/HL)"
        elif hi_rec < hi_prev and lo_rec < lo_prev:
            struct = "BEARISH (LH/LL)"
        else:
            struct = "RANGING"

        if e20 is not None and e50 is not None:
            bias = "BULLISH" if (c[-1] > e20 and e20 >= e50) else ("BEARISH" if (c[-1] < e20 and e20 <= e50) else "NEUTRAL")
        elif e20 is not None:
            bias = "BULLISH" if c[-1] > e20 else ("BEARISH" if c[-1] < e20 else "NEUTRAL")
        else:
            bias = "NEUTRAL"

        w = weights.get(label, 1)
        avail_w += w
        if bias == "BULLISH":
            bull_w += w
            if label in ("d", "4h", "1h"):
                htf_bull += w
        elif bias == "BEARISH":
            bear_w += w
            if label in ("d", "4h", "1h"):
                htf_bear += w

        rows.append({
            "tf": label,
            "api_tf": api_tf,
            "available": True,
            "close": round(float(c[-1]), 2),
            "ema20": e20,
            "ema50": e50,
            "bias": bias,
            "structure": struct,
            "sr_high": round(float(hi_rec), 2),
            "sr_low": round(float(lo_rec), 2),
        })

    htf_bias = "BULLISH" if htf_bull > htf_bear else ("BEARISH" if htf_bear > htf_bull else "NEUTRAL")
    dom_w = bull_w if htf_bias == "BULLISH" else (bear_w if htf_bias == "BEARISH" else max(bull_w, bear_w))
    align_pct = int(round(100.0 * dom_w / avail_w)) if avail_w > 0 else 0
    return {
        "timeframes": rows,
        "htf_bias": htf_bias,
        "alignment_pct": align_pct,
        "summary": f"HTF {htf_bias} ({align_pct}% MTF alignment across {sum(1 for r in rows if r['available'])}/7 TFs)",
    }


def evaluate_entry_state_machine(mtf_matrix, walls, sweeps, absorptions, audits, validation, tick=None, bars=None):
    """
    Phase 3 Entry Confirmation State Machine:
      IDLE -> BIAS_ALIGNED -> ZONE_REACHED -> SWEEP_DETECTED -> STRUCTURE_CONFIRMED -> ENTRY_READY
      Terminal states: EXPIRED | INVALIDATED
    """
    audits = audits or {}
    mtf_matrix = mtf_matrix or {}
    buy_aud = audits.get("buy") or {}
    sell_aud = audits.get("sell") or {}
    v3_sig = audits.get("v3")
    sc_sig = audits.get("scalper")
    cur_px = round(float(tick["bid"]), 2) if tick and tick.get("bid") is not None else None

    if not validation.get("valid", False):
        return {
            "state": "INVALIDATED",
            "direction": "NEUTRAL",
            "transitions_met": [],
            "next_required": "Restore valid market feed & fresh ticks",
            "invalidation_level": None,
            "expiry_bars": 6,
            "dynamic_sr_zones": [],
        }

    htf_bias = mtf_matrix.get("htf_bias", "NEUTRAL")
    a3_buy = buy_aud.get("agent_3") or {}
    a3_sell = sell_aud.get("agent_3") or {}
    direction = "BUY" if htf_bias == "BULLISH" else ("SELL" if htf_bias == "BEARISH" else "NEUTRAL")
    primary = None
    for cand in (v3_sig, sc_sig, sell_aud, buy_aud):
        if isinstance(cand, dict) and cand.get("approved"):
            primary = cand
            direction = cand.get("side") or direction
            break

    pref_aud = buy_aud if direction == "BUY" else sell_aud
    pref_a3 = pref_aud.get("agent_3") or {}
    pref_a4 = pref_aud.get("agent_4") or {}
    ict_st = pref_aud.get("ict_strategy") or {}

    dyn_sr = sorted(walls or [], key=lambda w: abs((cur_px or w["price"]) - w["price"]))[:4]
    atr_est = float(pref_a3.get("atr_1h") or 15.0)
    near_zone = any(cur_px is not None and abs(cur_px - w["price"]) <= max(6.0, 0.50 * atr_est) for w in dyn_sr)
    has_sweep = bool(sweeps) or bool(pref_a3.get("sweep_reclaimed"))
    has_struct = bool(pref_a3.get("mss_confirmed") or pref_a3.get("disp_confirmed"))
    exp_warn = ict_st.get("expiry_warning")

    transitions = []
    if direction in ("BUY", "SELL"):
        transitions.append("BIAS_ALIGNED")
    if near_zone:
        transitions.append("ZONE_REACHED")
    if has_sweep:
        transitions.append("SWEEP_DETECTED")
    if has_struct:
        transitions.append("STRUCTURE_CONFIRMED")

    inv_lvl = (primary.get("agent_4") or {}).get("sl") if primary else pref_a4.get("sl")
    if inv_lvl is not None and cur_px is not None:
        if (direction == "BUY" and cur_px <= float(inv_lvl)) or (direction == "SELL" and cur_px >= float(inv_lvl)):
            return {
                "state": "INVALIDATED",
                "direction": direction,
                "transitions_met": transitions,
                "next_required": f"Wait for fresh structure reset (invalidated past ${inv_lvl})",
                "invalidation_level": inv_lvl,
                "expiry_bars": 6,
                "dynamic_sr_zones": [{"label": w["label"], "price": w["price"], "kind": w["kind"]} for w in dyn_sr],
            }

    if exp_warn and not primary:
        state = "EXPIRED"
        next_req = exp_warn
    elif primary is not None:
        transitions = ["BIAS_ALIGNED", "ZONE_REACHED", "SWEEP_DETECTED", "STRUCTURE_CONFIRMED", "ENTRY_READY"]
        state = "ENTRY_READY"
        next_req = "All confirmations aligned — manual/paper review ready"
    elif has_struct and direction in ("BUY", "SELL"):
        state = "STRUCTURE_CONFIRMED"
        next_req = "Await risk/news/R:R approval & pullback entry trigger"
    elif has_sweep and direction in ("BUY", "SELL"):
        state = "SWEEP_DETECTED"
        next_req = "Await M5/M15 MSS or displacement confirmation"
    elif near_zone and direction in ("BUY", "SELL"):
        state = "ZONE_REACHED"
        next_req = "Await liquidity sweep + rejection candle at S/R wall"
    elif direction in ("BUY", "SELL"):
        state = "BIAS_ALIGNED"
        next_req = "Await price arrival at key liquidity / dynamic S/R zone"
    else:
        state = "IDLE"
        next_req = "Await clear D1/4H/1H directional bias"

    return {
        "state": state,
        "direction": direction,
        "transitions_met": transitions,
        "next_required": next_req,
        "invalidation_level": inv_lvl,
        "expiry_bars": int(getattr(cfg, "SIGNAL_EXPIRY_BARS", 6)) if "cfg" in globals() else 6,
        "dynamic_sr_zones": [{"label": w["label"], "price": w["price"], "kind": w["kind"]} for w in dyn_sr],
    }


def build_trade_setup(validation, tick, walls, sweeps, absorptions, vol_analysis, sess_info, audits=None, mtf_matrix=None, has_tape=False):
    """Assemble strict evidence-based setup output with 5-tier AI decision (STRONG BUY/BUY/WAIT/SELL/STRONG SELL)."""
    audits = audits or {}
    mtf_matrix = mtf_matrix or {"htf_bias": "NEUTRAL", "alignment_pct": 0, "summary": "MTF pending"}
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cur_px = round(float(tick["bid"]), 2) if tick and tick.get("bid") is not None else None

    buy_aud = audits.get("buy") or {}
    sell_aud = audits.get("sell") or {}
    v3_sig = audits.get("v3")
    sc_sig = audits.get("scalper")
    delta_cvd_status = "ACTIVE" if has_tape else "UNAVAILABLE (OTC Spot — No Aggressor Tape)"

    if not validation["valid"]:
        return {
            "instrument": validation["instrument"],
            "data_source": validation["data_source"],
            "timestamp": now_iso,
            "current_price": cur_px,
            "market_bias": "UNKNOWN",
            "market_structure": "Data invalid/stale",
            "liquidity_zone": None,
            "liquidity_type": "Price-Based Liquidity Zone",
            "sweep_status": "Unavailable",
            "absorption_status": "Unavailable",
            "volume_behavior": "Unavailable",
            "delta_cvd_status": delta_cvd_status,
            "mtf_confirmation": mtf_matrix.get("summary"),
            "session_context": sess_info["current_session"],
            "entry_trigger": "None",
            "potential_entry_zone": None,
            "stop_loss": None,
            "invalidation_level": None,
            "take_profit_1": None,
            "take_profit_2": None,
            "take_profit_3": None,
            "risk_to_reward": None,
            "setup_confidence": 0,
            "supporting_evidence": [],
            "conflicting_evidence": validation["issues"],
            "missing_confirmations": validation["issues"],
            "ai_explanation": {
                "market_bias": "UNKNOWN",
                "decision": "WAIT FOR DATA",
                "confirmed": [],
                "not_confirmed": validation["issues"],
                "invalidation": "Restore live XAU/USD tick & valid candle history.",
                "next_action": "Wait for valid market feed before taking any decision.",
            },
            "data_limitations": DATA_LIMITATIONS,
            "final_decision": "WAIT FOR DATA",
        }

    primary = None
    if isinstance(v3_sig, dict) and v3_sig.get("approved"):
        primary = v3_sig
    elif isinstance(sc_sig, dict) and sc_sig.get("approved"):
        primary = sc_sig
    elif sell_aud.get("approved"):
        primary = sell_aud
    elif buy_aud.get("approved"):
        primary = buy_aud

    a3_sell = sell_aud.get("agent_3") or {}
    a3_buy = buy_aud.get("agent_3") or {}
    trend_4h = a3_sell.get("trend_4h") or a3_buy.get("trend_4h") or mtf_matrix.get("htf_bias", "NEUTRAL")

    nearest_wall = min(walls, key=lambda w: abs(w["price"] - (cur_px or w["price"]))) if walls else None
    latest_sweep = sweeps[-1] if sweeps else None
    latest_abs = absorptions[-1] if absorptions else None

    if primary:
        a4 = primary.get("agent_4") or {}
        raw_side = primary.get("side")  # BUY or SELL
        conf = int(primary.get("confluence_score") or 80)
        htf_b = mtf_matrix.get("htf_bias", "NEUTRAL")
        strong_ok = (conf >= 85) or (
            conf >= 80 and ((raw_side == "BUY" and htf_b == "BULLISH") or (raw_side == "SELL" and htf_b == "BEARISH"))
        )
        decision = f"STRONG {raw_side}" if strong_ok else raw_side
        entry = a4.get("entry")
        sl = a4.get("sl")
        tp1 = a4.get("tp1")
        tp2 = a4.get("tp2")
        tp3 = a4.get("tp3")
        rr = a4.get("net_rr_tp1")
        trig = primary.get("trigger_type") or (primary.get("ict_strategy") or {}).get("primary_strategy") or "CONFLUENCE"
        sup = [primary.get("decision") or f"{decision} approved by desk rules"]
        conflicting = []
        missing = []
    else:
        s_score = int((sell_aud.get("ict_strategy") or {}).get("score") or 0)
        b_score = int((buy_aud.get("ict_strategy") or {}).get("score") or 0)
        pref = sell_aud if (trend_4h in ("BEAR", "BEARISH") or s_score >= b_score) else buy_aud
        entry = None
        sl = None
        tp1 = tp2 = tp3 = rr = None
        conf = max(s_score, b_score)
        trig = "Awaiting confirmed sweep rejection + MSS/displacement"
        hard_f = list(pref.get("hard_failures") or [])
        conf_f = list(pref.get("confirm_failures") or [])
        conflicting = hard_f + conf_f
        missing = conflicting[:4] if conflicting else ["Confirmed MSS / M5 displacement trigger pending"]
        if hard_f and any("Rollover" in x or "Weekend" in x or "NEWS" in x.upper() or "Loss" in x for x in hard_f):
            decision = "NO TRADE"
        else:
            decision = "WAIT"
        sup = []
        if trend_4h not in ("NEUTRAL", "UNKNOWN"):
            sup.append(f"HTF Bias: {trend_4h}")
        if latest_sweep:
            sup.append(f"{latest_sweep['sweep_type']} ({latest_sweep['outcome']}) @ ${latest_sweep['zone_price']}")
        if latest_abs:
            sup.append(f"{latest_abs['label']} (RVOL {latest_abs['rvol']}x)")

    ai_explanation = {
        "market_bias": trend_4h,
        "decision": decision,
        "confirmed": sup if sup else [f"HTF Matrix: {mtf_matrix.get('summary')}"],
        "not_confirmed": missing,
        "invalidation": f"Price closes beyond ${sl}" if sl else f"Invalidate if structure breaks opposite {trend_4h} bias",
        "next_action": (
            f"Execute {decision} plan near ${entry} with strict SL ${sl} (0.01 lot)."
            if primary and entry and sl
            else f"Wait for confirmed MSS/displacement in {trend_4h} direction near {nearest_wall['label'] if nearest_wall else 'key zone'}."
        ),
    }

    state_machine = evaluate_entry_state_machine(mtf_matrix, walls, sweeps, absorptions, audits, validation, tick=tick)
    return {
        "instrument": validation["instrument"],
        "data_source": validation["data_source"],
        "timestamp": now_iso,
        "current_price": cur_px,
        "market_bias": trend_4h,
        "market_structure": (a3_sell.get("mss_reason") or a3_buy.get("mss_reason") or mtf_matrix.get("summary")),
        "liquidity_zone": f"{nearest_wall['label']} @ ${nearest_wall['price']}" if nearest_wall else None,
        "liquidity_type": nearest_wall["liquidity_type"] if nearest_wall else "Price-Based Liquidity Zone",
        "sweep_status": f"{latest_sweep['sweep_type']} - {latest_sweep['outcome']} ({latest_sweep['zone']})" if latest_sweep else "No recent contextual sweep",
        "absorption_status": f"{latest_abs['label']} @ ${latest_abs['price']} ({latest_abs['method']})" if latest_abs else "No current absorption spike",
        "volume_behavior": f"RVOL {vol_analysis['rvol']}x | Current Tick Vol {vol_analysis['current_tick_vol']} (Avg20 {vol_analysis['avg20_tick_vol']})",
        "volume_estimated": bool(vol_analysis.get("volume_estimated", False)),
        "delta_cvd_status": delta_cvd_status,
        "mtf_confirmation": mtf_matrix.get("summary"),
        "session_context": f"{sess_info['current_session']} ({sess_info['ny_time']})",
        "entry_trigger": trig,
        "potential_entry_zone": entry,
        "stop_loss": sl,
        "invalidation_level": sl,
        "take_profit_1": tp1,
        "take_profit_2": tp2,
        "take_profit_3": tp3,
        "risk_to_reward": rr,
        "setup_confidence": conf,
        "score_is_calibrated_probability": False,
        "score_disclaimer": "Heuristic confluence score (0-100) — NOT a calibrated win probability.",
        "entry_state_machine": state_machine,
        "supporting_evidence": sup,
        "conflicting_evidence": conflicting[:5],
        "missing_confirmations": missing,
        "ai_explanation": ai_explanation,
        "data_limitations": DATA_LIMITATIONS,
        "final_decision": decision,
    }


def build_heatmap(source, tf="15m", audits=None):
    api_tf = _TF_MAP.get(str(tf).lower(), "M15")
    tick = None
    if source:
        try:
            tick = source.get_tick()
        except Exception:
            tick = None

    raw = None
    if source:
        raw = source.get_rates(api_tf, 180)
        if (not raw or len(raw.get("close") or []) < 30) and api_tf == "M30":
            base15 = source.get_rates("M15", 360)
            raw = _resample_bars(base15, 30)

    has_tape = bool(getattr(source, "has_aggressor_tape", False)) if source else False
    mtf_matrix = compute_mtf_matrix(source)
    validation = validate_market_data(source, raw, tick)
    if not raw or len(raw.get("close") or []) < 30:
        sess_empty = {"current_session": "UNKNOWN", "ny_time": "--", "sessions": {}}
        setup = build_trade_setup(validation, tick, [], [], [], {"rvol": 0, "current_tick_vol": 0, "avg20_tick_vol": 0}, sess_empty, audits=audits, mtf_matrix=mtf_matrix, has_tape=has_tape)
        return {
            "ok": False,
            "error": "; ".join(validation["issues"]) or f"Insufficient {api_tf} candles",
            "validation": validation,
            "mtf_matrix": mtf_matrix,
            "trade_setup": setup,
            "data_limitations": DATA_LIMITATIONS,
        }

    n_all = len(raw["close"])
    ema20_all = _ema_series(raw["close"], 20)
    ema50_all = _ema_series(raw["close"], 50)
    vwap_all = _session_vwap_series(raw)

    sl_start = max(0, n_all - 120)
    bars = {k: v[sl_start:] for k, v in raw.items() if isinstance(v, list) and len(v) == n_all}
    ema20 = ema20_all[sl_start:]
    ema50 = ema50_all[sl_start:]
    vwap = vwap_all[sl_start:]

    buckets, poc, vah, val, lo_px, hi_px = _build_profile_buckets(bars, n_buckets=48)
    sess_info = analyze_sessions(raw)
    walls, atr_val = _extract_liquidity_walls(source, bars, sess_info, lo_px, hi_px)
    sweeps = detect_contextual_sweeps(bars, walls)
    vol_analysis, absorptions = detect_absorption_and_volume(bars, walls, atr_val)
    setup = build_trade_setup(validation, tick, walls, sweeps, absorptions, vol_analysis, sess_info, audits=audits, mtf_matrix=mtf_matrix, has_tape=has_tape)

    hvn_cnt = sum(1 for b in buckets if b["intensity"] >= 0.70)
    lvn_cnt = sum(1 for b in (buckets[2:-2] if len(buckets) > 6 else buckets) if b["intensity"] <= 0.25)

    candles = [
        {
            "time": int(bars["time"][i]),
            "open": round(float(bars["open"][i]), 2),
            "high": round(float(bars["high"][i]), 2),
            "low": round(float(bars["low"][i]), 2),
            "close": round(float(bars["close"][i]), 2),
            "vol": round(float((bars.get("vol") or [0.0])[i] or 0.0), 1),
        }
        for i in range(len(bars["close"]))
    ]

    return {
        "ok": True,
        "symbol": validation["instrument"],
        "tf": tf,
        "api_tf": api_tf,
        "labels": {
            "heatmap": "Estimated Liquidity (Historical Volume Concentration)",
            "volume": vol_analysis.get("volume_source", "Broker Tick-Volume Data"),
            "zones": "Price-Based Liquidity Zone",
            "absorption": "Price-Activity-Based Absorption Estimate",
        },
        "volume_estimated": bool(vol_analysis.get("volume_estimated", False)),
        "volume_missing_pct": vol_analysis.get("volume_missing_pct", 0.0),
        "entry_state_machine": setup.get("entry_state_machine"),
        "data_limitations": DATA_LIMITATIONS,
        "validation": validation,
        "tick": tick,
        "candles": candles,
        "ema20": ema20,
        "ema50": ema50,
        "vwap": vwap,
        "profile_buckets": buckets,
        "poc": poc,
        "vah": vah,
        "val": val,
        "price_min": lo_px,
        "price_max": hi_px,
        "liquidity_walls": walls,
        "sweeps": sweeps,
        "absorptions": absorptions,
        "volume_analysis": vol_analysis,
        "session_analysis": sess_info,
        "mtf_matrix": mtf_matrix,
        "footprint_summary": {
            "true_footprint_available": has_tape,
            "delta_status": "ACTIVE" if has_tape else "UNAVAILABLE (OTC Spot)",
            "hvn_count": hvn_cnt,
            "lvn_count": lvn_cnt,
            "poc": poc,
            "vah": vah,
            "val": val,
        },
        "trade_setup": setup,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
