"""v8.5 signal-level study: wide gates par har candidate setup + features + kai exit rules ka outcome.
Usage: python research/signal_study.py --csv duka.csv --from 2025-04-04 --to 2025-09-01 --out x.csv"""
import argparse, csv, os, sys, tempfile
from datetime import datetime, timezone
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import replay_backtest as rb
import gold_coordinator as coord
import gold_config as cfg

WIDE = {"RVOL_MIN": 0.0, "MSS_MAX_AGE_BARS": 8, "COUNTER_BIAS_MIN_CONFLUENCES": 0, "REQUIRE_MAJOR_LIQUIDITY": False,
        "DISCOUNT_MAX_PCT": 100.0, "PREMIUM_MIN_PCT": 0.0, "MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0,
        "ALLOW_MAJOR_REVERSALS": True, "ALLOW_ASIAN_REVERSALS": True}
ALT, AUD = {}, {}
_sim = rb.simulate


def _with(over, fn):
    sv = {k: getattr(cfg, k, None) for k in over}
    for k, v in over.items():
        setattr(cfg, k, v)
    try:
        return fn()
    finally:
        for k, v in sv.items():
            setattr(cfg, k, v)


def sim_wrap(m5, i0, side, entry, sl, tp1, tp2, lot, max_bars=288):
    base = _sim(m5, i0, side, entry, sl, tp1, tp2, 0.01, max_bars)
    R = abs(entry - sl); sg = 1 if side == "BUY" else -1
    t2r = entry + sg * 2 * R
    alt = {
        "R_nobe": _with({"AUTO_BREAKEVEN_ENABLED": False}, lambda: _sim(m5, i0, side, entry, sl, tp1, tp2, 0.01, max_bars)),
        "R_be15": _with({"AUTO_BREAKEVEN_R": 1.5}, lambda: _sim(m5, i0, side, entry, sl, tp1, tp2, 0.01, max_bars)),
        "R_partial": _sim(m5, i0, side, entry, sl, tp1, tp2, 0.02, max_bars),
        "R_tp1only": _with({"AUTO_BREAKEVEN_ENABLED": False, "TRAILING_STOP_ENABLED": False},
                           lambda: _sim(m5, i0, side, entry, sl, tp1, tp1, 0.01, max_bars)),
        "R_fixed2R": _with({"AUTO_BREAKEVEN_ENABLED": False, "TRAILING_STOP_ENABLED": False},
                           lambda: _sim(m5, i0, side, entry, sl, t2r, t2r, 0.01, max_bars)),
        "R_fixed1R": _with({"AUTO_BREAKEVEN_ENABLED": False, "TRAILING_STOP_ENABLED": False},
                           lambda: _sim(m5, i0, side, entry, sl, entry + sg * R, entry + sg * R, 0.01, max_bars)),
        "R_timestop4h": _sim(m5, i0, side, entry, sl, tp1, tp2, 0.01, 48),
    }
    ALT[(side, round(entry, 2), round(sl, 2))] = {k: (v or {}).get("R") for k, v in alt.items()}
    return base


_aud = coord.audit_trade_setup


def aud_wrap(source, side, *a, **k):
    r = _aud(source, side, *a, **k)
    if r.get("approved"):
        a3, a4 = r["agent_3"], r["agent_4"]
        AUD[(side, round(a4["entry"], 2), round(a4["sl"], 2))] = {
            "n_conf": len([1 for x in (a3.get("a_plus_confluences") or [])]) if isinstance(a3.get("a_plus_confluences"), list) else a3.get("a_plus_confluences"),
            "in_killzone": a3.get("in_killzone"), "bos": a3.get("bos_confirmed"), "ob": a3.get("ob_found"),
            "htf_fvg": (a3.get("htf_fvg") or {}).get("htf_fvg_found"), "rsi_div": a3.get("rsi_divergence"),
            "judas": (a3.get("judas_swing") or {}).get("judas_found") if isinstance(a3.get("judas_swing"), dict) else a3.get("judas_swing"),
            "smt": a3.get("smt_found"), "tp1_r": round(abs(a4["tp1"] - a4["entry"]) / max(1e-9, abs(a4["entry"] - a4["sl"])), 2),
            "order_type": a4.get("order_type"),
            "ema50_4h": a3.get("ema50_4h"), "ema200_4h": a3.get("ema200_4h"), "last_close": a3.get("last_close_15m"),
        }
    return r


rb.simulate = sim_wrap
coord.audit_trade_setup = aud_wrap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv"); ap.add_argument("--from"); ap.add_argument("--to"); ap.add_argument("--out")
    a = ap.parse_args()
    coord.JOURNAL = os.path.join(tempfile.mkdtemp(), "none.csv")
    os.environ["ACCOUNT_BALANCE"] = "100000"  # margin gate study mein na roke (R-based)
    src = rb.ReplaySource(a.csv)
    m15 = src.sets["M15"]
    s = max(m15["end"][300], int(datetime.fromisoformat(getattr(a, "from")).replace(tzinfo=timezone.utc).timestamp())) // 900 * 900
    e = min(m15["end"][-1], int(datetime.fromisoformat(a.to).replace(tzinfo=timezone.utc).timestamp()))
    trades, blk, *_ = rb.run_profile(src, "wide", WIDE, s, e, 900, lambda x: print(x, file=sys.stderr, flush=True))
    rows = []
    for t in trades:
        k = (t["side"], round(t["entry"], 2), round(t["sl"], 2))
        rows.append({**t, **AUD.get(k, {}), **ALT.get(k, {})})
    if rows:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    print("rows", len(rows)); [print("BLK", c, sd, rs) for (sd, rs), c in blk.most_common(25)]


if __name__ == "__main__":
    main()
