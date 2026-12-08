"""
Expired Unfilled Entry Forensic & 5-Method Entry Optimization (`ai_lab/entry_optimization_study.py`).
Part A: Detailed forensic of the 2 live expired S1 BUY signals from fwd_20261203_233538_40c8b9.json on Biquote M1 bars.
Part B: Out-of-sample walk-forward comparison of 5 entry methods on identical S1_M5_DISP_ACTIVE triggers across:
  - IS_TRAIN (2025-05-01..2026-02-05)
  - OOS_WALK_1 (2026-02-06..2026-08-01)
  - OOS_WALK_2 (2026-08-02..2026-11-15)
  - STRICTLY_UNSEEN_HOLDOUT (2026-11-16..2026-12-01)
  - PROSPECTIVE_BIQUOTE_M5 (2026-12-02..2026-12-04)
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from metrics_engine import compute_track_metrics
from research_10_signals_daily import _ema_array, _precompute_h1_context, _precompute_h4_context, _resample_causal, load_m5_csv

ARCHIVE_DIR = GOLD_FIX_DIR / "data" / "biquote_archive"
ORIG_FWD_JSON = GOLD_FIX_DIR / "logs" / "forward_tests" / "fwd_20261203_233538_40c8b9.json"


def _load_archive_m1() -> list[dict]:
    rows = []
    with (ARCHIVE_DIR / "xauusd_m1.csv").open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                rows.append({"time_utc": r["time_utc"], "ts": int(float(r["timestamp_sec"])), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "vol": float(r.get("tick_volume") or 0.0)})
            except Exception:
                continue
    rows.sort(key=lambda x: x["ts"])
    return rows


def _load_archive_m5_dict():
    rows = []
    with (ARCHIVE_DIR / "xauusd_m5.csv").open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((int(float(r["timestamp_sec"])), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r.get("tick_volume") or 0.0)))
            except Exception:
                continue
    rows.sort(key=lambda x: x[0])
    return {"time": [x[0] for x in rows], "open": [x[1] for x in rows], "high": [x[2] for x in rows], "low": [x[3] for x in rows], "close": [x[4] for x in rows], "vol": [x[5] for x in rows]}


def inspect_live_expired_signals() -> list[dict]:
    fwd = json.loads(ORIG_FWD_JSON.read_text(encoding="utf-8"))
    m1 = _load_archive_m1()
    scans = fwd.get("scan_records") or []
    results = []
    for sig in (fwd.get("signals") or []):
        sig_ts = int(datetime.fromisoformat(sig["ts_utc"].replace("Z", "+00:00")).timestamp())
        exp_ts = sig_ts + int(sig.get("expiry_min") or 20) * 60
        spread = float(sig.get("spread_at_signal") or 0.14)
        # Find nearest scan quote around signal emission
        near_q = min(scans, key=lambda r: abs(int(datetime.fromisoformat(r["ts_utc"].replace("Z", "+00:00")).timestamp()) - sig_ts), default=None)
        ask_at_sig = float(near_q["ask"]) if near_q and near_q.get("ask") else None
        bid_at_sig = float(near_q["bid"]) if near_q and near_q.get("bid") else None

        in_win = [r for r in m1 if sig_ts <= r["ts"] <= exp_ts]
        post_win = [r for r in m1 if r["ts"] > exp_ts]
        min_ask_win = min((r["low"] + spread for r in in_win), default=None)
        max_bid_win = max((r["high"] for r in in_win), default=None)
        min_ask_post = min((r["low"] + spread for r in post_win), default=None)
        max_bid_post = max((r["high"] for r in post_win), default=None)

        entry = float(sig["entry"])
        sl = float(sig["sl"])
        tp1 = float(sig["tp1"])
        tp2 = float(sig["tp2"])
        tp1_hit_unfilled = bool(max((max_bid_win or 0.0), (max_bid_post or 0.0)) >= tp1)
        tp2_hit_unfilled = bool(max((max_bid_win or 0.0), (max_bid_post or 0.0)) >= tp2)
        post_fill_time = next((r["time_utc"] for r in post_win if (r["low"] + spread) <= entry), None)

        results.append({
            "signal_id": sig["signal_id"],
            "ts_utc": sig["ts_utc"],
            "closed_utc": sig.get("closed_utc"),
            "status": sig["status"],
            "entry_limit": entry,
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "bid_at_signal": bid_at_sig,
            "ask_at_signal": ask_at_sig,
            "entry_distance_below_ask": round(ask_at_sig - entry, 3) if ask_at_sig else None,
            "min_ask_during_20m_expiry": round(min_ask_win, 3) if min_ask_win else None,
            "miss_gap_to_limit_usd": round(min_ask_win - entry, 3) if min_ask_win else None,
            "max_bid_during_20m_expiry": round(max_bid_win, 3) if max_bid_win else None,
            "post_expiry_touched_entry_at": post_fill_time,
            "min_ask_post_expiry": round(min_ask_post, 3) if min_ask_post else None,
            "max_bid_post_expiry": round(max_bid_post, 3) if max_bid_post else None,
            "would_have_hit_sl_before_tp1": bool(min((r["low"] for r in (in_win + post_win)), default=9999.0) <= sl),
            "tp1_reached_after_signal": tp1_hit_unfilled,
            "tp2_reached_after_signal": tp2_hit_unfilled,
        })
    return results


def _sim_entry_method(m5, idx: int, cand: dict, atr_1h: float, method: str, m5_ema20: float | None):
    n = len(m5["close"])
    if idx + 1 >= n - 1:
        return None
    side = cand["side"]
    sl = float(cand["sl"])
    tp = float(cand["tp2"])
    b_hi, b_lo, b_op, b_cl = float(m5["high"][idx]), float(m5["low"][idx]), float(m5["open"][idx]), float(m5["close"][idx])
    rng = max(0.5, b_hi - b_lo)
    body = abs(b_cl - b_op)

    filled_idx = None
    act_entry = float(cand["entry"])
    expiry = 4
    order_kind = "LIMIT"

    if method == "E1_EXISTING_LIMIT_50PCT":
        act_entry = float(cand["entry"])
        expiry = 4
    elif method == "E2_CONFIRMED_MARKET":
        order_kind = "MARKET"
        act_entry = float(m5["open"][idx + 1])
        filled_idx = idx + 1
    elif method == "E3_BREAKOUT_CONTINUATION":
        order_kind = "STOP"
        act_entry = round((b_hi + 0.20) if side == "BUY" else (b_lo - 0.20), 2)
        expiry = 4
    elif method == "E4_VOL_ADJUSTED_RETEST":
        retrace = 0.25 if (body / max(5.0, atr_1h)) >= 0.35 else 0.50
        act_entry = round((b_hi - retrace * rng) if side == "BUY" else (b_lo + retrace * rng), 2)
        expiry = 6
    elif method == "E5_STRUCTURAL_PULLBACK":
        prior_hi = max(float(x) for x in m5["high"][max(0, idx - 6) : idx])
        prior_lo = min(float(x) for x in m5["low"][max(0, idx - 6) : idx])
        lvl = prior_hi if side == "BUY" else prior_lo
        if m5_ema20 is not None:
            lvl = max(lvl, m5_ema20) if side == "BUY" else min(lvl, m5_ema20)
        # Ensure limit sits strictly on favorable retest side of close
        act_entry = round(min(b_cl - 0.10, max(sl + 1.50, lvl)) if side == "BUY" else max(b_cl + 0.10, min(sl - 1.50, lvl)), 2)
        expiry = 6

    if order_kind != "MARKET":
        for k in range(idx + 1, min(n, idx + 1 + expiry)):
            lo, hi = m5["low"][k], m5["high"][k]
            if (side == "BUY" and lo <= sl) or (side == "SELL" and hi >= sl):
                return {"filled": False, "outcome": "INVALIDATED"}
            if order_kind == "LIMIT":
                if lo <= act_entry <= hi:
                    filled_idx = k
                    break
            else:  # STOP breakout
                if (side == "BUY" and hi >= act_entry) or (side == "SELL" and lo <= act_entry):
                    filled_idx = k
                    break
        if filled_idx is None:
            return {"filled": False, "outcome": "EXPIRED"}

    risk = abs(act_entry - sl)
    if risk < 1.50 or (side == "BUY" and (act_entry <= sl or tp <= act_entry)) or (side == "SELL" and (act_entry >= sl or tp >= act_entry)):
        return None

    hr = datetime.fromtimestamp(m5["time"][filled_idx], tz=timezone.utc).hour
    cost_usd = (0.30 if 7 <= hr <= 20 else 0.60) + 0.37
    cost_r = cost_usd / risk
    max_hold = min(n, filled_idx + 72)
    for k in range(filled_idx, max_hold):
        lo, hi = m5["low"][k], m5["high"][k]
        if side == "BUY":
            if lo <= sl:
                return {"filled": True, "outcome": "SL_HIT", "net_r": round(-1.0 - cost_r, 4), "exit_idx": k, "fill_idx": filled_idx, "fast_sl": (k - filled_idx) <= 2, "cost_usd": cost_usd, "cost_r": cost_r, "entry": act_entry}
            if hi >= tp:
                return {"filled": True, "outcome": "TP_HIT", "net_r": round(((tp - act_entry) / risk) - cost_r, 4), "exit_idx": k, "fill_idx": filled_idx, "fast_sl": False, "cost_usd": cost_usd, "cost_r": cost_r, "entry": act_entry}
        else:
            if hi >= sl:
                return {"filled": True, "outcome": "SL_HIT", "net_r": round(-1.0 - cost_r, 4), "exit_idx": k, "fill_idx": filled_idx, "fast_sl": (k - filled_idx) <= 2, "cost_usd": cost_usd, "cost_r": cost_r, "entry": act_entry}
            if lo <= tp:
                return {"filled": True, "outcome": "TP_HIT", "net_r": round(((act_entry - tp) / risk) - cost_r, 4), "exit_idx": k, "fill_idx": filled_idx, "fast_sl": False, "cost_usd": cost_usd, "cost_r": cost_r, "entry": act_entry}
    exit_c = m5["close"][max_hold - 1]
    raw_r = (exit_c - act_entry) / risk if side == "BUY" else (act_entry - exit_c) / risk
    return {"filled": True, "outcome": "EXPIRED_CLOSED", "net_r": round(raw_r - cost_r, 4), "exit_idx": max_hold - 1, "fill_idx": filled_idx, "fast_sl": False, "cost_usd": cost_usd, "cost_r": cost_r, "entry": act_entry}


def run_5_methods_on_dataset(m5, cache, start_date: str, end_date: str):
    m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h4_tr_arr, m5_e20 = cache
    methods = ("E1_EXISTING_LIMIT_50PCT", "E2_CONFIRMED_MARKET", "E3_BREAKOUT_CONTINUATION", "E4_VOL_ADJUSTED_RETEST", "E5_STRUCTURAL_PULLBACK")
    signals_total = 0
    stats = {m: {"trades": [], "expired": 0, "invalidated": 0, "fast_sl": 0, "cd": -1} for m in methods}
    days_set = set()

    min_h1 = 20 if len(h1["close"]) < 80 else 55
    for i in range(max(20, min(250, len(m5["close"]) // 4)), len(m5["close"]) - 8):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if d_str < start_date or d_str > end_date:
            continue
        days_set.add(d_str)
        if not (7 <= dt.hour <= 20):
            continue
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < min_h1 or c_m15 < 20:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1] or "NEUTRAL"
        atr_1h = float(h1_atr_arr[c_h1 - 1] or 15.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0
        m5_slice = {k: m5[k][max(0, i - 15) : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
        if not cand:
            continue
        signals_total += 1
        for m in methods:
            if i < stats[m]["cd"]:
                continue
            res = _sim_entry_method(m5, i, cand, atr_1h, m, m5_e20[i])
            if res is None:
                continue
            if not res["filled"]:
                if res["outcome"] == "EXPIRED":
                    stats[m]["expired"] += 1
                else:
                    stats[m]["invalidated"] += 1
                continue
            if res["fast_sl"]:
                stats[m]["fast_sl"] += 1
            stats[m]["cd"] = res["exit_idx"] + 2
            stats[m]["trades"].append({
                "id": i,
                "created_utc": dt.isoformat(),
                "closed_utc": datetime.fromtimestamp(m5["time"][res["exit_idx"]], tz=timezone.utc).isoformat(),
                "exit_idx": res["exit_idx"],
                "status": res["outcome"],
                "net_r": res["net_r"],
                "fill_price": res["entry"],
                "meta": {"cost_usd": res["cost_usd"], "cost_r": res["cost_r"]},
            })

    out = {"active_days": len(days_set), "raw_triggers": signals_total, "methods": {}}
    for m in methods:
        st = stats[m]
        cm = compute_track_metrics(st["trades"])
        attempts = cm["closed_trades"] + st["expired"] + st["invalidated"]
        cm["expired_count"] = st["expired"]
        cm["invalidated_count"] = st["invalidated"]
        cm["attempts"] = attempts
        cm["fill_rate_pct"] = round((cm["closed_trades"] / max(1, attempts)) * 100.0, 2)
        cm["fast_sl_false_entry_pct"] = round((st["fast_sl"] / max(1, cm["closed_trades"])) * 100.0, 2)
        out["methods"][m] = cm
    return out


def _build_cache(m5):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, _ = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)
    m5_e20 = _ema_array(m5["close"], 20)
    return (m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h4_tr_arr, m5_e20)


def main():
    live_expired = inspect_live_expired_signals()
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))
    m5_bq = _load_archive_m5_dict()

    c_18m = _build_cache(m5_18m)
    c_40d = _build_cache(m5_40d)
    c_bq = _build_cache(m5_bq)

    windows = {
        "IS_TRAIN_2025_05_to_2026_02_05": run_5_methods_on_dataset(m5_18m, c_18m, "2025-05-01", "2026-02-05"),
        "OOS_WALK_1_2026_02_to_2026_08_01": run_5_methods_on_dataset(m5_18m, c_18m, "2026-02-06", "2026-08-01"),
        "OOS_WALK_2_2026_08_to_2026_11_15": run_5_methods_on_dataset(m5_18m, c_18m, "2026-08-02", "2026-11-15"),
        "STRICTLY_UNSEEN_HOLDOUT_2026_11_16_to_12_01": run_5_methods_on_dataset(m5_40d, c_40d, "2026-11-16", "2026-12-01"),
        "PROSPECTIVE_BIQUOTE_M5_2026_12_02_to_12_04": run_5_methods_on_dataset(m5_bq, c_bq, "2026-12-02", "2026-12-10"),
    }

    doc = {"generated_utc": datetime.now(timezone.utc).isoformat(), "live_expired_forensic": live_expired, "walk_forward_5_methods": windows}
    out_p = LOGS_DIR / "entry_optimization_study.json"
    out_p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", out_p)
    print("LIVE_EXPIRED:", json.dumps(live_expired, indent=2))
    for wname, w in windows.items():
        print(f"=== {wname} (days={w['active_days']}, triggers={w['raw_triggers']}) ===")
        for mn, mm in w["methods"].items():
            print(f"  {mn:26s}: N={mm['closed_trades']:3d}/{mm['attempts']:3d} Fill={mm['fill_rate_pct']:5.1f}% FastSL={mm['fast_sl_false_entry_pct']:4.1f}% WR={str(mm['win_rate_pct']):>5s}% PF={str(mm['profit_factor']):>5s} Exp={str(mm['expectancy_r']):>6s} Net={mm['net_r']:+7.2f}R DD={mm['max_dd_r']:5.2f}R")


if __name__ == "__main__":
    main()
