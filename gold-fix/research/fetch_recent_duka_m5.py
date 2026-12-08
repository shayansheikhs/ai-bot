#!/usr/bin/env python3
"""
Fetch fresh Dukascopy XAU/USD 5MIN bid candles from 2026-11-15 to now (2026-12-02)
and merge with historical M5 data from 2026-08-01 so H4 EMA200 has full warmup
before evaluating the last 40 days (2026-10-22 to 2026-12-02) and 20 days.
"""
import csv
import datetime
import json
import os
import time
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HIST_CSV = os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
OUT_CSV = os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv")

DUKA_URL = "https://freeserv.dukascopy.com/2.0/index.php"


def fetch_duka_chunk(start_ms):
    r = requests.get(
        DUKA_URL,
        params={
            "path": "chart/json3",
            "instrument": "XAU/USD",
            "offer_side": "B",
            "interval": "5MIN",
            "splits": "true",
            "stocks": "true",
            "limit": 2000,
            "last_update": int(start_ms),
            "jsonp": "_cb",
        },
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://freeserv.dukascopy.com/2.0/?path=chart/index",
        },
        timeout=12,
    )
    t = r.text
    rows = json.loads(t[t.index("(") + 1 : t.rindex(")")])
    return [x for x in rows if x and len(x) >= 5]


def main():
    cutoff_warmup_ms = int(datetime.datetime(2026, 8, 1, 0, 0, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    merged = {}

    if os.path.exists(HIST_CSV):
        with open(HIST_CSV, encoding="utf-8") as f:
            rd = csv.reader(f)
            for row in rd:
                if not row or not row[0].strip().lstrip("-").isdigit():
                    continue
                ts_ms = int(row[0])
                if ts_ms < cutoff_warmup_ms:
                    continue
                o, h, l, c = map(float, row[1:5])
                v = float(row[5]) if len(row) > 5 and row[5] else 0.0
                if h > 0:
                    merged[ts_ms] = (ts_ms, o, h, l, c, v)
        print(f"Loaded {len(merged)} warmup rows from historical CSV (>= 2026-08-01).")

    # Fetch forward from 2026-11-15 in steps (2000 5M bars ~ 6.9 calendar days, step 5 days)
    cur_ms = int(datetime.datetime(2026, 11, 15, 0, 0, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    now_ms = int(time.time() * 1000)
    step_ms = 5 * 86400 * 1000
    fetched_total = 0

    while cur_ms < now_ms:
        try:
            rows = fetch_duka_chunk(cur_ms)
            print(f"Chunk from {datetime.datetime.fromtimestamp(cur_ms/1000, datetime.timezone.utc)} -> {len(rows)} bars")
            if rows:
                for x in rows:
                    ts_ms = int(x[0])
                    if ts_ms <= now_ms and float(x[2]) > 0:
                        v = float(x[5]) if len(x) > 5 and x[5] is not None else 0.0
                        merged[ts_ms] = (ts_ms, float(x[1]), float(x[2]), float(x[3]), float(x[4]), v)
                        fetched_total += 1
        except Exception as e:
            print(f"Chunk error at {cur_ms}: {e}")
        cur_ms += step_ms
        time.sleep(0.3)

    # Also fetch most recent 2000 bars anchored near now - 6 days to ensure latest tail
    try:
        rows = fetch_duka_chunk(now_ms - 6 * 86400 * 1000)
        print(f"Tail chunk -> {len(rows)} bars")
        for x in rows:
            ts_ms = int(x[0])
            if ts_ms <= now_ms and float(x[2]) > 0:
                v = float(x[5]) if len(x) > 5 and x[5] is not None else 0.0
                merged[ts_ms] = (ts_ms, float(x[1]), float(x[2]), float(x[3]), float(x[4]), v)
    except Exception as e:
        print(f"Tail chunk error: {e}")

    sorted_rows = [merged[k] for k in sorted(merged.keys())]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        w.writerows(sorted_rows)

    first_dt = datetime.datetime.fromtimestamp(sorted_rows[0][0] / 1000, datetime.timezone.utc)
    last_dt = datetime.datetime.fromtimestamp(sorted_rows[-1][0] / 1000, datetime.timezone.utc)
    print(f"Saved {len(sorted_rows)} M5 rows to {OUT_CSV}")
    print(f"Date range UTC: {first_dt} -> {last_dt}")


if __name__ == "__main__":
    main()
