"""
Daily 10-Signal Research V3 (`ai_lab/research_10_signals_v3.py`):
Strictly non-overlapping walk-forward study (zero overlap & zero holdout tuning):
  - IS_TRAIN: 2025-05-01 .. 2026-02-05
  - OOS_WALK_1: 2026-02-06 .. 2026-08-01
  - OOS_WALK_2: 2026-08-02 .. 2026-11-15
  - STRICTLY_UNSEEN_HOLDOUT: 2026-11-16 .. 2026-12-01
Features:
- Independent per-strategy evaluation BEFORE portfolio combination.
- Parameter sensitivity grid on IS_TRAIN for V2_M5_DISP_CONT_STRUCTURAL.
- Transaction cost stress test (1.0x, 1.5x, 2.0x) on top candidates.
- Qualified-only portfolio exposure test (max_concurrent=1 vs 2) combining ONLY IS-qualified strategies (PF >= 1.05).
- Live Biquote M1 archive economic feasibility analysis.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, CSV_BIQUOTE_M1, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from metrics_engine import compute_track_metrics
from research_10_signals_daily import (
    _atr_array,
    _ema_array,
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    load_m5_csv,
)


def inspect_m1_archive() -> dict:
    if not CSV_BIQUOTE_M1.exists():
        return {"exists": False, "bars": 0}
    rows = []
    with CSV_BIQUOTE_M1.open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                ts = int(float(r.get("timestamp_sec") or 0))
                rows.append((ts, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])))
            except Exception:
                continue
    if not rows:
        return {"exists": True, "bars": 0}
    rows.sort(key=lambda x: x[0])
    span_h = round((rows[-1][0] - rows[0][0]) / 3600.0, 2)
    avg_rng = round(sum(x[2] - x[3] for x in rows) / len(rows), 3)
    return {
        "exists": True,
        "bars": len(rows),
        "oldest_utc": datetime.fromtimestamp(rows[0][0], tz=timezone.utc).isoformat(),
        "newest_utc": datetime.fromtimestamp(rows[-1][0], tz=timezone.utc).isoformat(),
        "span_hours": span_h,
        "avg_m1_range_usd": avg_rng,
        "typical_friction_vs_m1_range_pct": round((0.51 / max(0.2, avg_rng)) * 100.0, 1),
        "multi_month_backtest_feasible": False,
        "note": f"Genuine M1 depth is {len(rows)} bars ({span_h}h); friction consumes ~{round((0.51 / max(0.2, avg_rng))*100.0, 1)}% of avg 1-min bar range. Multi-month validation pending.",
    }


def _sim_limit_or_mkt(m5, start_bar: int, side: str, entry: float, sl: float, tp: float, order_type: str, limit_bars: int, cost_mult: float = 1.0):
    n = len(m5["close"])
    if start_bar >= n - 1:
        return None
    filled_idx = None
    act_entry = entry
    if order_type == "LIMIT":
        for k in range(start_bar, min(n, start_bar + max(1, limit_bars))):
            if m5["low"][k] <= entry <= m5["high"][k]:
                filled_idx = k
                break
        if filled_idx is None:
            return None
    else:
        filled_idx = start_bar
        act_entry = float(m5["open"][start_bar])
    risk = abs(act_entry - sl)
    if risk < 1.50:
        return None
    if (side == "BUY" and (act_entry <= sl or tp <= act_entry)) or (side == "SELL" and (act_entry >= sl or tp >= act_entry)):
        return None

    hr = datetime.fromtimestamp(m5["time"][filled_idx], tz=timezone.utc).hour
    base_cost = (0.30 if 7 <= hr <= 20 else 0.60) + 0.37  # Bid/Ask + slippage+comm ONCE
    cost_usd = base_cost * cost_mult
    cost_r = cost_usd / risk
    max_hold = min(n, filled_idx + 72)
    for k in range(filled_idx, max_hold):
        lo, hi = m5["low"][k], m5["high"][k]
        if side == "BUY":
            if lo <= sl:
                return round(-1.0 - cost_r, 4), k, "SL_HIT", cost_usd, cost_r
            if hi >= tp:
                return round(((tp - act_entry) / risk) - cost_r, 4), k, "TP_HIT", cost_usd, cost_r
        else:
            if hi >= sl:
                return round(-1.0 - cost_r, 4), k, "SL_HIT", cost_usd, cost_r
            if lo <= tp:
                return round(((act_entry - tp) / risk) - cost_r, 4), k, "TP_HIT", cost_usd, cost_r
    exit_c = m5["close"][max_hold - 1]
    raw_r = (exit_c - act_entry) / risk if side == "BUY" else (act_entry - exit_c) / risk
    return round(raw_r - cost_r, 4), max_hold - 1, "EXPIRED_CLOSED", cost_usd, cost_r


def run_strategies_on_window(m5, start_date: str, end_date: str, *, cost_mult: float = 1.0, body_atr: float = 0.25, retrace_pct: float = 0.40):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)
    m5_e20 = _ema_array(m5["close"], 20)
    m5_atr = _atr_array(m5["high"], m5["low"], m5["close"], 14)

    asian_bounds = defaultdict(lambda: [None, None])
    for i, ts in enumerate(m5["time"]):
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if 0 <= dt.hour <= 6:
            d = dt.date().isoformat()
            b = asian_bounds[d]
            b[0] = m5["high"][i] if b[0] is None else max(b[0], m5["high"][i])
            b[1] = m5["low"][i] if b[1] is None else min(b[1], m5["low"][i])

    sleeves = (
        "S1_M5_DISP_ACTIVE",
        "V2_M5_DISP_CONT_STRUCTURAL",
        "V3_EARLY_MOMENTUM_CONT",
        "V3_LIQUIDITY_SWEEP_REV",
        "V3_LONDON_OPEN_SESSION",
        "V3_NY_OPEN_SESSION",
        "V3_VOL_ADAPTIVE_ENTRY",
        "V3_BREAKOUT_RETEST_LIMIT",
    )
    cooldown = {s: -1 for s in sleeves}
    trades = {s: [] for s in sleeves}
    days_set = set()

    for i in range(250, len(m5["close"]) - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if d_str < start_date or d_str > end_date:
            continue
        days_set.add(d_str)
        hr = dt.hour
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue

        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
        atr5 = m5_atr[i]
        e20_5 = m5_e20[i]
        if atr5 is None or e20_5 is None or atr5 <= 0:
            continue

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
        rng = max(1e-6, h - l)
        body = abs(c - o)
        eff = body / rng

        cands = {}
        # 1. Frozen S1
        if 7 <= hr <= 20 and i >= cooldown["S1_M5_DISP_ACTIVE"]:
            m5_sl = {k: m5[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
            c1 = scap.detect_s1_m5_disp_candidate(m5_sl, rvol15, h1_tr, h4_tr, atr_1h)
            if c1:
                cands["S1_M5_DISP_ACTIVE"] = {"side": c1["side"], "entry": float(c1["entry"]), "sl": float(c1["sl"]), "tp": float(c1["tp2"]), "ot": "LIMIT", "lb": int(c1.get("limit_bars") or 4)}

        # 2. V2_M5_DISP_CONT_STRUCTURAL (parameterizable for IS-only sensitivity)
        if 7 <= hr <= 17 and i >= cooldown["V2_M5_DISP_CONT_STRUCTURAL"] and eff >= 0.60 and rvol15 >= 1.10:
            sw_lo = min(m5["low"][i - 6 : i + 1]) - 0.50
            sw_hi = max(m5["high"][i - 6 : i + 1]) + 0.50
            if h1_tr == "BULL" and c > o and body >= body_atr * atr_1h and c > max(m5["high"][i - 4 : i]):
                ent = round(c - retrace_pct * body, 2)
                risk = max(2.50, ent - sw_lo)
                if risk <= 0.90 * atr_1h:
                    cands["V2_M5_DISP_CONT_STRUCTURAL"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
            elif h1_tr == "BEAR" and c < o and body >= body_atr * atr_1h and c < min(m5["low"][i - 4 : i]):
                ent = round(c + retrace_pct * body, 2)
                risk = max(2.50, sw_hi - ent)
                if risk <= 0.90 * atr_1h:
                    cands["V2_M5_DISP_CONT_STRUCTURAL"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}

        # 3. V3_EARLY_MOMENTUM_CONT (2-bar expansion out of compression with limit pullback)
        if 7 <= hr <= 18 and i >= cooldown["V3_EARLY_MOMENTUM_CONT"] and eff >= 0.65 and rvol15 >= 1.20:
            if h1_tr == "BULL" and m5["close"][i - 1] > m5["open"][i - 1] and c > m5["high"][i - 1]:
                ent = round(c - 0.35 * body, 2)
                risk = min(0.80 * atr_1h, max(3.0, ent - min(m5["low"][i - 3 : i + 1]) + 0.4))
                cands["V3_EARLY_MOMENTUM_CONT"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h1_tr == "BEAR" and m5["close"][i - 1] < m5["open"][i - 1] and c < m5["low"][i - 1]:
                ent = round(c + 0.35 * body, 2)
                risk = min(0.80 * atr_1h, max(3.0, max(m5["high"][i - 3 : i + 1]) - ent + 0.4))
                cands["V3_EARLY_MOMENTUM_CONT"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 4. V3_LIQUIDITY_SWEEP_REV (active-session 16-bar swing sweep + strong close reclaim)
        if 8 <= hr <= 17 and i >= cooldown["V3_LIQUIDITY_SWEEP_REV"] and eff >= 0.58 and rvol15 >= 1.15:
            p_hi = max(m5["high"][i - 16 : i])
            p_lo = min(m5["low"][i - 16 : i])
            if l <= p_lo - 1.0 and c > p_lo and c > o:
                ent = round(c - 0.30 * body, 2)
                risk = max(2.8, ent - (l - 0.5))
                if risk <= 0.85 * atr_1h:
                    cands["V3_LIQUIDITY_SWEEP_REV"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h >= p_hi + 1.0 and c < p_hi and c < o:
                ent = round(c + 0.30 * body, 2)
                risk = max(2.8, (h + 0.5) - ent)
                if risk <= 0.85 * atr_1h:
                    cands["V3_LIQUIDITY_SWEEP_REV"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 5. V3_LONDON_OPEN_SESSION (07:00-10:30 UTC Asian box break limit retest)
        if 7 <= hr <= 10 and i >= cooldown["V3_LONDON_OPEN_SESSION"]:
            ahi, alo = asian_bounds.get(d_str, [None, None])
            if ahi and alo and (ahi - alo) >= 4.0 and eff >= 0.55:
                risk = min(0.80 * atr_1h, max(3.0, 1.4 * atr5))
                if h1_tr == "BULL" and c > ahi and m5["close"][i - 1] <= ahi:
                    ent = round(ahi + 0.25 * (c - ahi), 2)
                    cands["V3_LONDON_OPEN_SESSION"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
                elif h1_tr == "BEAR" and c < alo and m5["close"][i - 1] >= alo:
                    ent = round(alo - 0.25 * (alo - c), 2)
                    cands["V3_LONDON_OPEN_SESSION"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}

        # 6. V3_NY_OPEN_SESSION (13:00-16:30 UTC NY impulse limit pullback)
        if 13 <= hr <= 16 and i >= cooldown["V3_NY_OPEN_SESSION"] and adx_1h >= 20.0 and eff >= 0.58:
            risk = min(0.75 * atr_1h, max(2.8, 1.45 * atr5))
            if h1_tr == "BULL" and l <= e20_5 + 0.25 * atr5 and c > o and c > e20_5:
                ent = round(c - 0.30 * body, 2)
                cands["V3_NY_OPEN_SESSION"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h1_tr == "BEAR" and h >= e20_5 - 0.25 * atr5 and c < o and c < e20_5:
                ent = round(c + 0.30 * body, 2)
                cands["V3_NY_OPEN_SESSION"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 7. V3_VOL_ADAPTIVE_ENTRY (07-20 UTC ATR-scaled impulse + limit entry)
        if 7 <= hr <= 20 and i >= cooldown["V3_VOL_ADAPTIVE_ENTRY"] and eff >= 0.62 and rvol15 >= 1.15:
            risk = min(0.85 * atr_1h, max(3.0, 1.5 * atr5))
            if h1_tr == "BULL" and body >= 1.4 * atr5 and c > o:
                ent = round(c - 0.35 * body, 2)
                cands["V3_VOL_ADAPTIVE_ENTRY"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h1_tr == "BEAR" and body >= 1.4 * atr5 and c < o:
                ent = round(c + 0.35 * body, 2)
                cands["V3_VOL_ADAPTIVE_ENTRY"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 8. V3_BREAKOUT_RETEST_LIMIT
        if 7 <= hr <= 18 and i >= cooldown["V3_BREAKOUT_RETEST_LIMIT"]:
            bhi, blo = max(m5["high"][i - 8 : i]), min(m5["low"][i - 8 : i])
            if (bhi - blo) <= 0.60 * atr_1h and eff >= 0.60:
                risk = min(0.75 * atr_1h, max(2.8, (bhi - blo) + 0.5))
                if h1_tr == "BULL" and c > bhi and c > o:
                    ent = round(bhi + 0.15, 2)
                    cands["V3_BREAKOUT_RETEST_LIMIT"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
                elif h1_tr == "BEAR" and c < blo and c < o:
                    ent = round(blo - 0.15, 2)
                    cands["V3_BREAKOUT_RETEST_LIMIT"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}

        for s, cd_c in cands.items():
            sim = _sim_limit_or_mkt(m5, i + 1, cd_c["side"], cd_c["entry"], cd_c["sl"], cd_c["tp"], cd_c["ot"], cd_c["lb"], cost_mult=cost_mult)
            if sim is None:
                continue
            nr, exit_idx, st_lbl, c_usd, c_r = sim
            trades[s].append({
                "id": i,
                "bar_idx": i,
                "exit_idx": exit_idx,
                "created_utc": dt.isoformat(),
                "filled_utc": datetime.fromtimestamp(m5["time"][i + 1], tz=timezone.utc).isoformat(),
                "closed_utc": datetime.fromtimestamp(m5["time"][exit_idx], tz=timezone.utc).isoformat(),
                "status": st_lbl,
                "net_r": nr,
                "fill_price": cd_c["entry"],
                "strategy_id": s,
                "meta": {"cost_usd": c_usd, "cost_r": c_r},
            })
            cooldown[s] = exit_idx + 2

    ad = max(1, len(days_set))
    metrics = {}
    for s in sleeves:
        m = compute_track_metrics(trades[s])
        m["signals_per_active_day"] = round(m["closed_trades"] / ad, 2)
        metrics[s] = m
    return {"active_days": ad, "metrics": metrics, "raw_trades": trades}


def combine_qualified_portfolio(raw_by_sleeve: dict, qualified_names: list[str], active_days: int, *, max_concurrent: int = 1) -> dict:
    pool = []
    for s in qualified_names:
        pool.extend(raw_by_sleeve.get(s) or [])
    pool.sort(key=lambda x: (x["bar_idx"], x["strategy_id"]))
    accepted = []
    active_exits: list[int] = []
    for tr in pool:
        active_exits = [ex for ex in active_exits if ex > tr["bar_idx"]]
        if len(active_exits) >= max_concurrent:
            continue
        accepted.append(tr)
        active_exits.append(tr["exit_idx"])
    m = compute_track_metrics(accepted)
    m["signals_per_active_day"] = round(m["closed_trades"] / max(1, active_days), 2)
    return m


def main():
    m1_info = inspect_m1_archive()
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))

    print("Running Walk-Forward V3 (non-overlapping windows)...")
    w_is = run_strategies_on_window(m5_18m, "2025-05-01", "2026-02-05")
    w_o1 = run_strategies_on_window(m5_18m, "2026-02-06", "2026-08-01")
    w_o2 = run_strategies_on_window(m5_18m, "2026-08-02", "2026-11-15")
    w_un = run_strategies_on_window(m5_40d, "2026-11-16", "2026-12-01")

    # Identify IS-qualified strategies strictly from IS_TRAIN (PF >= 1.05 & net_r > 0) — ZERO holdout peeking!
    qualified_is = [
        s for s, m in w_is["metrics"].items()
        if (m.get("profit_factor") or 0.0) >= 1.05 and float(m.get("net_r") or 0.0) > 0.0
    ]

    # Portfolio exposure tests combining ONLY IS-qualified strategies
    portfolios = {}
    for wname, wobj in (("IS_TRAIN", w_is), ("OOS_WALK_1", w_o1), ("OOS_WALK_2", w_o2), ("STRICTLY_UNSEEN_HOLDOUT", w_un)):
        portfolios[wname] = {
            "qualified_max_conc_1": combine_qualified_portfolio(wobj["raw_trades"], qualified_is, wobj["active_days"], max_concurrent=1),
            "qualified_max_conc_2": combine_qualified_portfolio(wobj["raw_trades"], qualified_is, wobj["active_days"], max_concurrent=2),
        }

    # IS-only parameter sensitivity grid for V2_M5_DISP_CONT_STRUCTURAL
    sens_grid = []
    for b_atr in (0.20, 0.25, 0.30):
        for ret in (0.30, 0.40, 0.50):
            sr = run_strategies_on_window(m5_18m, "2025-05-01", "2026-02-05", body_atr=b_atr, retrace_pct=ret)
            m = sr["metrics"]["V2_M5_DISP_CONT_STRUCTURAL"]
            sens_grid.append({"body_atr": b_atr, "retrace": ret, "trades": m["closed_trades"], "pf": m["profit_factor"], "net_r": m["net_r"], "max_dd_r": m["max_dd_r"]})

    # Cost stress test (1.0x, 1.5x, 2.0x) on OOS_WALK_1 for IS-qualified sleeves
    cost_stress = {}
    for mult in (1.0, 1.5, 2.0):
        cs = run_strategies_on_window(m5_18m, "2026-02-06", "2026-08-01", cost_mult=mult)
        cost_stress[f"{mult}x_cost"] = {s: cs["metrics"][s] for s in qualified_is}

    doc = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "m1_archive_status": m1_info,
        "qualified_from_IS_TRAIN_only": qualified_is,
        "walk_forward": {
            "IS_TRAIN": {"active_days": w_is["active_days"], "metrics": w_is["metrics"]},
            "OOS_WALK_1": {"active_days": w_o1["active_days"], "metrics": w_o1["metrics"]},
            "OOS_WALK_2": {"active_days": w_o2["active_days"], "metrics": w_o2["metrics"]},
            "STRICTLY_UNSEEN_HOLDOUT": {"active_days": w_un["active_days"], "metrics": w_un["metrics"]},
        },
        "qualified_portfolios": portfolios,
        "v2_structural_IS_sensitivity_grid": sens_grid,
        "oos_walk1_cost_stress": cost_stress,
    }
    p = LOGS_DIR / "daily_10_signal_v3.json"
    p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", p)
    print("M1:", m1_info)
    print("IS_QUALIFIED:", qualified_is)
    print("PORTFOLIOS OOS_WALK_2 conc=2:", portfolios["OOS_WALK_2"]["qualified_max_conc_2"])
    print("PORTFOLIOS UNSEEN conc=2:", portfolios["STRICTLY_UNSEEN_HOLDOUT"]["qualified_max_conc_2"])


if __name__ == "__main__":
    main()
