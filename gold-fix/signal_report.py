#!/usr/bin/env python3
"""
Signal Diagnostics Report (Roman Urdu / English)
Usage:  python signal_report.py                 (logs/signal_diagnostics.csv)
        python signal_report.py --file path.csv --days 30
"""
import argparse
import csv
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import signal_diagnostics as diag


def load(path):
    rows = []
    for p in [path + ".1", path] if os.path.exists(path + ".1") else [path]:
        try:
            with open(p, encoding="utf-8") as f:
                rows += list(csv.DictReader(f))
        except FileNotFoundError:
            pass
    return rows


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def merge(rows, days=None):
    """Har signal_id ki ek record: aakhri SIGNAL state (APPROVED > BLOCKED > WAIT), execution, outcome."""
    cut = datetime.now(timezone.utc) - timedelta(days=days) if days else None
    rank = {"APPROVED": 3, "BLOCKED": 2, "WAIT": 1}
    sig = {}
    for r in rows:
        sid = r.get("signal_id")
        if not sid:
            continue
        if cut:
            try:
                if datetime.strptime(r["logged_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) < cut:
                    continue
            except Exception:
                pass
        rec = sig.setdefault(sid, {"signal": None, "exec": None, "outcome": None})
        ev = r.get("event")
        if ev == "SIGNAL":
            if rec["signal"] is None or rank.get(r.get("state"), 0) >= rank.get(rec["signal"].get("state"), 0):
                rec["signal"] = r
        elif ev == "EXECUTION":
            if rec["exec"] is None or r.get("state") == "EXECUTED":
                rec["exec"] = r
        elif ev == "OUTCOME":
            rec["outcome"] = r
    return {k: v for k, v in sig.items() if v["signal"]}


def bucket_staleness(m):
    m = _f(m)
    if m is None:
        return "n/a"
    return "<30m" if m < 30 else "30-60m" if m < 60 else "1-2h" if m < 120 else "2-4h" if m < 240 else ">4h"


def bucket_slatr(x):
    x = _f(x)
    if x is None:
        return "n/a"
    return "<0.5" if x < 0.5 else "0.5-1.0" if x < 1.0 else "1.0-1.5" if x < 1.5 else ">=1.5"


def stats(items):
    res = [i["outcome"] for i in items if i["outcome"] and i["outcome"].get("result") in ("SL", "TP1", "TIMEOUT")]
    n = len(res)
    if not n:
        return f"n={len(items):3d} (outcome abhi nahi)"
    sl = sum(r["result"] == "SL" for r in res)
    win = sum((_f(r.get("r_mult")) or 0) > 0 for r in res)
    R = sum(_f(r.get("r_mult")) or 0 for r in res)
    tas = sum(r.get("tp_after_sl") == "True" for r in res if r["result"] == "SL")
    return (f"n={len(items):3d} closed={n:3d} WIN={win / n:5.1%} SL={sl / n:5.1%} totR={R:+6.2f} "
            f"avgR={R / n:+.2f} | SL ke baad TP gaya: {tas}/{sl}")


def report(path=None, days=None, out=print):
    path = path or diag.paths()[0]
    recs = merge(load(path), days)
    if not recs:
        out(f"Koi signal diagnostics nahi mila ({path}). Desk chalne dein, phir dobara chalayein.")
        return {}
    allr = list(recs.values())
    taken = [r for r in allr if r["exec"] and r["exec"].get("state") == "EXECUTED"]
    approved = [r for r in allr if r["signal"].get("state") == "APPROVED"]
    blocked = [r for r in allr if r["signal"].get("state") != "APPROVED"]
    out("=" * 78)
    out(f" SIGNAL DIAGNOSTICS REPORT  ({path})")
    out("=" * 78)
    out(f"Total signals (setups): {len(allr)} | Approved: {len(approved)} | Executed: {len(taken)} | "
        f"Blocked/Wait: {len(blocked)}")
    out(f"\nApproved (sab)        : {stats(approved)}")
    out(f"Executed (asli trade) : {stats(taken)}")
    out(f"Blocked/Wait VIRTUAL  : {stats(blocked)}   <- agar yeh behtar ho to filter ghalat block kar raha hai")

    groups = {
        "Session": lambda s: s.get("session") or "n/a",
        "Direction / Side": lambda s: s.get("side"),
        "4H trend aligned (HTF)": lambda s: s.get("htf_aligned") or "n/a",
        "D1 bias aligned": lambda s: s.get("d1_aligned") or "n/a",
        "Staleness (sweep se signal tak)": lambda s: bucket_staleness(s.get("sweep_age_min")),
        "SL / ATR(H1)": lambda s: bucket_slatr(s.get("sl_atr_h1")),
        "Day of week": lambda s: s.get("dow"),
        "Plan type": lambda s: s.get("plan_type") or "n/a",
    }
    out("\n(Neeche ke saare groups sirf APPROVED signals ke hain)")
    summary = {}
    for title, fn in groups.items():
        out(f"\n-- {title} --")
        g = defaultdict(list)
        for r in approved:
            g[str(fn(r["signal"]))].append(r)
        for k in sorted(g):
            line = stats(g[k])
            summary[(title, k)] = line
            out(f"   {k:12s} {line}")

    out("\n-- Top recurring issues (block/wait reasons) --")
    c = Counter()
    for r in blocked:
        for part in (r["signal"].get("blocked_reasons") or "").split("; "):
            if part.strip():
                c[diag.norm_reason(part)] += 1
    for reason, n in c.most_common(10):
        out(f"   {n:4d}x  {reason}")

    out("\n-- Approved signals ke warning signs --")
    warn = Counter()
    for r in approved:
        s = r["signal"]
        if s.get("htf_aligned") == "False":
            warn["4H trend ke khilaf (counter-trend)"] += 1
        if s.get("d1_aligned") == "False":
            warn["D1 bias ke khilaf"] += 1
        if (_f(s.get("sweep_age_min")) or 0) >= 60:
            warn["Stale: sweep ko 60+ min ho chuke"] += 1
        if (_f(s.get("sl_atr_h1")) or 9) < 0.5:
            warn["SL < 0.5x ATR(H1) - noise mein"] += 1
        if s.get("in_killzone") == "False":
            warn["Killzone ke bahar"] += 1
        if s.get("offset_known") == "False":
            warn["Broker offset maloom nahi tha"] += 1
        if s.get("lessons_warn"):
            warn["Lessons guard warning thi"] += 1
        o = r["outcome"]
        if o and o.get("result") == "SL" and o.get("tp_after_sl") == "True":
            warn["SL hit, phir price TP tak gayi (SL tight/early entry)"] += 1
        if o and o.get("result") == "SL" and (_f(o.get("minutes_to_exit")) or 999) <= 15:
            warn["SL 15 min ke andar (bura timing / spread)"] += 1
    for k, n in warn.most_common():
        out(f"   {n:4d}x  {k}")
    slips = [_f(r["exec"].get("slippage")) for r in taken if _f(r["exec"].get("slippage")) is not None]
    if slips:
        out(f"\nAvg slippage (executed): {sum(slips) / len(slips):+.2f} USD (+ = bura fill), n={len(slips)}")
    out("\nNote: outcome price-based hai (M5 candles, same candle SL pehle). Kam signals par nateeje pakke nahi.")
    return {"total": len(allr), "approved": len(approved), "executed": len(taken), "blocked": len(blocked),
            "issues": c, "warnings": warn, "groups": summary}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None)
    ap.add_argument("--days", type=int, default=None)
    a = ap.parse_args()
    report(a.file, a.days)
