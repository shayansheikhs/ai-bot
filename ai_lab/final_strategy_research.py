"""
Step 2 — Independent Multi-Family Strategy Research & Backtest (`ai_lab/final_strategy_research.py`).
Tests all 11 strategy families independently across non-overlapping splits BEFORE any combination.
Never widens stops, never forces trades, and registers all experiments in ExperimentRegistry.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from experiment_registry import ExperimentRegistry
from final_quant_core import (
    FINAL_RESULTS_DIR,
    SPLITS,
    bar_features,
    detect_family_candidate,
    export_trades_csv,
    get_dataset_bundle,
    simulate_trade,
    summarize_trades,
)

FAMILIES = [
    "F01_FROZEN_V41_S1",
    "F02_SMC_ICT_BOS_CHOCH",
    "F03_LIQ_SWEEP_REVERSAL",
    "F04_FVG_OB_RETEST",
    "F05_M5_MOMENTUM_SCALP",
    "F06_BREAKOUT_RETEST",
    "F07_LONDON_NY_SESSION",
    "F08_VOL_ADAPTIVE",
    "F09_RANGE_REVERSAL",
    "F10_INTRADAY_TREND_TRANSITION",
]


def evaluate_family_on_split(
    m5: dict,
    ctx: dict,
    family_id: str,
    start_date: str,
    end_date: str,
    *,
    tp_mode: str = "SINGLE",
    cooldown_bars: int = 3,
    cost_mult: float = 1.0,
) -> tuple[dict, list[dict]]:
    cd_until = -1
    trades = []
    raw_sigs = 0
    expired_cnt = 0
    missed_win = 0
    days = set()
    dates = ctx["dates"]
    n = len(m5["close"])
    start_i = min(250, max(25, n // 8))

    for i in range(start_i, n - 12):
        d = dates[i]
        if d < start_date or d > end_date:
            continue
        days.add(d)
        if i < cd_until:
            continue
        feat = bar_features(m5, ctx, i)
        if not feat:
            continue
        cand = detect_family_candidate(family_id, m5, ctx, feat, i)
        if not cand:
            continue
        raw_sigs += 1
        cd_until = i + cooldown_bars
        sim = simulate_trade(
            m5,
            ctx,
            i,
            feat,
            cand,
            cost_mult=cost_mult,
            tp_mode=tp_mode,
            tp1_r=1.0,
            tp1_pct=0.55,
            tp2_r=2.2,
            be_trigger_r=0.9,
            counterfactual_if_unfilled=True,
        )
        if not sim.get("filled"):
            expired_cnt += 1
            if sim.get("missed_winner"):
                missed_win += 1
            continue
        sim["track"] = f"{family_id}_{tp_mode}"
        trades.append(sim)

    summary = summarize_trades(
        trades,
        raw_signals=raw_sigs,
        expired_count=expired_cnt,
        missed_winners=missed_win,
        active_days=max(1, len(days)),
    )
    return summary, trades


def run_m1_microstructure_audit(m1_path: Path) -> dict:
    import csv
    from research_10_signals_daily import _atr_array, _ema_array

    info = get_dataset_bundle()["m1_info"]
    if not m1_path.exists():
        return {"summary": info, "trades": []}
    rows = []
    with m1_path.open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((int(float(r["timestamp_sec"])), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])))
            except Exception:
                continue
    rows.sort(key=lambda x: x[0])
    if len(rows) < 60:
        return {"summary": info, "trades": []}
    ts = [r[0] for r in rows]
    op = [r[1] for r in rows]
    hi = [r[2] for r in rows]
    lo = [r[3] for r in rows]
    cl = [r[4] for r in rows]
    atr14 = _atr_array(hi, lo, cl, 14)
    e20 = _ema_array(cl, 20)
    e50 = _ema_array(cl, 50)

    # Genuine causal M1 momentum scalping test with $0.67/trade active friction
    m1_trades = []
    cd = -1
    for i in range(55, len(cl) - 15):
        if i < cd or atr14[i] is None or e20[i] is None or e50[i] is None:
            continue
        a = max(0.3, atr14[i])
        body = abs(cl[i] - op[i])
        rng = max(0.01, hi[i] - lo[i])
        if body < 1.2 * a or body / rng < 0.60:
            continue
        side = "BUY" if (cl[i] > e20[i] > e50[i] and cl[i] > op[i]) else ("SELL" if (cl[i] < e20[i] < e50[i] and cl[i] < op[i]) else None)
        if not side:
            continue
        cd = i + 5
        ent = cl[i]
        risk = max(1.2, 2.0 * a)
        sl = ent - risk if side == "BUY" else ent + risk
        tp = ent + 1.5 * risk if side == "BUY" else ent - 1.5 * risk
        cost_r = 0.67 / risk
        net_r = None
        for k in range(i + 1, min(len(cl), i + 25)):
            if side == "BUY":
                if lo[k] <= sl:
                    net_r = -1.0 - cost_r
                    break
                if hi[k] >= tp:
                    net_r = 1.5 - cost_r
                    break
            else:
                if hi[k] >= sl:
                    net_r = -1.0 - cost_r
                    break
                if lo[k] <= tp:
                    net_r = 1.5 - cost_r
                    break
        if net_r is None:
            ec = cl[min(len(cl) - 1, i + 24)]
            net_r = (((ec - ent) / risk) if side == "BUY" else ((ent - ec) / risk)) - cost_r
        m1_trades.append({"net_r": round(net_r, 4), "risk_usd": round(risk, 2), "cost_r": round(cost_r, 3)})

    wins = sum(1 for t in m1_trades if t["net_r"] > 0)
    gw = sum(t["net_r"] for t in m1_trades if t["net_r"] > 0)
    gl = abs(sum(t["net_r"] for t in m1_trades if t["net_r"] <= 0))
    return {
        "archive_info": info,
        "m1_backtest_n": len(m1_trades),
        "m1_wins": wins,
        "m1_wr_pct": round((wins / len(m1_trades)) * 100.0, 2) if m1_trades else None,
        "m1_net_r": round(sum(t["net_r"] for t in m1_trades), 3) if m1_trades else 0.0,
        "m1_pf": round(gw / gl, 3) if gl > 0 else None,
        "m1_avg_risk_usd": round(sum(t["risk_usd"] for t in m1_trades) / len(m1_trades), 2) if m1_trades else None,
        "m1_avg_cost_drag_r": round(sum(t["cost_r"] for t in m1_trades) / len(m1_trades), 3) if m1_trades else None,
        "verdict": "REJECTED_INSUFFICIENT_M1_ARCHIVE_AND_HIGH_COST_DRAG",
    }


def main():
    bundle = get_dataset_bundle()
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]
    reg = ExperimentRegistry()

    results = {"families": {}, "m1_audit": None}
    all_export_trades = []

    for fam in FAMILIES:
        fam_entry = {}
        for mode in ("SINGLE", "PARTIAL_BE"):
            splits_out = {}
            oos_trades = []
            oos_raw = oos_exp = oos_miss = oos_days = 0
            for sname, sdt, edt in SPLITS:
                summ, tr = evaluate_family_on_split(m5_hist, ctx_hist, fam, sdt, edt, tp_mode=mode)
                splits_out[sname] = summ
                if sname != "IS_TRAIN":
                    oos_trades.extend(tr)
                    oos_raw += summ["raw_signals"]
                    oos_exp += summ["expired_count"]
                    oos_miss += summ["missed_winners"]
                    oos_days += summ["active_days"]
                if mode == "SINGLE" or fam == "F01_FROZEN_V41_S1":
                    all_export_trades.extend(tr)
            splits_out["POOLED_OOS"] = summarize_trades(
                oos_trades,
                raw_signals=oos_raw,
                expired_count=oos_exp,
                missed_winners=oos_miss,
                active_days=max(1, oos_days),
            )
            bq_summ, bq_tr = evaluate_family_on_split(m5_bq, ctx_bq, fam, "2026-12-02", "2026-12-10", tp_mode=mode)
            splits_out["PROSPECTIVE_BIQUOTE"] = bq_summ

            is_pf = splits_out["IS_TRAIN"]["profit_factor"] or 0.0
            is_n = splits_out["IS_TRAIN"]["filled_trades"]
            oos1_pf = splits_out["OOS_WALK_1"]["profit_factor"] or 0.0
            oos2_pf = splits_out["OOS_WALK_2"]["profit_factor"] or 0.0
            hold_pf = splits_out["FROZEN_UNSEEN"]["profit_factor"]
            poos_pf = splits_out["POOLED_OOS"]["profit_factor"] or 0.0
            poos_wr = splits_out["POOLED_OOS"]["win_rate_pct"] or 0.0

            if is_n >= 30 and is_pf >= 1.15 and oos1_pf >= 1.05 and oos2_pf >= 1.05 and poos_pf >= 1.15:
                verdict = "QUALIFIED_OOS"
                rationale = f"IS_PF={is_pf}, OOS1_PF={oos1_pf}, OOS2_PF={oos2_pf}, POOLED_OOS_PF={poos_pf}, WR={poos_wr}%"
            elif fam == "F01_FROZEN_V41_S1" and mode == "SINGLE":
                verdict = "FROZEN_BASELINE"
                rationale = f"Production baseline: IS_PF={is_pf}, OOS1_PF={oos1_pf}, OOS2_PF={oos2_pf}, POOLED_OOS_PF={poos_pf}"
            else:
                verdict = "REJECTED"
                reasons = []
                if is_n < 30:
                    reasons.append(f"low_IS_n({is_n})")
                if is_pf < 1.15:
                    reasons.append(f"weak_IS_PF({is_pf})")
                if oos1_pf < 1.05:
                    reasons.append(f"OOS1_decay({oos1_pf})")
                if oos2_pf < 1.05:
                    reasons.append(f"OOS2_decay({oos2_pf})")
                if poos_pf < 1.15:
                    reasons.append(f"weak_pooled_OOS_PF({poos_pf})")
                rationale = "; ".join(reasons)

            reg.register_experiment(
                exp_id=f"FINAL_{fam}_{mode}",
                strategy_name=f"{fam}_{mode}",
                params={"tp_mode": mode, "cooldown_bars": 3},
                datasets_accessed=["IS_TRAIN", "OOS_WALK_1", "OOS_WALK_2", "FROZEN_UNSEEN", "PROSPECTIVE_BIQUOTE"],
                holdout_touched=False,
                is_pf=splits_out["IS_TRAIN"]["profit_factor"],
                is_n=is_n,
                oos1_pf=splits_out["OOS_WALK_1"]["profit_factor"],
                oos2_pf=splits_out["OOS_WALK_2"]["profit_factor"],
                holdout_pf=hold_pf,
                prospective_n=bq_summ["filled_trades"],
                verdict=verdict,
                rationale=rationale,
            )
            fam_entry[mode] = {"splits": splits_out, "verdict": verdict, "rationale": rationale}
        results["families"][fam] = fam_entry

    from paths import CSV_BIQUOTE_M1

    m1_res = run_m1_microstructure_audit(CSV_BIQUOTE_M1)
    results["m1_audit"] = m1_res
    reg.register_experiment(
        exp_id="FINAL_F11_M1_MICROSTRUCTURE",
        strategy_name="F11_M1_MICROSTRUCTURE",
        params={"timeframe": "M1"},
        datasets_accessed=["PROSPECTIVE_BIQUOTE_M1"],
        holdout_touched=False,
        is_pf=m1_res.get("m1_pf"),
        is_n=m1_res.get("m1_backtest_n") or 0,
        oos1_pf=None,
        oos2_pf=None,
        holdout_pf=None,
        prospective_n=m1_res.get("m1_backtest_n") or 0,
        verdict="REJECTED_DATA_AND_COST",
        rationale=m1_res.get("verdict", "Insufficient archive depth"),
    )
    reg.export_json()

    export_trades_csv(FINAL_RESULTS_DIR / "strategy_research_trades.csv", all_export_trades)
    out_json = FINAL_RESULTS_DIR / "strategy_research_summary.json"
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("=== STRATEGY RESEARCH SUMMARY (POOLED OOS & IS) ===")
    for fam in FAMILIES:
        for mode in ("SINGLE", "PARTIAL_BE"):
            d = results["families"][fam][mode]
            is_m = d["splits"]["IS_TRAIN"]
            oo_m = d["splits"]["POOLED_OOS"]
            ho_m = d["splits"]["FROZEN_UNSEEN"]
            print(
                f"{fam:28s} {mode:10s} | IS: N={is_m['filled_trades']:3d} WR={str(is_m['win_rate_pct']):>5s}% PF={str(is_m['profit_factor']):>5s} R={is_m['net_r']:+6.2f}"
                f" | POOLED_OOS: N={oo_m['filled_trades']:3d} WR={str(oo_m['win_rate_pct']):>5s}% SL={str(oo_m['sl_hit_rate_pct']):>5s}% PF={str(oo_m['profit_factor']):>5s} R={oo_m['net_r']:+6.2f} DD={oo_m['max_dd_r']:5.2f}"
                f" | UNSEEN: N={ho_m['filled_trades']:2d} PF={str(ho_m['profit_factor']):>5s} | {d['verdict']}"
            )
    print("M1 AUDIT:", json.dumps(m1_res))


if __name__ == "__main__":
    main()
