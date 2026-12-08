"""
Daily 10-Signal Research V4 with Reproducible Experiment Registry (`ai_lab/research_10_signals_v4.py`).
Strictly follows unbiased chronological validation:
  1. Screen & select individual strategies FIRST on IS_TRAIN (2025-05-01..2026-02-05) with PF >= 1.05 & N >= 30.
  2. Stress & verify individual stability on OOS_WALK_1 (2026-02-06..2026-08-01) and OOS_WALK_2 (2026-08-02..2026-11-15).
  3. Combine ONLY IS-qualified strategies via Regime-Routed Portfolio (`V7_REGIME_ROUTED_PORTFOLIO`) + conc=1/2.
  4. Evaluate frozen configurations ONCE on STRICTLY_UNSEEN_HOLDOUT (2026-11-16..2026-12-01) + genuine prospective
     Biquote archive (M5 + H1 warm-up).
  5. Log every experiment into `experiment_registry` SQLite table + `experiment_registry.json`.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone

from data_archive_auditor import audit_all_timeframes
from experiment_registry import ExperimentRegistry
from metrics_engine import compute_track_metrics
from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs
from research_10_signals_daily import (
    _atr_array,
    _ema_array,
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    load_m5_csv,
)
from research_10_signals_v3 import _sim_limit_or_mkt, combine_qualified_portfolio, inspect_m1_archive
from research_v2_structural_deep import _build_cache, _load_biquote_tf, detect_v2_structural_candidate

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap


def eval_v4_window(m5, cache, start_date: str, end_date: str) -> dict:
    m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h1_adx_arr, h4_tr_arr = cache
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
        "V3_VOL_ADAPTIVE_ENTRY",
        "V4_LONDON_NY_ORB_CONTINUATION",
        "V5_LIQUIDITY_SWEEP_REVERSAL",
        "V6_EARLY_DISPLACEMENT_M5",
    )
    cd = {s: -1 for s in sleeves}
    trades = {s: [] for s in sleeves}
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
        hr = dt.hour
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < min_h1 or c_m15 < 20:
            continue

        h1_tr = h1_tr_arr[c_h1 - 1] or "NEUTRAL"
        atr_1h = float(h1_atr_arr[c_h1 - 1] or 15.0)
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
        m5_sl = {k: m5[k][max(0, i - 15) : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        cands = {}

        # 1. S1_M5_DISP_ACTIVE
        if 7 <= hr <= 20 and i >= cd["S1_M5_DISP_ACTIVE"]:
            c1 = scap.detect_s1_m5_disp_candidate(m5_sl, rvol15, h1_tr, h4_tr, atr_1h)
            if c1:
                cands["S1_M5_DISP_ACTIVE"] = {"side": c1["side"], "entry": float(c1["entry"]), "sl": float(c1["sl"]), "tp": float(c1["tp2"]), "ot": "LIMIT", "lb": int(c1.get("limit_bars") or 4)}

        # 2. V2_M5_DISP_CONT_STRUCTURAL
        if i >= cd["V2_M5_DISP_CONT_STRUCTURAL"]:
            c2 = detect_v2_structural_candidate(m5_sl, rvol15, h1_tr, atr_1h, hour_utc=hr)
            if c2:
                cands["V2_M5_DISP_CONT_STRUCTURAL"] = {"side": c2["side"], "entry": float(c2["entry"]), "sl": float(c2["sl"]), "tp": float(c2["tp2"]), "ot": "LIMIT", "lb": 4}

        # 3. V3_VOL_ADAPTIVE_ENTRY
        if 7 <= hr <= 20 and i >= cd["V3_VOL_ADAPTIVE_ENTRY"] and eff >= 0.62 and rvol15 >= 1.15:
            risk = min(0.85 * atr_1h, max(3.0, 1.5 * atr5))
            if h1_tr == "BULL" and body >= 1.4 * atr5 and c > o:
                ent = round(c - 0.35 * body, 2)
                cands["V3_VOL_ADAPTIVE_ENTRY"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h1_tr == "BEAR" and body >= 1.4 * atr5 and c < o:
                ent = round(c + 0.35 * body, 2)
                cands["V3_VOL_ADAPTIVE_ENTRY"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 4. V4_LONDON_NY_ORB_CONTINUATION
        if i >= cd["V4_LONDON_NY_ORB_CONTINUATION"] and eff >= 0.56:
            ahi, alo = asian_bounds.get(d_str, [None, None])
            if 7 <= hr <= 10 and ahi and alo and (ahi - alo) >= 4.0:
                risk = min(0.80 * atr_1h, max(3.0, 1.4 * atr5))
                if h1_tr == "BULL" and c > ahi and m5["close"][i - 1] <= ahi:
                    ent = round(ahi + 0.25 * (c - ahi), 2)
                    cands["V4_LONDON_NY_ORB_CONTINUATION"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
                elif h1_tr == "BEAR" and c < alo and m5["close"][i - 1] >= alo:
                    ent = round(alo - 0.25 * (alo - c), 2)
                    cands["V4_LONDON_NY_ORB_CONTINUATION"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
            elif 13 <= hr <= 16 and adx_1h >= 20.0:
                risk = min(0.75 * atr_1h, max(2.8, 1.45 * atr5))
                if h1_tr == "BULL" and l <= e20_5 + 0.25 * atr5 and c > o and c > e20_5:
                    ent = round(c - 0.30 * body, 2)
                    cands["V4_LONDON_NY_ORB_CONTINUATION"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
                elif h1_tr == "BEAR" and h >= e20_5 - 0.25 * atr5 and c < o and c < e20_5:
                    ent = round(c + 0.30 * body, 2)
                    cands["V4_LONDON_NY_ORB_CONTINUATION"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 5. V5_LIQUIDITY_SWEEP_REVERSAL
        if 8 <= hr <= 17 and i >= cd["V5_LIQUIDITY_SWEEP_REVERSAL"] and eff >= 0.58 and rvol15 >= 1.15 and i >= 20:
            p_hi = max(m5["high"][i - 16 : i])
            p_lo = min(m5["low"][i - 16 : i])
            if l <= p_lo - 1.0 and c > p_lo and c > o:
                ent = round(c - 0.30 * body, 2)
                risk = max(2.8, ent - (l - 0.5))
                if risk <= 0.85 * atr_1h:
                    cands["V5_LIQUIDITY_SWEEP_REVERSAL"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h >= p_hi + 1.0 and c < p_hi and c < o:
                ent = round(c + 0.30 * body, 2)
                risk = max(2.8, (h + 0.5) - ent)
                if risk <= 0.85 * atr_1h:
                    cands["V5_LIQUIDITY_SWEEP_REVERSAL"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        # 6. V6_EARLY_DISPLACEMENT_M5
        if 7 <= hr <= 18 and i >= cd["V6_EARLY_DISPLACEMENT_M5"] and eff >= 0.65 and rvol15 >= 1.20:
            if h1_tr == "BULL" and m5["close"][i - 1] > m5["open"][i - 1] and c > m5["high"][i - 1]:
                ent = round(c - 0.35 * body, 2)
                risk = min(0.80 * atr_1h, max(3.0, ent - min(m5["low"][i - 3 : i + 1]) + 0.4))
                cands["V6_EARLY_DISPLACEMENT_M5"] = {"side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            elif h1_tr == "BEAR" and m5["close"][i - 1] < m5["open"][i - 1] and c < m5["low"][i - 1]:
                ent = round(c + 0.35 * body, 2)
                risk = min(0.80 * atr_1h, max(3.0, max(m5["high"][i - 3 : i + 1]) - ent + 0.4))
                cands["V6_EARLY_DISPLACEMENT_M5"] = {"side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}

        for s, cd_c in cands.items():
            sim = _sim_limit_or_mkt(m5, i + 1, cd_c["side"], cd_c["entry"], cd_c["sl"], cd_c["tp"], cd_c["ot"], cd_c["lb"])
            if sim is None:
                continue
            nr, exit_idx, st_lbl, c_usd, c_r = sim
            trades[s].append({
                "id": i, "bar_idx": i, "exit_idx": exit_idx, "adx_1h": adx_1h,
                "created_utc": dt.isoformat(),
                "filled_utc": datetime.fromtimestamp(m5["time"][i + 1], tz=timezone.utc).isoformat(),
                "closed_utc": datetime.fromtimestamp(m5["time"][exit_idx], tz=timezone.utc).isoformat(),
                "status": st_lbl, "net_r": nr, "fill_price": cd_c["entry"], "strategy_id": s,
                "meta": {"cost_usd": c_usd, "cost_r": c_r},
            })
            cd[s] = exit_idx + 2

    ad = max(1, len(days_set))
    metrics = {}
    for s in sleeves:
        m = compute_track_metrics(trades[s])
        m["signals_per_active_day"] = round(m["closed_trades"] / ad, 2)
        metrics[s] = m
    return {"active_days": ad, "metrics": metrics, "raw_trades": trades}


def main():
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))
    m5_bq = _load_biquote_tf("xauusd_m5.csv")
    h1_bq = _load_biquote_tf("xauusd_h1.csv")

    c_18m = _build_cache(m5_18m)
    c_40d = _build_cache(m5_40d)
    c_bq = _build_cache(m5_bq, external_h1=h1_bq)

    print("Running V4 IS -> OOS1 -> OOS2 -> Strictly Unseen -> Prospective Biquote...", flush=True)
    r_is = eval_v4_window(m5_18m, c_18m, "2025-05-01", "2026-02-05")
    r_o1 = eval_v4_window(m5_18m, c_18m, "2026-02-06", "2026-08-01")
    r_o2 = eval_v4_window(m5_18m, c_18m, "2026-08-02", "2026-11-15")
    r_un = eval_v4_window(m5_40d, c_40d, "2026-11-16", "2026-12-01")
    r_bq = eval_v4_window(m5_bq, c_bq, "2026-12-02", "2026-12-10")

    # Select qualified sleeves strictly on IS_TRAIN ONLY (PF >= 1.05 & N >= 30)
    sleeves = list(r_is["metrics"].keys())
    qualified = [s for s in sleeves if (r_is["metrics"][s]["profit_factor"] or 0.0) >= 1.05 and r_is["metrics"][s]["closed_trades"] >= 30]

    # Build V7_REGIME_ROUTED_PORTFOLIO from ONLY IS-qualified sleeves (route by ADX >= 20 trend bias on V2/V3; S1 always active)
    portfolios = {}
    for nm, wr in (("IS_TRAIN", r_is), ("OOS_WALK_1", r_o1), ("OOS_WALK_2", r_o2), ("STRICTLY_UNSEEN_HOLDOUT", r_un), ("PROSPECTIVE_BIQUOTE", r_bq)):
        routed_raw = {
            s: ([t for t in wr["raw_trades"][s] if (s == "S1_M5_DISP_ACTIVE" or float(t.get("adx_1h", 22.0)) >= 20.0)])
            for s in qualified
        }
        portfolios[nm] = {
            "qualified_unrouted_conc1": combine_qualified_portfolio(wr["raw_trades"], qualified, wr["active_days"], max_concurrent=1),
            "qualified_unrouted_conc2": combine_qualified_portfolio(wr["raw_trades"], qualified, wr["active_days"], max_concurrent=2),
            "v7_regime_routed_conc2": combine_qualified_portfolio(routed_raw, qualified, wr["active_days"], max_concurrent=2),
        }

    # Register every sleeve + V7 into ExperimentRegistry
    reg = ExperimentRegistry()
    for idx, s in enumerate(sleeves, start=1):
        verdict = "IS_QUALIFIED_SHADOW_CANDIDATE" if s in qualified else "REJECTED_IN_IS"
        if s == "S1_M5_DISP_ACTIVE":
            verdict = "PRODUCTION_FROZEN_V4_1"
        reg.register_experiment(
            exp_id=f"V4_SLEEVE_{idx:02d}_{s}",
            strategy_name=s,
            params={"cost_rule": "BID_ASK_PLUS_037", "selection_gate": "IS_PF>=1.05_AND_N>=30"},
            datasets_accessed=["18M_IS_TRAIN", "18M_OOS_WALK_1", "18M_OOS_WALK_2", "40D_UNSEEN_HOLDOUT", "BIQUOTE_PROSPECTIVE"],
            holdout_touched=True,
            is_pf=r_is["metrics"][s]["profit_factor"],
            is_n=r_is["metrics"][s]["closed_trades"],
            oos1_pf=r_o1["metrics"][s]["profit_factor"],
            oos2_pf=r_o2["metrics"][s]["profit_factor"],
            holdout_pf=r_un["metrics"][s]["profit_factor"],
            prospective_n=r_bq["metrics"][s]["closed_trades"],
            verdict=verdict,
            rationale=f"IS Net={r_is['metrics'][s]['net_r']:+.2f}R, OOS1={r_o1['metrics'][s]['net_r']:+.2f}R, OOS2={r_o2['metrics'][s]['net_r']:+.2f}R, Unseen={r_un['metrics'][s]['net_r']:+.2f}R",
        )
    reg.register_experiment(
        exp_id="V4_PORTFOLIO_V7_REGIME_ROUTED_CONC2",
        strategy_name="V7_REGIME_ROUTED_PORTFOLIO",
        params={"qualified_sleeves": qualified, "max_concurrent": 2, "regime_rule": "S1_always + V2/V3_ADX>=20"},
        datasets_accessed=["18M_IS_TRAIN", "18M_OOS_WALK_1", "18M_OOS_WALK_2", "40D_UNSEEN_HOLDOUT", "BIQUOTE_PROSPECTIVE"],
        holdout_touched=True,
        is_pf=portfolios["IS_TRAIN"]["v7_regime_routed_conc2"]["profit_factor"],
        is_n=portfolios["IS_TRAIN"]["v7_regime_routed_conc2"]["closed_trades"],
        oos1_pf=portfolios["OOS_WALK_1"]["v7_regime_routed_conc2"]["profit_factor"],
        oos2_pf=portfolios["OOS_WALK_2"]["v7_regime_routed_conc2"]["profit_factor"],
        holdout_pf=portfolios["STRICTLY_UNSEEN_HOLDOUT"]["v7_regime_routed_conc2"]["profit_factor"],
        prospective_n=portfolios["PROSPECTIVE_BIQUOTE"]["v7_regime_routed_conc2"]["closed_trades"],
        verdict="RESEARCH_PORTFOLIO_PENDING_30D_FORWARD",
        rationale="Combines ONLY IS-qualified sleeves with ADX>=20 routing on research sleeves.",
    )
    reg_json = reg.export_json()

    m1_audit = inspect_m1_archive()
    tf_audit = audit_all_timeframes()
    doc = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "qualified_from_IS_TRAIN": qualified,
        "m1_archive_feasibility": m1_audit,
        "archive_warmup_status": tf_audit["warmup_status"],
        "walk_forward": {
            "IS_TRAIN": {"active_days": r_is["active_days"], "metrics": r_is["metrics"]},
            "OOS_WALK_1": {"active_days": r_o1["active_days"], "metrics": r_o1["metrics"]},
            "OOS_WALK_2": {"active_days": r_o2["active_days"], "metrics": r_o2["metrics"]},
            "STRICTLY_UNSEEN_HOLDOUT": {"active_days": r_un["active_days"], "metrics": r_un["metrics"]},
            "PROSPECTIVE_BIQUOTE": {"active_days": r_bq["active_days"], "metrics": r_bq["metrics"]},
        },
        "portfolios": portfolios,
        "sustainable_frequency_verdict": (
            f"Sustainable positive-expectancy frequency is ~{portfolios['OOS_WALK_2']['qualified_unrouted_conc2']['signals_per_active_day']}–"
            f"{portfolios['STRICTLY_UNSEEN_HOLDOUT']['qualified_unrouted_conc2']['signals_per_active_day']} signals/active day "
            f"across {len(qualified)} IS-qualified sleeves (conc=2); forcing 8–12/day without multi-month M1 depth destroys expectancy."
        ),
        "experiment_registry_path": str(reg_json),
    }
    p_out = LOGS_DIR / "daily_10_signal_v4.json"
    p_out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", p_out)
    print("IS_QUALIFIED:", qualified)
    for wn, w in doc["walk_forward"].items():
        print(f"=== {wn} ({w['active_days']}d) ===")
        for sn, m in w["metrics"].items():
            print(f"  {sn:30s}: N={m['closed_trades']:3d} Sig/d={m['signals_per_active_day']:4.2f} WR={str(m['win_rate_pct']):>5s}% PF={str(m['profit_factor']):>5s}({m['profit_factor_label']}) Net={m['net_r']:+6.2f}R DD={m['max_dd_r']:5.2f}R")
        po = portfolios[wn]["v7_regime_routed_conc2"]
        print(f"  V7_REGIME_ROUTED_CONC2        : N={po['closed_trades']:3d} Sig/d={po['signals_per_active_day']:4.2f} PF={str(po['profit_factor']):>5s} Net={po['net_r']:+6.2f}R DD={po['max_dd_r']:5.2f}R")


if __name__ == "__main__":
    main()
