"""
v5: SMC Chart ke extra objects (sab simple, transparent algorithms; koi fake data nahi).
Har function sirf candles dict (time/open/high/low/close/vol, UTC epoch) par chalta hai.
"""
from datetime import datetime, timezone, timedelta

import gold_config as cfg
import orderflow as of


def _hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ---------------- Trend lines & channels ----------------
def trend_lines(c, swings, tf_sec, extend_bars=20):
    """Aakhri 2 swing highs (lower highs = resistance) / 2 swing lows (higher lows = support) ko jodo,
    aage extend karo. Pehla close line ke paar = BREAK. Channel = parallel line beech ke extreme se."""
    n, out = len(c["close"]), []
    for kind in ("high", "low"):
        pts = [s for s in swings if s["type"] == kind][-3:]
        if len(pts) < 2:
            continue
        a, b = pts[-2], pts[-1]
        if b["i"] == a["i"]:
            continue
        slope = (b["price"] - a["price"]) / (b["i"] - a["i"])
        # resistance = falling highs, support = rising lows (warna trendline ka matlab nahi)
        if (kind == "high" and slope >= 0) or (kind == "low" and slope <= 0):
            if len(pts) == 3:
                a, b = pts[0], pts[2]
                slope = (b["price"] - a["price"]) / (b["i"] - a["i"])
                if (kind == "high" and slope >= 0) or (kind == "low" and slope <= 0):
                    continue
            else:
                continue
        val = lambda i: a["price"] + slope * (i - a["i"])
        brk = None
        for j in range(b["i"] + 1, n):
            if (kind == "high" and c["close"][j] > val(j)) or (kind == "low" and c["close"][j] < val(j)):
                brk = j
                break
        end_i = (n - 1 + extend_bars) if brk is None else brk
        t_end = int(c["time"][-1]) + (end_i - (n - 1)) * tf_sec if end_i > n - 1 else int(c["time"][end_i])
        line = {"kind": "resistance" if kind == "high" else "support", "t1": int(c["time"][a["i"]]), "p1": round(a["price"], 2),
                "t2": t_end, "p2": round(val(end_i), 2), "broken": brk is not None,
                "break_time": int(c["time"][brk]) if brk is not None else None,
                "touches": 1 + sum(1 for p in pts if p is not a and abs(p["price"] - val(p["i"])) <= 0.0015 * p["price"])}
        # channel: opposite extreme between anchors, same slope
        seg = range(a["i"], b["i"] + 1)
        if kind == "high":
            k = min(seg, key=lambda i: c["low"][i] - val(i)); off = c["low"][k] - val(k)
        else:
            k = max(seg, key=lambda i: c["high"][i] - val(i)); off = c["high"][k] - val(k)
        line["channel"] = {"t1": line["t1"], "p1": round(a["price"] + off, 2), "t2": t_end, "p2": round(val(end_i) + off, 2)}
        out.append(line)
    return out


# ---------------- Breaker / mitigation blocks ----------------
def breaker_mitigation(c, obs_all):
    """OB jiske paar candle CLOSE ho gayi = fail. Agar fail hone wali move ne OB leg ka extreme bhi le liya
    (sweep) = BREAKER, warna = MITIGATION block. Dono ab ulti side ke zone hain."""
    n, out = len(c["close"]), []
    for o in obs_all:
        i0 = o["from_i"]
        b0 = o.get("break_i", i0)  # fail sirf BOS/CHoCH break ke baad gina jata hai
        lo_i = max(0, i0 - 6)
        if o["side"] == "BUY":
            leg_ext = min(c["low"][lo_i:i0 + 1])
            fail = next((j for j in range(b0 + 1, n) if c["close"][j] < o["bottom"]), None)
            if fail is None:
                continue
            swept = min(c["low"][i0 + 1:fail + 1]) < leg_ext
            new_side = "SELL"
        else:
            leg_ext = max(c["high"][lo_i:i0 + 1])
            fail = next((j for j in range(b0 + 1, n) if c["close"][j] > o["top"]), None)
            if fail is None:
                continue
            swept = max(c["high"][i0 + 1:fail + 1]) > leg_ext
            new_side = "BUY"
        out.append({"type": "BREAKER" if swept else "MITIGATION", "side": new_side, "t1": int(c["time"][fail]),
                    "top": o["top"], "bottom": o["bottom"]})
    return out[-6:]


