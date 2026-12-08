"""
Deep Quantitative Investigation of V2_M5_DISP_CONT_STRUCTURAL (`ai_lab/research_v2_structural_deep.py`).
Evaluates regime dependence (ADX/ATR/H4-alignment), session breakdown, 27-cell IS parameter stability grid,
entry MFE/MAE & SL-distance quality, transaction cost sensitivity (1.0x..2.5x), OOS_WALK_2 monthly flattening root cause,
correlation with frozen S1_M5_DISP_ACTIVE, portfolio exposure (conc=1 vs conc=2), and prospective Biquote performance.
Also exports `detect_v2_structural_candidate(...)` for Track E live shadow paper trading.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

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
from research_10_signals_v3 import _sim_limit_or_mkt, combine_qualified_portfolio

ARCHIVE_DIR = GOLD_FIX_DIR / "data" / "biquote_archive"


def detect_v2_structural_candidate(
    m5_slice: dict,
    rvol15: float,
    h1_tr: str,
    atr_1h: float,
    *,
    hour_utc: int | None = None,
    body_atr: float = 0.25,
    retrace_pct: float = 0.40,
    rr_target: float = 2.0,
) -> dict | None:
    """Clean, causal V2_M5_DISP_CONT_STRUCTURAL candidate detector for offline & Track E live shadow trading."""
    if not m5_slice or len(m5_slice.get("close") or []) < 8:
        return None
    ts_last = int(m5_slice["time"][-1])
    hr = int(hour_utc) if hour_utc is not None else datetime.fromtimestamp(ts_last, tz=timezone.utc).hour
    if not (7 <= hr <= 17):
        return None
    o = float(m5_slice["open"][-1])
    h = float(m5_slice["high"][-1])
    l = float(m5_slice["low"][-1])
    c = float(m5_slice["close"][-1])
    rng = max(1e-6, h - l)
    body = abs(c - o)
    eff = body / rng
    if eff < 0.60 or float(rvol15) < 1.10:
        return None

    atr_v = max(5.0, float(atr_1h or 15.0))
    sw_lo = min(float(x) for x in m5_slice["low"][-7:]) - 0.50
    sw_hi = max(float(x) for x in m5_slice["high"][-7:]) + 0.50
    prev4_hi = max(float(x) for x in m5_slice["high"][-5:-1])
    prev4_lo = min(float(x) for x in m5_slice["low"][-5:-1])

    if h1_tr == "BULL" and c > o and body >= body_atr * atr_v and c > prev4_hi:
        ent = round(c - retrace_pct * body, 2)
        risk = max(2.50, ent - sw_lo)
        if risk <= 0.90 * atr_v:
            return {
                "strategy_id": "V2_M5_DISP_CONT_STRUCTURAL",
                "side": "BUY",
                "entry": ent,
                "sl": round(ent - risk, 2),
                "tp1": round(ent + 1.5 * risk, 2),
                "tp2": round(ent + rr_target * risk, 2),
                "limit_bars": 4,
                "rvol15": round(float(rvol15), 3),
                "eff5": round(eff, 3),
                "body5": round(body, 3),
                "bar_time": ts_last,
            }
    elif h1_tr == "BEAR" and c < o and body >= body_atr * atr_v and c < prev4_lo:
        ent = round(c + retrace_pct * body, 2)
        risk = max(2.50, sw_hi - ent)
        if risk <= 0.90 * atr_v:
            return {
                "strategy_id": "V2_M5_DISP_CONT_STRUCTURAL",
                "side": "SELL",
                "entry": ent,
                "sl": round(ent + risk, 2),
                "tp1": round(ent - 1.5 * risk, 2),
                "tp2": round(ent - rr_target * risk, 2),
                "limit_bars": 4,
                "rvol15": round(float(rvol15), 3),
                "eff5": round(eff, 3),
                "body5": round(body, 3),
                "bar_time": ts_last,
            }
    return None


def _sim_with_excursions(m5, start_bar: int, side: str, entry: float, sl: float, tp: float, limit_bars: int, cost_mult: float = 1.0):
    sim = _sim_limit_or_mkt(m5, start_bar, side, entry, sl, tp, "LIMIT", limit_bars, cost_mult=cost_mult)
    if sim is None:
        return None
    nr, exit_idx, st_lbl, c_usd, c_r = sim
    # Find fill bar + MFE/MAE
    fill_idx = start_bar
    for k in range(start_bar, min(len(m5["close"]), start_bar + max(1, limit_bars))):
        if m5["low"][k] <= entry <= m5["high"][k]:
            fill_idx = k
            break
    risk = max(0.5, abs(entry - sl))
    mfe, mae = 0.0, 0.0
    for k in range(fill_idx, exit_idx + 1):
        fav = ((m5["high"][k] - entry) / risk) if side == "BUY" else ((entry - m5["low"][k]) / risk)
        adv = ((entry - m5["low"][k]) / risk) if side == "BUY" else ((m5["high"][k] - entry) / risk)
        mfe = max(mfe, fav)
        mae = max(mae, adv)
    return {
        "net_r": nr,
        "exit_idx": exit_idx,
        "fill_idx": fill_idx,
        "hold_bars": exit_idx - fill_idx + 1,
        "early_sl": (st_lbl == "SL_HIT" and (exit_idx - fill_idx) <= 3),
        "status": st_lbl,
        "cost_usd": c_usd,
        "cost_r": c_r,
        "risk_usd": round(risk, 2),
        "mfe_r": round(mfe, 2),
        "mae_r": round(mae, 2),
    }


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 5:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    denx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    deny = math.sqrt(sum((y - my) ** 2 for y in ys))
    if denx <= 1e-9 or deny <= 1e-9:
        return 0.0
    return round(num / (denx * deny), 4)


def run_v2_window(m5, cache, start_date: str, end_date: str, *, body_atr=0.25, retrace_pct=0.40, rr_target=2.0, cost_mult=1.0, collect_s1=False):
    m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h1_adx_arr, h4_tr_arr = cache
    cd_v2, cd_s1 = -1, -1
    v2_trades, s1_trades = [], []
    days_set = set()
    min_h1 = 50 if len(h1["close"]) < 70 else 55
    start_i = min(250, max(20, len(m5["close"]) // 8))

    for i in range(start_i, len(m5["close"]) - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if d_str < start_date or d_str > end_date:
            continue
        days_set.add(d_str)
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < min_h1 or c_m15 < 20:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1] or "NEUTRAL"
        atr_1h = float(h1_atr_arr[c_h1 - 1] or 15.0)
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0
        m5_sl = {k: m5[k][max(0, i - 15) : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}

        if collect_s1 and 7 <= dt.hour <= 20 and i >= cd_s1:
            c1 = scap.detect_s1_m5_disp_candidate(m5_sl, rvol15, h1_tr, h4_tr, atr_1h)
            if c1:
                s1 = _sim_with_excursions(m5, i + 1, c1["side"], float(c1["entry"]), float(c1["sl"]), float(c1["tp2"]), int(c1.get("limit_bars") or 4), cost_mult=cost_mult)
                if s1:
                    s1_trades.append({"id": i, "bar_idx": i, "exit_idx": s1["exit_idx"], "date": d_str, "month": d_str[:7], "created_utc": dt.isoformat(), "closed_utc": datetime.fromtimestamp(m5["time"][s1["exit_idx"]], tz=timezone.utc).isoformat(), "status": s1["status"], "net_r": s1["net_r"], "fill_price": float(c1["entry"]), "strategy_id": "S1_M5_DISP_ACTIVE", "meta": {"cost_usd": s1["cost_usd"], "cost_r": s1["cost_r"]}})
                    cd_s1 = s1["exit_idx"] + 2

        if i >= cd_v2:
            c2 = detect_v2_structural_candidate(m5_sl, rvol15, h1_tr, atr_1h, hour_utc=dt.hour, body_atr=body_atr, retrace_pct=retrace_pct, rr_target=rr_target)
            if c2:
                s2 = _sim_with_excursions(m5, i + 1, c2["side"], float(c2["entry"]), float(c2["sl"]), float(c2["tp2"]), 4, cost_mult=cost_mult)
                if s2:
                    align = "H4_NEUTRAL" if h4_tr == "NEUTRAL" else ("ALIGNED" if h4_tr == h1_tr else "COUNTER_H4")
                    sess = "LONDON_07_11" if 7 <= dt.hour <= 11 else ("LDN_NY_12_16" if 12 <= dt.hour <= 16 else "NY_17")
                    v2_trades.append({
                        "id": i, "bar_idx": i, "exit_idx": s2["exit_idx"], "date": d_str, "month": d_str[:7],
                        "hour": dt.hour, "session": sess, "adx_1h": round(adx_1h, 2), "atr_1h": round(atr_1h, 2),
                        "h4_align": align, "risk_usd": s2["risk_usd"], "mfe_r": s2["mfe_r"], "mae_r": s2["mae_r"],
                        "early_sl": s2["early_sl"], "created_utc": dt.isoformat(),
                        "closed_utc": datetime.fromtimestamp(m5["time"][s2["exit_idx"]], tz=timezone.utc).isoformat(),
                        "status": s2["status"], "net_r": s2["net_r"], "fill_price": float(c2["entry"]),
                        "strategy_id": "V2_M5_DISP_CONT_STRUCTURAL",
                        "meta": {"cost_usd": s2["cost_usd"], "cost_r": s2["cost_r"]},
                    })
                    cd_v2 = s2["exit_idx"] + 2

    m2 = compute_track_metrics(v2_trades)
    m2["signals_per_active_day"] = round(m2["closed_trades"] / max(1, len(days_set)), 2)
    return {"active_days": len(days_set), "days": sorted(days_set), "metrics": m2, "trades": v2_trades, "s1_trades": s1_trades}


def _bucket_stats(trades: list[dict], key_fn) -> dict:
    groups = defaultdict(list)
    for t in trades:
        groups[key_fn(t)].append(t)
    out = {}
    for k, grp in sorted(groups.items()):
        m = compute_track_metrics(grp)
        out[k] = {
            "n": m["closed_trades"],
            "win_rate_pct": m["win_rate_pct"],
            "pf": m["profit_factor"],
            "pf_label": m["profit_factor_label"],
            "exp_r": m["expectancy_r"],
            "net_r": m["net_r"],
            "max_dd_r": m["max_dd_r"],
        }
    return out


def _build_cache(m5, external_h1=None):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    if external_h1 is None:
        h1, m5_to_h1 = _resample_causal(m5, 3600)
    else:
        h1 = external_h1
        m5_to_h1 = []
        j = 0
        for ts in m5["time"]:
            while j < len(h1["time"]) and h1["time"][j] <= ts:
                j += 1
            m5_to_h1.append(j)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)
    return (m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h1_adx_arr, h4_tr_arr)


def _load_biquote_tf(fname: str) -> dict:
    rows = []
    with (ARCHIVE_DIR / fname).open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((int(float(r["timestamp_sec"])), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r.get("tick_volume") or 0.0)))
            except Exception:
                continue
    rows.sort(key=lambda x: x[0])
    return {"time": [x[0] for x in rows], "open": [x[1] for x in rows], "high": [x[2] for x in rows], "low": [x[3] for x in rows], "close": [x[4] for x in rows], "vol": [x[5] for x in rows]}


def main():
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))
    m5_bq = _load_biquote_tf("xauusd_m5.csv")
    h1_bq = _load_biquote_tf("xauusd_h1.csv")

    c_18m = _build_cache(m5_18m)
    c_40d = _build_cache(m5_40d)
    c_bq = _build_cache(m5_bq, external_h1=h1_bq)

    win_defs = [
        ("IS_TRAIN", m5_18m, c_18m, "2025-05-01", "2026-02-05"),
        ("OOS_WALK_1", m5_18m, c_18m, "2026-02-06", "2026-08-01"),
        ("OOS_WALK_2", m5_18m, c_18m, "2026-08-02", "2026-11-15"),
        ("STRICTLY_UNSEEN_HOLDOUT", m5_40d, c_40d, "2026-11-16", "2026-12-01"),
        ("PROSPECTIVE_BIQUOTE_M5", m5_bq, c_bq, "2026-12-02", "2026-12-10"),
    ]

    windows_summary = {}
    all_oos_v2 = []
    all_oos_s1 = []
    oos2_trades = []
    for wname, m5, cache, s_dt, e_dt in win_defs:
        res = run_v2_window(m5, cache, s_dt, e_dt, collect_s1=True)
        # Cost sensitivity
        cost_sens = {}
        for cmult in (1.0, 1.5, 2.0, 2.5):
            if cmult == 1.0:
                cm = res["metrics"]
            else:
                cm = run_v2_window(m5, cache, s_dt, e_dt, cost_mult=cmult)["metrics"]
            cost_sens[f"{cmult:.1f}x"] = {"n": cm["closed_trades"], "pf": cm["profit_factor"], "pf_label": cm["profit_factor_label"], "net_r": cm["net_r"], "exp_r": cm["expectancy_r"], "max_dd_r": cm["max_dd_r"]}

        # Correlation & portfolio with S1
        daily_v2 = defaultdict(float)
        daily_s1 = defaultdict(float)
        for t in res["trades"]:
            daily_v2[t["date"]] += float(t["net_r"])
        for t in res["s1_trades"]:
            daily_s1[t["date"]] += float(t["net_r"])
        corr = _pearson([daily_v2[d] for d in res["days"]], [daily_s1[d] for d in res["days"]])
        port1 = combine_qualified_portfolio({"V2_M5_DISP_CONT_STRUCTURAL": res["trades"], "S1_M5_DISP_ACTIVE": res["s1_trades"]}, ["S1_M5_DISP_ACTIVE", "V2_M5_DISP_CONT_STRUCTURAL"], res["active_days"], max_concurrent=1)
        port2 = combine_qualified_portfolio({"V2_M5_DISP_CONT_STRUCTURAL": res["trades"], "S1_M5_DISP_ACTIVE": res["s1_trades"]}, ["S1_M5_DISP_ACTIVE", "V2_M5_DISP_CONT_STRUCTURAL"], res["active_days"], max_concurrent=2)

        tr_list = res["trades"]
        entry_quality = {
            "avg_mfe_r": round(sum(t["mfe_r"] for t in tr_list) / len(tr_list), 3) if tr_list else None,
            "avg_mae_r": round(sum(t["mae_r"] for t in tr_list) / len(tr_list), 3) if tr_list else None,
            "early_15m_sl_pct": round((sum(1 for t in tr_list if t["early_sl"]) / len(tr_list)) * 100.0, 2) if tr_list else None,
            "avg_risk_usd": round(sum(t["risk_usd"] for t in tr_list) / len(tr_list), 2) if tr_list else None,
        }
        windows_summary[wname] = {
            "active_days": res["active_days"],
            "v2_metrics": res["metrics"],
            "s1_metrics": compute_track_metrics(res["s1_trades"]),
            "cost_sensitivity": cost_sens,
            "entry_quality": entry_quality,
            "daily_pnl_corr_with_s1": corr,
            "portfolio_s1_plus_v2_conc1": port1,
            "portfolio_s1_plus_v2_conc2": port2,
        }
        if wname in ("OOS_WALK_1", "OOS_WALK_2", "STRICTLY_UNSEEN_HOLDOUT"):
            all_oos_v2.extend(tr_list)
            all_oos_s1.extend(res["s1_trades"])
        if wname == "OOS_WALK_2":
            oos2_trades = tr_list

    # Regime / Session / SL buckets pooled across all genuine OOS trades (OOS1+OOS2+Holdout)
    def adx_bucket(t):
        a = t["adx_1h"]
        return "ADX_<18" if a < 18 else ("ADX_18_25" if a < 25 else ("ADX_25_35" if a < 35 else "ADX_>35"))

    def atr_bucket(t):
        a = t["atr_1h"]
        return "ATR_<12" if a < 12 else ("ATR_12_18" if a < 18 else ("ATR_18_25" if a < 25 else "ATR_>25"))

    def sl_bucket(t):
        r = t["risk_usd"]
        return "SL_<6" if r < 6 else ("SL_6_12" if r <= 12 else "SL_>12")

    oos_stratification = {
        "by_adx": _bucket_stats(all_oos_v2, adx_bucket),
        "by_atr": _bucket_stats(all_oos_v2, atr_bucket),
        "by_h4_align": _bucket_stats(all_oos_v2, lambda t: t["h4_align"]),
        "by_session": _bucket_stats(all_oos_v2, lambda t: t["session"]),
        "by_sl_distance": _bucket_stats(all_oos_v2, sl_bucket),
        "oos2_monthly": _bucket_stats(oos2_trades, lambda t: t["month"]),
        "oos2_by_adx": _bucket_stats(oos2_trades, adx_bucket),
    }

    # IS_TRAIN 27-cell Parameter Stability Grid
    is_grid = []
    for ba in (0.20, 0.25, 0.30):
        for rp in (0.30, 0.40, 0.50):
            for rr in (1.5, 2.0, 2.5):
                g = run_v2_window(m5_18m, c_18m, "2025-05-01", "2026-02-05", body_atr=ba, retrace_pct=rp, rr_target=rr)["metrics"]
                is_grid.append({"body_atr": ba, "retrace_pct": rp, "rr_target": rr, "n": g["closed_trades"], "pf": g["profit_factor"], "net_r": g["net_r"], "max_dd_r": g["max_dd_r"]})

    doc = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "windows": windows_summary,
        "oos_pooled_stratification": oos_stratification,
        "is_27cell_stability_grid": is_grid,
        "positive_grid_cells_count": sum(1 for x in is_grid if (x["pf"] or 0) > 1.0),
    }
    p_out = LOGS_DIR / "v2_structural_deep.json"
    p_out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", p_out)
    for wn, w in windows_summary.items():
        m = w["v2_metrics"]
        print(f"V2 {wn:24s}: N={m['closed_trades']:3d} WR={str(m['win_rate_pct']):>5s}% PF={str(m['profit_factor']):>5s}({m['profit_factor_label']}) Net={m['net_r']:+6.2f}R DD={m['max_dd_r']:5.2f}R CorrS1={w['daily_pnl_corr_with_s1']}")
    print("POSITIVE_IS_GRID_CELLS:", doc["positive_grid_cells_count"], "/ 27")
    print("OOS_BY_ADX:", oos_stratification["by_adx"])
    print("OOS_BY_SESSION:", oos_stratification["by_session"])
    print("OOS2_MONTHLY:", oos_stratification["oos2_monthly"])


if __name__ == "__main__":
    main()
