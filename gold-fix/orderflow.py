"""
Order-flow PROXIES (free data). Asli order book / footprint nahi hai:
  * Volume profile: MT5 tick_volume (live) ya Yahoo futures volume (paper). Har candle ka volume
    uske high-low range par barabar baant kar bins banaye jate hain.
  * Delta / CVD: live MT5 par copy_ticks (uptick = buy, downtick = sell), warna bar proxy:
    delta = volume x (2 * (close - low) / (high - low) - 1). Dono 'approx' hain.
"""
from datetime import datetime, timezone

import gold_config as cfg


def volume_profile(bars, bin_size=None, value_area_pct=70.0):
    """bars: dict(time, open, high, low, close, vol). Returns POC, VAH, VAL, HVN/LVN aur bins."""
    hs, ls, vs = bars.get("high", []), bars.get("low", []), bars.get("vol", [])
    if not hs or not vs or sum(vs) <= 0:
        return None
    lo, hi = min(ls), max(hs)
    bin_size = bin_size or float(getattr(cfg, "OF_PROFILE_BIN_USD", 1.0))
    nb = max(1, int((hi - lo) / bin_size) + 1)
    if nb > 2000:  # bohat bara range: bins mote karo
        bin_size = (hi - lo) / 2000.0; nb = 2001
    bins = [0.0] * nb
    for h, l, v in zip(hs, ls, vs):
        if v <= 0:
            continue
        a, b = int((l - lo) / bin_size), int((h - lo) / bin_size)
        share = v / (b - a + 1)
        for k in range(a, b + 1):
            bins[k] += share
    total = sum(bins)
    poc_i = max(range(nb), key=lambda k: bins[k])
    # Value area: POC se dono taraf phailao jab tak 70% volume na aa jaye
    lo_i = hi_i = poc_i; acc = bins[poc_i]
    while acc < total * value_area_pct / 100.0 and (lo_i > 0 or hi_i < nb - 1):
        up = bins[hi_i + 1] if hi_i < nb - 1 else -1
        dn = bins[lo_i - 1] if lo_i > 0 else -1
        if up >= dn:
            hi_i += 1; acc += up
        else:
            lo_i -= 1; acc += dn
    px = lambda k: round(lo + (k + 0.5) * bin_size, 2)
    avg = total / nb
    hvn, lvn = [], []
    for k in range(1, nb - 1):
        if bins[k] >= bins[k - 1] and bins[k] >= bins[k + 1] and bins[k] >= 1.3 * avg:
            hvn.append(px(k))
        if bins[k] <= bins[k - 1] and bins[k] <= bins[k + 1] and bins[k] <= 0.5 * avg and lo_i <= k <= hi_i:
            lvn.append(px(k))
    return {"poc": px(poc_i), "vah": px(hi_i), "val": px(lo_i), "hvn": hvn, "lvn": lvn,
            "bin_size": round(bin_size, 4), "low": round(lo, 2),
            "bins": [round(x, 1) for x in bins], "total_volume": round(total, 1)}


def bar_delta(bars):
    """Bar-based delta proxy (approx): close range ke upar = buyers, neeche = sellers."""
    out = []
    for h, l, c, v in zip(bars["high"], bars["low"], bars["close"], bars["vol"]):
        rng = h - l
        out.append(0.0 if rng <= 0 else v * (2.0 * (c - l) / rng - 1.0))
    return out


def cvd(deltas):
    s, out = 0.0, []
    for d in deltas:
        s += d; out.append(round(s, 1))
    return out


def tick_delta_mt5(source, minutes=240):
    """Live MT5 ticks se uptick/downtick delta (approx). 15m buckets. Na mile to None."""
    try:
        import MetaTrader5 as mt5
        import time as _t
        off = getattr(source, "broker_offset_sec", 0)
        frm = datetime.fromtimestamp(_t.time() + off - minutes * 60, tz=timezone.utc).replace(tzinfo=None)
        ticks = mt5.copy_ticks_from(source.symbol, frm, 200000, mt5.COPY_TICKS_ALL)
        if ticks is None or len(ticks) < 10:
            return None
        buckets, last = {}, None
        for t in ticks:
            px = float(t["bid"]) or float(t["last"])
            if last is not None and px != last:
                b = (int(t["time"]) - off) // 900 * 900
                buckets[b] = buckets.get(b, 0.0) + (1.0 if px > last else -1.0)
            last = px
        keys = sorted(buckets)
        return {"time": keys, "delta": [buckets[k] for k in keys], "method": "MT5 tick uptick/downtick (approx)"}
    except Exception:
        return None


def session_bars(m15, now_ts=None):
    """Aaj (UTC din) ke 15m bars; kam hon to pichle 96 bars."""
    if not m15 or not m15.get("time"):
        return None
    t_last = now_ts or m15["time"][-1]
    day0 = int(t_last) // 86400 * 86400
    idx = [i for i, t in enumerate(m15["time"]) if t >= day0]
    if len(idx) < 8:
        idx = list(range(max(0, len(m15["time"]) - 96), len(m15["time"])))
    return {k: [m15[k][i] for i in idx] for k in ("time", "open", "high", "low", "close", "vol")}