# ---------------- OTE ----------------
def ote_zone(c, events, swings):
    """Aakhri BOS/CHoCH ka impulse leg: break se pehle ka opposite swing -> break ke baad ka extreme.
    OTE = 0.62-0.79 retracement, EQ = 0.5."""
    if not events:
        return None
    e = events[-1]
    n = len(c["close"])
    if e["side"] == "BUY":
        lows = [s for s in swings if s["type"] == "low" and s["i"] < e["to_i"]]
        if not lows:
            return None
        start = lows[-1]["price"]; st_i = lows[-1]["i"]
        end = max(c["high"][e["to_i"]:n]); rng = end - start
        if rng <= 0:
            return None
        lv = lambda f: round(end - rng * f, 2)
    else:
        highs = [s for s in swings if s["type"] == "high" and s["i"] < e["to_i"]]
        if not highs:
            return None
        start = highs[-1]["price"]; st_i = highs[-1]["i"]
        end = min(c["low"][e["to_i"]:n]); rng = start - end
        if rng <= 0:
            return None
        lv = lambda f: round(end + rng * f, 2)
    return {"side": e["side"], "t1": int(c["time"][st_i]), "leg_start": round(start, 2), "leg_end": round(end, 2),
            "fib_236": lv(0.236), "fib_382": lv(0.382),
            "eq_50": lv(0.5), "ote_62": lv(0.618), "ote_705": lv(0.705), "ote_79": lv(0.786),
            "ext_1272": round(end + rng * 0.272 if e["side"] == "BUY" else end - rng * 0.272, 2),
            "ext_1618": round(end + rng * 0.618 if e["side"] == "BUY" else end - rng * 0.618, 2)}  # agent_3 jaisi fib


# ---------------- Inducement ----------------
def inducement(c, pois, swings_minor):
    """Price aur nearest POI ke beech ka aakhri minor (k=1) swing = inducement (chhoti liquidity)."""
    if not pois:
        return []
    px, out = c["close"][-1], []
    above = [p for p in pois if p["bottom"] > px]
    below = [p for p in pois if p["top"] < px]
    if above:
        poi = min(above, key=lambda p: p["bottom"])
        cand = [s for s in swings_minor if s["type"] == "high" and px < s["price"] < poi["bottom"]]
        if cand:
            s = cand[-1]
            out.append({"side": "SELL", "time": int(c["time"][s["i"]]), "price": round(s["price"], 2),
                        "taken": any(h > s["price"] for h in c["high"][s["i"] + 1:])})
    if below:
        poi = max(below, key=lambda p: p["top"])
        cand = [s for s in swings_minor if s["type"] == "low" and poi["top"] < s["price"] < px]
        if cand:
            s = cand[-1]
            out.append({"side": "BUY", "time": int(c["time"][s["i"]]), "price": round(s["price"], 2),
                        "taken": any(l < s["price"] for l in c["low"][s["i"] + 1:])})
    return out


# ---------------- Sessions / killzones ----------------
def _sessions():
    return [("ASIAN", _hm(cfg.ASIAN_START_UTC), _hm(cfg.ASIAN_END_UTC)),
            ("LONDON", _hm(cfg.LONDON_START_UTC), _hm(cfg.LONDON_END_UTC)),
            ("NY", _hm(cfg.NY_START_UTC), _hm(cfg.NY_END_UTC))]


def killzones(c, tf_sec):
    if tf_sec > 3600 or not c["time"]:
        return []
    t0, t1 = int(c["time"][0]), int(c["time"][-1])
    out, day = [], t0 // 86400 * 86400
    while day <= t1:
        for name, a, b in _sessions():
            s, e = day + a * 60, day + b * 60
            if e >= t0 and s <= t1 + tf_sec:
                out.append({"name": name, "t1": s, "t2": e})
        day += 86400
    return out


def session_levels(m15):
    """Har mukammal session (pichle 3) ka high/low + kya baad mein sweep hua (aur close wapas andar = reclaim)."""
    if not m15 or not m15.get("time"):
        return [], []
    T, H, L, C = m15["time"], m15["high"], m15["low"], m15["close"]
    t_last = int(T[-1])
    wins = []
    day = t_last // 86400 * 86400
    for d in (day - 86400, day):
        for name, a, b in _sessions():
            s, e = d + a * 60, d + b * 60
            if e <= t_last:
                wins.append((name, s, e))
    wins = wins[-3:]
    levels, sweeps = [], []
    for name, s, e in wins:
        idx = [i for i, t in enumerate(T) if s <= t < e]
        if not idx:
            continue
        hi, lo = max(H[i] for i in idx), min(L[i] for i in idx)
        levels.append({"session": name, "start": s, "end": e, "high": round(hi, 2), "low": round(lo, 2)})
        after = [i for i in range(idx[-1] + 1, len(T))]
        for i in after:
            if H[i] > hi:
                sweeps.append({"session": name, "level": "high", "price": round(hi, 2), "time": int(T[i]),
                               "reclaimed": C[i] < hi})
                break
        for i in after:
            if L[i] < lo:
                sweeps.append({"session": name, "level": "low", "price": round(lo, 2), "time": int(T[i]),
                               "reclaimed": C[i] > lo})
                break
    return levels, sweeps


