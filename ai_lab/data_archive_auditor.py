"""
Permanent 7-Timeframe Biquote Market-Data Continuity & Integrity Auditor (`ai_lab/data_archive_auditor.py`).
Audits M1, M5, M15, M30, H1, H4, D1 CSVs in `gold-fix/data/biquote_archive/` + `biquote_ticks.jsonl`
for monotonic ordering, duplicates, missing intervals vs normal weekend/rollover market closures,
and multi-month backtest feasibility. Never fabricates candles or switches instruments/providers.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from paths import GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
ARCHIVE_DIR = GOLD_FIX_DIR / "data" / "biquote_archive"
TICKS_JSONL = LOGS_DIR / "biquote_ticks.jsonl"

TF_SPECS = (
    ("M1", "xauusd_m1.csv", 60),
    ("M5", "xauusd_m5.csv", 300),
    ("M15", "xauusd_m15.csv", 900),
    ("M30", "xauusd_m30.csv", 1800),
    ("H1", "xauusd_h1.csv", 3600),
    ("H4", "xauusd_h4.csv", 14400),
    ("D1", "xauusd_d1.csv", 86400),
)


def _is_expected_gold_closure(ts_prev: int, ts_curr: int) -> bool:
    """Weekend (Fri 22:00 UTC..Sun 22:00 UTC) or daily CME/OTC rollover pause (21:00..23:05 UTC)."""
    d1 = datetime.fromtimestamp(ts_prev, tz=timezone.utc)
    d2 = datetime.fromtimestamp(ts_curr, tz=timezone.utc)
    gap_h = (ts_curr - ts_prev) / 3600.0
    if gap_h >= 40.0 and d1.weekday() in (4, 5):  # Weekend closure Fri->Sun
        return True
    if gap_h <= 2.5 and d1.hour in (21, 22) and d2.hour in (22, 23):  # Daily rollover pause
        return True
    return False


def audit_all_timeframes() -> dict:
    tf_reports = {}
    for tf, fname, step_sec in TF_SPECS:
        p = ARCHIVE_DIR / fname
        if not p.exists():
            tf_reports[tf] = {"exists": False, "bars": 0}
            continue
        rows = []
        bad_ohlc = 0
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f):
                try:
                    ts = int(float(r["timestamp_sec"]))
                    o, h, l, c = float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])
                    if h < l or o <= 0 or c <= 0 or h < max(o, c) or l > min(o, c):
                        bad_ohlc += 1
                    rows.append((ts, o, h, l, c, r["time_utc"]))
                except Exception:
                    bad_ohlc += 1
                    continue

        dups = len(rows) - len({r[0] for r in rows})
        out_of_order = sum(1 for k in range(1, len(rows)) if rows[k][0] < rows[k - 1][0])
        rows.sort(key=lambda x: x[0])

        closure_gaps = 0
        unexpected_gaps = 0
        unexpected_examples = []
        max_gap_min = 0.0
        for k in range(1, len(rows)):
            dt = rows[k][0] - rows[k - 1][0]
            max_gap_min = max(max_gap_min, dt / 60.0)
            if dt > step_sec * 1.1:
                if _is_expected_gold_closure(rows[k - 1][0], rows[k][0]):
                    closure_gaps += 1
                else:
                    unexpected_gaps += 1
                    if len(unexpected_examples) < 5:
                        unexpected_examples.append({
                            "from": rows[k - 1][5],
                            "to": rows[k][5],
                            "missing_bars": int(round(dt / step_sec)) - 1,
                        })

        span_hours = round((rows[-1][0] - rows[0][0]) / 3600.0, 2) if len(rows) >= 2 else 0.0
        avg_range = round(sum(r[2] - r[3] for r in rows) / max(1, len(rows)), 3)
        tf_reports[tf] = {
            "exists": True,
            "bars": len(rows),
            "oldest_utc": rows[0][5] if rows else None,
            "newest_utc": rows[-1][5] if rows else None,
            "span_hours": span_hours,
            "avg_bar_range_usd": avg_range,
            "duplicate_timestamps": dups,
            "out_of_order_rows": out_of_order,
            "bad_ohlc_rows": bad_ohlc,
            "expected_closure_gaps": closure_gaps,
            "unexpected_gaps": unexpected_gaps,
            "unexpected_gap_examples": unexpected_examples,
            "max_gap_min": round(max_gap_min, 2),
        }

    tick_count = 0
    if TICKS_JSONL.exists():
        with TICKS_JSONL.open("r", encoding="utf-8", errors="replace") as f:
            tick_count = sum(1 for _ in f)

    m1_bars = tf_reports.get("M1", {}).get("bars", 0)
    h4_bars = tf_reports.get("H4", {}).get("bars", 0)
    doc = {
        "audited_utc": datetime.now(timezone.utc).isoformat(),
        "provider": "biquote",
        "symbol": "XAUUSD",
        "instrument_substituted": False,
        "fabricated_candles": False,
        "timeframes": tf_reports,
        "tick_archive_jsonl_count": tick_count,
        "warmup_status": {
            "m1_bars": m1_bars,
            "m1_multi_month_feasible": m1_bars >= 20000,
            "h4_bars": h4_bars,
            "h4_ema200_ready": h4_bars >= 200,
            "h4_bars_remaining_for_200": max(0, 200 - h4_bars),
        },
    }
    p_out = LOGS_DIR / "data_archive_audit.json"
    p_out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def main():
    doc = audit_all_timeframes()
    print("WROTE: ai_lab/logs/data_archive_audit.json")
    for tf, r in doc["timeframes"].items():
        if r.get("exists"):
            print(f"  {tf:4s}: bars={r['bars']:4d} span={r['span_hours']:7.2f}h dups={r['duplicate_timestamps']} bad_ohlc={r['bad_ohlc_rows']} closures={r['expected_closure_gaps']} unexpected_gaps={r['unexpected_gaps']}")
    print("WARMUP_STATUS:", doc["warmup_status"])


if __name__ == "__main__":
    main()
