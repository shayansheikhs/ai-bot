#!/usr/bin/env python3
"""
9-Agent Gate Calibration Backtest (30-Day Fresh Data: Nov 2 - Dec 2, 2026)
Tests 4 combinations of (VWAP_HARD_GATE, REQUIRE_KILLZONE):
  A (Baseline):       vwap_hard_gate=True,  require_killzone=True
  B (Unlock VWAP):    vwap_hard_gate=False, require_killzone=True
  C (Unlock Killzone):vwap_hard_gate=True,  require_killzone=False
  D (Unlock Both):    vwap_hard_gate=False, require_killzone=False
"""
import datetime
import json
import os
import sys
import tempfile
from bisect import bisect_right

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import gold_config as cfg
import gold_coordinator as coord
import replay_backtest as rb

RECENT_CSV = os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv")


def run_9agent_cfg(src, cal_path, start_ts, vwap_gate, kz_req):
    cfg.load_yaml_overrides()
    cfg.SIGNAL_DIAG_ENABLED = False
    cfg.USE_DB_STORE = False
    cfg.VWAP_HARD_GATE = vwap_gate
    cfg.REQUIRE_KILLZONE = kz_req

    m15 = src.sets["M15"]
    m5 = src.sets["M5"]
    trades = []
    busy_ts = 0

    for idx in range(len(m15["time"])):
        end_t = m15["end"][idx]
        if end_t < start_ts or end_t <= busy_ts:
            continue
        now_dt = datetime.datetime.fromtimestamp(end_t, tz=datetime.timezone.utc)
        if now_dt.weekday() == 5:  # Saturday fast-skip
            continue
        src.cursor = end_t
        for side in ("BUY", "SELL"):
            r = coord.audit_trade_setup(src, side, now=now_dt, ignore_time=False, calendar_path=cal_path)
            if r.get("approved"):
                a4 = r["agent_4"]
                i0 = bisect_right(m5["time"], end_t)
                sim = rb.simulate(m5, i0, side, a4["entry"], a4["sl"], a4["tp1"], a4["tp2"], a4["lot"])
                if sim:
                    trades.append(sim)
                    busy_ts = sim["exit_ts"]
                    break

    n = len(trades)
    if n == 0:
        return {"n": 0, "win_pct": 0.0, "pf": 0.0, "total_r": 0.0, "max_dd": 0.0}
    wins = sum(1 for t in trades if t["R"] > 0)
    gp = sum(t["R"] for t in trades if t["R"] > 0)
    gl = -sum(t["R"] for t in trades if t["R"] < 0)
    pf = round(gp / gl, 2) if gl > 0 else (99.0 if gp > 0 else 0.0)
    tot_r = round(sum(t["R"] for t in trades), 2)
    eq = peak = dd = 0.0
    for t in trades:
        eq += t["R"]
        if eq > peak:
            peak = eq
        if peak - eq > dd:
            dd = peak - eq
    return {
        "n": n,
        "win_pct": round(100.0 * wins / n, 1),
        "pf": pf,
        "total_r": tot_r,
        "max_dd": round(dd, 2),
    }


def main():
    src = rb.ReplaySource(RECENT_CSV)
    cal_file = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump({"last_verified": "2026-12-01", "events": []}, cal_file)
    cal_file.close()

    ts_20d = int(datetime.datetime(2026, 11, 12, 0, 0, tzinfo=datetime.timezone.utc).timestamp())

    configs = [
        ("A (Baseline)", True, True),
        ("B (Unlock VWAP)", False, True),
        ("C (Unlock Killzone)", True, False),
        ("D (Unlock Both)", False, False),
    ]

    print(f"=== 9-AGENT GATE CALIBRATION (20 Days: Nov 12 - Dec 2, 2026) ===", flush=True)
    print(f"{'Config':22s} | {'N':4s} {'Win%':6s} {'PF':6s} {'Total R':8s} {'MaxDD':6s}", flush=True)
    print("-" * 60, flush=True)
    try:
        for name, vg, kz in configs:
            m = run_9agent_cfg(src, cal_file.name, ts_20d, vg, kz)
            print(f"{name:22s} | {m['n']:4d} {m['win_pct']:5.1f}% {m['pf']:6.2f} {m['total_r']:+8.2f} {m['max_dd']:6.2f}", flush=True)
    finally:
        os.unlink(cal_file.name)


if __name__ == "__main__":
    main()