# ---------------- Opens (DST-aware via time_utils) ----------------
def _ny_offset_hours(dt_utc):
    import time_utils as tu
    off = tu.to_ny(dt_utc).utcoffset()
    return int(off.total_seconds() // 3600) if off is not None else -5


def opens(m15, d1=None, weekly_open=None):
    import time_utils as tu
    out = []
    if m15 and m15.get("time"):
        day0 = int(m15["time"][-1]) // 86400 * 86400
        for t, o in zip(m15["time"], m15["open"]):
            if int(t) >= day0:
                out.append({"label": "Daily Open 00:00 UTC", "price": round(o, 2), "time": int(t)})
                break
        last = datetime.fromtimestamp(int(m15["time"][-1]), tz=timezone.utc)
        ny_mid_ts = tu.ny_open_utc_ts(last, 0, 0)
        ny_0830_ts = tu.ny_open_utc_ts(last, 8, 30)
        for t, o in zip(m15["time"], m15["open"]):
            if int(t) >= ny_mid_ts:
                out.append({"label": "NY Midnight Open", "price": round(o, 2), "time": int(t)})
                break
        for t, o in zip(m15["time"], m15["open"]):
            if int(t) >= ny_0830_ts:
                out.append({"label": "NY 08:30 Open", "price": round(o, 2), "time": int(t)})
                break
    if weekly_open:
        out.append({"label": "Weekly Open", "price": weekly_open, "time": None})
    return out


def ndog_nwog_zones(m15):
    """Return NDOG/NWOG list for chart overlay."""
    import agent_3_smc_structure as a3
    g = a3.detect_ndog_nwog(m15, boundary=getattr(cfg, "TRADING_DAY_BOUNDARY", "18:00_ny"))
    out = []
    for k in ("ndog", "nwog"):
        z = g.get(k)
        if z:
            out.append({"type": z["type"], "t1": z["confirmed_time"], "top": z["zone_high"],
                        "bottom": z["zone_low"], "ce": z["ce"], "status": z["status"], "side": z["direction"]})
    return out


# ---------------- Liquidity voids ----------------
def liquidity_voids(c, fvgs_all):
    """Lagatar 2+ candles ke same-side FVGs (one-sided fast move) ko jod kar void box."""
    out, run = [], []
    for f in fvgs_all + [None]:
        if run and (f is None or f["side"] != run[-1]["side"] or f["from_i"] != run[-1]["from_i"] + 1):
            if len(run) >= 2:
                out.append({"side": run[0]["side"], "t1": int(c["time"][run[0]["from_i"]]),
                            "top": max(r["top"] for r in run), "bottom": min(r["bottom"] for r in run),
                            "bars": len(run) + 2})
            run = []
        if f is not None:
            run.append(f)
    return out[-5:]


# ---------------- Volume profile ----------------
def poc_levels(m15):
    vp = of.volume_profile(of.session_bars(m15)) if m15 else None
    if not vp:
        return None
    return {"poc": vp["poc"], "vah": vp["vah"], "val": vp["val"], "note": "tick-volume proxy (aaj ke 15m bars)"}


# ---------------- Confluence ----------------
def confluence(plan, a3, ote, poc, in_kz):
    """Sirf jo factors data mein hain unhi ki ginti. Score = mile / total."""
    if not plan:
        return None
    z = plan.get("zone")
    f = []
    f.append(("Liquidity sweep", bool(plan.get("sweep_extreme"))))
    f.append(("CHoCH/MSS confirm", bool(plan.get("mss_confirmed"))))
    f.append(("Entry zone (FVG/OB)", bool(z)))
    f.append(("4H trend OK", bool((a3 or {}).get("trend_ok"))))
    f.append(("Premium/Discount OK", bool((a3 or {}).get("zone_ok"))))
    ote_hit = bool(z and ote and ote["side"] == plan["side"] and
                   min(ote["ote_62"], ote["ote_79"]) <= z["top"] and max(ote["ote_62"], ote["ote_79"]) >= z["bottom"])
    f.append(("Zone OTE ke andar", ote_hit))
    poc_hit = bool(z and poc and abs(((z["top"] + z["bottom"]) / 2) - poc["poc"]) <= max(1.0, (z["top"] - z["bottom"]) * 2))
    f.append(("POC zone ke qareeb", poc_hit))
    f.append(("Killzone active", bool(in_kz)))
    got = sum(1 for _, ok in f if ok)
    return {"score": got, "total": len(f), "factors": [{"name": nm, "ok": ok} for nm, ok in f]}
