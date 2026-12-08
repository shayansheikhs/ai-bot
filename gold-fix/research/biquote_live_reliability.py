#!/usr/bin/env python3
"""
research/biquote_live_reliability.py - 5-Minute Live Biquote Freshness, Streaming & Latency Reliability Test.

Concurrently monitors:
  1. REST `/api/XAUUSD` polling (every ~3.0s) -> HTTP codes, latencies, spread, age, bid/ask transitions.
  2. Live SignalR `BiquoteSignalRStream` -> connection health, live ticks, timestamp progression,
     duplicates, reconnects, interruptions.
  3. Independent reference price comparison (Dukascopy free public spot feed) without claiming broker parity.

Saves full telemetry to `logs/biquote_live_reliability.json`.
"""

import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import biquote_client as bq
import mt5_client as mc


def _utc_iso(ts=None):
    return datetime.fromtimestamp(time.time() if ts is None else float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _percentile(sorted_vals, pct):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def run_reliability_test(duration_sec=300.0, poll_interval=3.0):
    started_utc = _utc_iso()
    sess = requests.Session()
    sess.headers["User-Agent"] = "GoldQuantDesk/4.1"
    stream = bq.BiquoteSignalRStream(symbol="XAUUSD", max_quote_age_sec=60.0)
    stream.start()

    latencies = []
    status_counts = {}
    quote_ages = []
    spreads = []
    unique_quotes = set()
    state_transitions = []
    last_mkt_state = None
    last_tick_ts = None
    repeated_count = 0
    stale_count = 0
    rest_total = 0
    rest_ok = 0
    max_gap_between_changes = 0.0
    last_change_wall = time.time()

    t_end = time.time() + float(duration_sec)
    while time.time() < t_end:
        now = time.time()
        t0 = time.perf_counter()
        rest_total += 1
        try:
            r = sess.get(f"{bq.DEFAULT_BASE_URL}/api/XAUUSD", timeout=10)
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            latencies.append(ms)
            sc = str(r.status_code)
            status_counts[sc] = status_counts.get(sc, 0) + 1
            if r.status_code == 200:
                rest_ok += 1
                raw = r.json()
                tick = bq.validate_tick_payload(raw, now_ts=now, max_quote_age_sec=60.0)
                if tick:
                    quote_ages.append(tick["age_sec"])
                    spreads.append(tick["spread"])
                    if tick["is_stale"] or tick["market_state"] != "open":
                        stale_count += 1
                    if tick["market_state"] != last_mkt_state:
                        state_transitions.append({
                            "wall_utc": _utc_iso(now),
                            "from": last_mkt_state,
                            "to": tick["market_state"],
                            "quote_utc": tick["source_time_iso"],
                            "age_sec": tick["age_sec"],
                        })
                        last_mkt_state = tick["market_state"]
                    qsig = (tick["source_time_iso"], tick["bid"], tick["ask"])
                    if qsig in unique_quotes:
                        repeated_count += 1
                    else:
                        unique_quotes.add(qsig)
                        max_gap_between_changes = max(max_gap_between_changes, now - last_change_wall)
                        last_change_wall = now
                    last_tick_ts = tick
        except Exception:
            status_counts["ERR"] = status_counts.get("ERR", 0) + 1

        sleep_left = min(poll_interval, max(0.0, t_end - time.time()))
        if sleep_left > 0:
            time.sleep(sleep_left)

    sh = stream.health()
    stream_last = stream.get_latest_quote()
    stream.stop()

    # Independent reference check (Dukascopy public spot feed) for cross-provider sanity
    ref_cmp = {}
    try:
        duka = mc.SpotWebSource()
        d_m5 = duka.get_rates("M5", 5)
        if d_m5 and d_m5.get("close") and last_tick_ts:
            d_close = float(d_m5["close"][-1])
            d_utc = _utc_iso(d_m5["time"][-1])
            ref_cmp = {
                "reference_provider": "Dukascopy public XAU/USD BID",
                "ref_last_m5_utc": d_utc,
                "ref_last_m5_close": d_close,
                "biquote_bid": last_tick_ts["bid"],
                "biquote_ask": last_tick_ts["ask"],
                "biquote_quote_utc": last_tick_ts["source_time_iso"],
                "basis_diff_usd": round(last_tick_ts["mid"] - d_close, 3),
                "note": "Indicative OTC comparison only; exact parity across independent brokers is not expected.",
            }
    except Exception as e:
        ref_cmp = {"error": str(e)}

    lat_sorted = sorted(latencies)
    out = {
        "started_utc": started_utc,
        "ended_utc": _utc_iso(),
        "duration_sec": round(duration_sec, 1),
        "rest_requests": rest_total,
        "rest_success_count": rest_ok,
        "rest_success_pct": round((rest_ok / rest_total) * 100.0, 2) if rest_total else 0.0,
        "http_status_counts": status_counts,
        "latency_ms": {
            "avg": round(statistics.mean(lat_sorted), 2) if lat_sorted else None,
            "median": round(statistics.median(lat_sorted), 2) if lat_sorted else None,
            "p95": round(_percentile(lat_sorted, 95), 2) if lat_sorted else None,
            "p99": round(_percentile(lat_sorted, 99), 2) if lat_sorted else None,
            "max": round(max(lat_sorted), 2) if lat_sorted else None,
        },
        "spread_usd": {
            "avg": round(statistics.mean(spreads), 4) if spreads else None,
            "max": round(max(spreads), 4) if spreads else None,
        },
        "quote_age_sec": {
            "min": round(min(quote_ages), 2) if quote_ages else None,
            "median": round(statistics.median(quote_ages), 2) if quote_ages else None,
            "max": round(max(quote_ages), 2) if quote_ages else None,
        },
        "stale_or_closed_pct": round((stale_count / rest_ok) * 100.0, 2) if rest_ok else 100.0,
        "unique_quote_updates_rest": len(unique_quotes),
        "repeated_identical_rest_polls": repeated_count,
        "longest_unupdated_interval_sec": round(max_gap_between_changes, 1),
        "market_state_transitions": state_transitions,
        "final_tick": last_tick_ts,
        "signalr_stream": {
            "health": sh,
            "latest_quote": stream_last,
        },
        "independent_reference_comparison": ref_cmp,
    }
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    with open(os.path.join(ROOT, "logs", "biquote_live_reliability.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, default=str)
    print(json.dumps(out, indent=2, default=str))
    return out


if __name__ == "__main__":
    dur = float(sys.argv[1]) if len(sys.argv) > 1 else 300.0
    run_reliability_test(duration_sec=dur, poll_interval=3.0)
