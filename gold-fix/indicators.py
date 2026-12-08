"""Pure-python indicators (numpy ki zaroorat nahi). Sab closed candles par chalte hain."""


def ema(values, n):
    if len(values) < n:
        return None
    k = 2.0 / (n + 1)
    e = sum(values[:n]) / n
    for v in values[n:]:
        e = v * k + e * (1 - k)
    return e


def atr(high, low, close, n=14):
    """Wilder ATR."""
    if len(close) < n + 1:
        return None
    trs = []
    for i in range(1, len(close)):
        trs.append(max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])))
    a = sum(trs[:n]) / n
    for t in trs[n:]:
        a = (a * (n - 1) + t) / n
    return a


def rsi(close, n=14):
    s = rsi_series(close, n)
    return s[-1] if s else None


def rsi_series(close, n=14):
    """Calculates Wilder's RSI series for all closed bars."""
    if len(close) < n + 1:
        return [50.0] * len(close)
    gains, losses = [], []
    for i in range(1, len(close)):
        d = close[i] - close[i - 1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    series = [50.0] * n
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    val = 100.0 if al == 0 else (100.0 - 100.0 / (1.0 + ag / al))
    series.append(val)
    for g, l in zip(gains[n:], losses[n:]):
        ag = (ag * (n - 1) + g) / n
        al = (al * (n - 1) + l) / n
        val = 100.0 if al == 0 else (100.0 - 100.0 / (1.0 + ag / al))
        series.append(val)
    return series


def rvol(vol, lookback=20):
    """Aakhri closed candle ka volume / pichli `lookback` candles ka average."""
    if len(vol) < lookback + 1:
        return None
    avg = sum(vol[-lookback - 1:-1]) / lookback
    if avg <= 0:
        return None
    return vol[-1] / avg


def atr_series(high, low, close, n=14):
    """Wilder ATR series aligned to close indices (None until index n)."""
    length = len(close)
    out = [None] * length
    if length < n + 1:
        return out
    trs = [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
           for i in range(1, length)]
    a = sum(trs[:n]) / n
    out[n] = a
    for idx, t in enumerate(trs[n:], start=n + 1):
        a = (a * (n - 1) + t) / n
        out[idx] = a
    return out


def adx(high, low, close, n=14):
    """
    Wilder Average Directional Index (ADX, +DI, -DI) on closed candles.
    Returns dict {"adx": float, "plus_di": float, "minus_di": float} or None if insufficient bars.
    """
    length = len(close)
    if length < 2 * n + 1:
        return None
    trs, plus_dm, minus_dm = [], [], []
    for i in range(1, length):
        tr = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        up_move = high[i] - high[i - 1]
        dn_move = low[i - 1] - low[i]
        trs.append(tr)
        plus_dm.append(up_move if (up_move > dn_move and up_move > 0) else 0.0)
        minus_dm.append(dn_move if (dn_move > up_move and dn_move > 0) else 0.0)

    sm_tr = sum(trs[:n])
    sm_p = sum(plus_dm[:n])
    sm_m = sum(minus_dm[:n])
    dx_vals = []
    pdi_last = mdi_last = 0.0
    for k in range(n - 1, len(trs)):
        if k > n - 1:
            sm_tr = sm_tr - (sm_tr / n) + trs[k]
            sm_p = sm_p - (sm_p / n) + plus_dm[k]
            sm_m = sm_m - (sm_m / n) + minus_dm[k]
        pdi = 100.0 * sm_p / sm_tr if sm_tr > 0 else 0.0
        mdi = 100.0 * sm_m / sm_tr if sm_tr > 0 else 0.0
        denom = pdi + mdi
        dx_vals.append(100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0)
        pdi_last, mdi_last = pdi, mdi

    if len(dx_vals) < n:
        return None
    adx_val = sum(dx_vals[:n]) / n
    for dx in dx_vals[n:]:
        adx_val = (adx_val * (n - 1) + dx) / n
    return {"adx": round(adx_val, 2), "plus_di": round(pdi_last, 2), "minus_di": round(mdi_last, 2)}


def vwap(bars, start_ts=None):
    """
    Session-anchored Volume-Weighted Average Price from closed bars dict.
    Uses typical price (high+low+close)/3 weighted by vol. Returns rounded float or None.
    """
    if not bars or not bars.get("close"):
        return None
    times = bars.get("time") or []
    highs, lows, closes = bars["high"], bars["low"], bars["close"]
    vols = bars.get("vol") or []
    if len(vols) != len(closes):
        return None
    if start_ts is None and times:
        t0 = int(times[-1])
        start_ts = (t0 // 86400) * 86400
    pv = vv = 0.0
    for idx, (h, l, c, v) in enumerate(zip(highs, lows, closes, vols)):
        if times and start_ts is not None and int(times[idx]) < int(start_ts):
            continue
        w = max(float(v or 0.0), 0.0)
        if w <= 0:
            continue
        tp = (h + l + c) / 3.0
        pv += tp * w
        vv += w
    if vv <= 0:
        return None
    return round(pv / vv, 2)


def displacement_metrics(o, h, l, c, atr_val):
    """Compute body size, ATR multiple, and body/range efficiency ratio for one candle."""
    body = abs(c - o)
    rng = max(h - l, 1e-9)
    ratio = body / rng
    atr_mult = (body / atr_val) if (atr_val and atr_val > 0) else 0.0
    direction = "BUY" if c > o else ("SELL" if c < o else "FLAT")
    return {
        "direction": direction,
        "body": round(body, 3),
        "range": round(rng, 3),
        "body_range_ratio": round(ratio, 3),
        "atr_mult": round(atr_mult, 3),
    }
