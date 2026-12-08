"""
footprint_engine.py - Honest Volume-Node & Footprint Availability Engine for XAU/USD
Never fabricates Bid/Ask executed volume, Delta, or CVD on OTC Spot OANDA/Broker feeds.
Instead computes authentic Broker Tick-Volume POC/VAH/VAL, HVN, LVN, and Volume Clusters,
while explicitly marking Bid/Ask/Delta/CVD/Stacked Imbalances as UNAVAILABLE without L2/Tape.
"""
from datetime import datetime, timezone

import heatmap_engine as hm


def build_footprint(source, tf="15m", comex_adapter=None):
    if not source:
        return {
            "ok": False,
            "error": "Market data source disconnected",
            "true_footprint_available": False,
            "delta_status": "UNAVAILABLE (Data Source Disconnected)",
        }

    api_tf = hm._TF_MAP.get(str(tf).lower(), "M15")
    raw = source.get_rates(api_tf, 180)
    if (not raw or len(raw.get("close") or []) < 30) and api_tf == "M30":
        raw = hm._resample_bars(source.get_rates("M15", 360), 30)

    if not raw or len(raw.get("close") or []) < 20:
        return {
            "ok": False,
            "error": f"Insufficient {api_tf} candles for footprint/volume-node analysis",
            "true_footprint_available": False,
            "delta_status": "UNAVAILABLE (Insufficient Candles)",
        }

    n_all = len(raw["close"])
    sl_start = max(0, n_all - 120)
    bars = {k: v[sl_start:] for k, v in raw.items() if isinstance(v, list) and len(v) == n_all}

    adp = comex_adapter or getattr(source, "comex_adapter", None)
    comex_snap = None
    if adp is not None and hasattr(adp, "is_available") and adp.is_available():
        try:
            import comex_adapter as cx_mod
            comex_snap = cx_mod.get_comex_orderflow_snapshot(adapter=adp)
        except Exception:
            comex_snap = None

    has_tape = bool(comex_snap and comex_snap.get("available"))
    vols, vol_estimated, vol_missing_pct, vol_source = hm._inspect_volume_series(bars)
    buckets, poc, vah, val, lo_px, hi_px = hm._build_profile_buckets(bars, n_buckets=48)

    # HVN (High Volume Nodes) >= 0.70 intensity; LVN (Low Volume Nodes) interior <= 0.25 intensity
    hvn = [
        {"low": b["low"], "high": b["high"], "mid": b["mid"], "intensity": b["intensity"], "tick_vol": b["total_tick_vol"]}
        for b in buckets
        if b["intensity"] >= 0.70
    ]
    interior = buckets[2:-2] if len(buckets) > 6 else buckets
    lvn = [
        {"low": b["low"], "high": b["high"], "mid": b["mid"], "intensity": b["intensity"], "tick_vol": b["total_tick_vol"]}
        for b in interior
        if b["intensity"] <= 0.25
    ]

    # Volume Clusters: bars with RVOL >= 1.35x showing heavy tick-volume concentration
    n = len(bars["close"])
    clusters = []
    for i in range(max(0, n - 40), n):
        win = vols[max(0, i - 20) : i]
        avg20 = sum(win) / float(len(win)) if win else vols[i]
        rvol = vols[i] / avg20 if avg20 > 0 else 1.0
        if rvol >= 1.35:
            clusters.append(
                {
                    "idx": i,
                    "time": int(bars["time"][i]),
                    "low": round(float(bars["low"][i]), 2),
                    "high": round(float(bars["high"][i]), 2),
                    "close": round(float(bars["close"][i]), 2),
                    "tick_vol": round(vols[i], 1),
                    "rvol": round(rvol, 2),
                }
            )

    total_tick_vol = round(sum(vols), 1)
    required_feed_note = (
        "True Bid/Ask Volume, Delta, CVD, Buy/Sell Imbalances, and Stacked Imbalances require "
        "trade-level executed volume with aggressor-side classification (e.g., CME COMEX GC Futures "
        "via Rithmic, dxFeed, or CQG MBO/Tick Tape). OTC Spot OANDA/Broker feeds provide tick count only."
    )

    return {
        "ok": True,
        "symbol": getattr(source, "symbol", "XAUUSD"),
        "tf": tf,
        "api_tf": api_tf,
        "label": "Estimated Tick-Volume Profile (HVN / LVN / Clusters — Not Exchange Footprint)",
        "true_footprint_available": has_tape,
        "delta_status": "ACTIVE" if has_tape else "UNAVAILABLE (OTC Spot — No Trade-Level Aggressor Data)",
        "required_feed_note": required_feed_note,
        "bid_volume": comex_snap["bid_executed_volume"] if has_tape else None,
        "ask_volume": comex_snap["ask_executed_volume"] if has_tape else None,
        "total_volume": comex_snap["total_executed_volume"] if has_tape else total_tick_vol,
        "volume_type": comex_snap["feed_provider"] if has_tape else vol_source,
        "volume_estimated": False if has_tape else vol_estimated,
        "volume_missing_pct": 0.0 if has_tape else vol_missing_pct,
        "delta": comex_snap["volume_delta"] if has_tape else None,
        "cvd": comex_snap["cvd"] if has_tape else None,
        "cvd_discontinuities": comex_snap.get("cvd_discontinuities", []) if has_tape else [],
        "positive_negative_delta": ("POSITIVE" if comex_snap["volume_delta"] > 0 else ("NEGATIVE" if comex_snap["volume_delta"] < 0 else "FLAT")) if has_tape else None,
        "buy_imbalances": comex_snap["stacked_imbalances"].get("buy_stacks") if has_tape else None,
        "sell_imbalances": comex_snap["stacked_imbalances"].get("sell_stacks") if has_tape else None,
        "stacked_imbalances": comex_snap["stacked_imbalances"] if has_tape else None,
        "volume_poc": poc,
        "vah": vah,
        "val": val,
        "price_min": lo_px,
        "price_max": hi_px,
        "hvn": sorted(hvn, key=lambda x: -x["intensity"])[:6],
        "lvn": sorted(lvn, key=lambda x: x["intensity"])[:6],
        "volume_clusters": clusters[-10:],
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