def analyze(source, m15, side, sweep_idx, sweep_extreme, entry_px, fvg_info, atr_1h):
    """Order-flow proxies + optional filter results (filters sirf config flags ON hon to block karte hain)."""
    out = {"available": False, "label": "approx (tick volume / bar proxy - asli order book nahi)"}
    try:
        sess = session_bars(m15)
        prof = volume_profile(sess) if sess else None
        deltas = bar_delta(m15)
        live = tick_delta_mt5(source) if getattr(source, "name", "") == "MT5" else None
        out.update({"available": prof is not None, "profile": prof, "delta_method":
                    live["method"] if live else "bar close-position x volume (approx)"})
        tail = 64
        out["cvd_series"] = cvd(live["delta"])[-tail:] if live else cvd(deltas[-tail:])
        out["cvd_times"] = (live["time"][-tail:] if live else m15["time"][-tail:])
        # --- Filter 1: sweep candle volume spike ---
        lb = cfg.RVOL_LOOKBACK
        sweep_rvol = None
        if sweep_idx is not None and sweep_idx >= lb:
            avg = sum(m15["vol"][sweep_idx - lb:sweep_idx]) / lb
            sweep_rvol = round(m15["vol"][sweep_idx] / avg, 2) if avg > 0 else None
        out["sweep_rvol"] = sweep_rvol
        out["sweep_rvol_ok"] = bool(sweep_rvol is not None and sweep_rvol >= getattr(cfg, "OF_SWEEP_RVOL_MIN", 1.5))
        # --- Filter 2: delta divergence / absorption at sweep ---
        # SELL: sweep ne naya high banaya lekin sweep candle(s) ka delta negative (buyers absorb hue) ya
        # CVD pichle swing high ke waqt se kam. BUY ulta.
        div = False
        if sweep_idx is not None and sweep_idx >= 2:
            d_sw = sum(deltas[max(0, sweep_idx - 1):sweep_idx + 1])
            c = cvd(deltas[max(0, sweep_idx - cfg.SWING_LOOKBACK_15M):sweep_idx + 1])
            prior = c[:-2]
            if side == "SELL":
                div = d_sw < 0 or (prior and c[-1] < max(prior))
            else:
                div = d_sw > 0 or (prior and c[-1] > min(prior))
        out["delta_div_ok"] = bool(div)
        # --- Filter 3: entry HVN/POC ke paas, ya FVG ek LVN par ---
        zone_ok, zone_desc = False, None
        if prof and entry_px:
            tol = getattr(cfg, "OF_ZONE_TOL_ATR", 0.25) * (atr_1h or 15.0)
            for lvl, nm in [(prof["poc"], "POC")] + [(h, "HVN") for h in prof["hvn"]]:
                if abs(entry_px - lvl) <= tol:
                    zone_ok, zone_desc = True, f"Entry {nm} {lvl:.2f} ke paas"
                    break
            ft, fb = (fvg_info or {}).get("fvg_top"), (fvg_info or {}).get("fvg_bottom")
            if not zone_ok and ft and fb:
                for lv in prof["lvn"]:
                    if fb <= lv <= ft:
                        zone_ok, zone_desc = True, f"FVG LVN {lv:.2f} par"
                        break
        out["zone_ok"], out["zone_desc"] = zone_ok, zone_desc
        if prof:  # UI ke liye bins chhote rakho
            out["profile_ui"] = {k: prof[k] for k in ("poc", "vah", "val", "hvn", "lvn", "bin_size", "low")}
            step = max(1, len(prof["bins"]) // 40)
            out["profile_ui"]["bins"] = [round(sum(prof["bins"][i:i + step]), 1) for i in range(0, len(prof["bins"]), step)]
            out["profile_ui"]["ui_bin"] = round(prof["bin_size"] * step, 4)
            out.pop("profile")
    except Exception as e:
        out["error"] = str(e)
    return out


def filter_failures(of):
    """Config flags ke hisab se blocking reasons."""
    fails = []
    if not of or not of.get("available"):
        if any(getattr(cfg, k, False) for k in ("OF_REQUIRE_SWEEP_RVOL", "OF_REQUIRE_DELTA_DIV", "OF_REQUIRE_VOLUME_ZONE")):
            fails.append("Order-flow data nahi mila (filter ON)")
        return fails
    if getattr(cfg, "OF_REQUIRE_SWEEP_RVOL", False) and not of.get("sweep_rvol_ok"):
        fails.append(f"OF: sweep candle RVOL {of.get('sweep_rvol')} < {getattr(cfg, 'OF_SWEEP_RVOL_MIN', 1.5)}")
    if getattr(cfg, "OF_REQUIRE_DELTA_DIV", False) and not of.get("delta_div_ok"):
        fails.append("OF: sweep par delta divergence/absorption nahi (approx)")
    if getattr(cfg, "OF_REQUIRE_VOLUME_ZONE", False) and not of.get("zone_ok"):
        fails.append("OF: entry POC/HVN ke paas nahi, na FVG LVN par")
    return fails
