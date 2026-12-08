"""
Step 6 — Daily Signal Frequency Feasibility (1-3, 3-5, 5-8, 8-12/day) & Full 6-Track Comparison
(`ai_lab/final_6track_and_frequency_study.py`).
Includes:
  - Additional strategy family re-test under R5+E4+PARTIAL_BE (strict IS -> OOS qualification).
  - Deduplicated daily frequency bucket comparison (0.6/d, 1-3/d, 3-5/d, 5-8/d, 8-12/d).
  - Full 6-Track (A..F) evaluation across IS_TRAIN, OOS_WALK_1, OOS_WALK_2, FROZEN_UNSEEN, POOLED_OOS, BIQUOTE.
  - 1,000-path Monte Carlo drawdown, 1.0x/1.5x/2.0x cost stress, +/-15% param sensitivity, regime/session splits.
  - Trade-level CSV exports (`track_{A..F}_trades.csv`) & `six_track_comparison.json`.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict

from final_quant_core import (
    FINAL_RESULTS_DIR,
    SPLITS,
    bar_features,
    detect_family_candidate,
    export_trades_csv,
    get_dataset_bundle,
    monte_carlo_dd,
    simulate_trade,
    summarize_trades,
)


def _passes_r5_cfg(
    feat: dict,
    cand: dict,
    m5: dict,
    i: int,
    *,
    max_ema_dist: float = 2.2,
    min_opp_r: float = 0.55,
    rsi_hi: float = 74.0,
    rsi_lo: float = 26.0,
    max_rng_atr: float = 2.6,
) -> bool:
    side = cand["side"]
    entry = float(cand["entry"])
    sl = float(cand["sl"])
    risk = max(0.5, abs(entry - sl))
    ema_dist_atr = ((feat["c"] - feat["e20"]) / feat["atr5"]) if side == "BUY" else ((feat["e20"] - feat["c"]) / feat["atr5"])
    if ema_dist_atr > max_ema_dist or (feat["rng"] / max(0.2, feat["atr5"])) > max_rng_atr:
        return False
    if (side == "BUY" and feat["rsi5"] >= rsi_hi) or (side == "SELL" and feat["rsi5"] <= rsi_lo):
        return False
    look_sw = m5["high"][max(0, i - 20) : i] if side == "BUY" else m5["low"][max(0, i - 20) : i]
    if look_sw:
        opp_px = max(look_sw) if side == "BUY" else min(look_sw)
        if (side == "BUY" and opp_px > entry) or (side == "SELL" and opp_px < entry):
            if abs(opp_px - entry) / risk < min_opp_r:
                return False
    return True


def _passes_role10(feat: dict, cand: dict, m5: dict, i: int) -> bool:
    if not _passes_r5_cfg(feat, cand, m5, i):
        return False
    if not (7 <= feat["hour"] <= 17):
        return False
    if feat["rvol15"] < 1.10 or feat["eff"] < 0.56:
        return False
    if 18.0 <= feat["adx_1h"] < 23.0:
        return False
    risk_atr = abs(float(cand["entry"]) - float(cand["sl"])) / max(1.0, feat["atr_1h"])
    if not (0.65 <= risk_atr <= 1.45):
        return False
    return True


def _apply_e4(feat: dict, cand: dict, retrace_atr: float = 0.30, retrace_body: float = 0.25) -> dict:
    v = dict(cand)
    pull = min(retrace_atr * feat["atr5"], retrace_body * feat["body"])
    v["entry"] = round(feat["c"] - pull, 2) if cand["side"] == "BUY" else round(feat["c"] + pull, 2)
    v["ot"] = "LIMIT"
    v["lb"] = 4
    v["sl"] = float(cand["sl"])
    return v


def run_sleeve(
    m5: dict,
    ctx: dict,
    family_id: str,
    start_date: str,
    end_date: str,
    *,
    use_r5: bool = False,
    use_e4: bool = False,
    use_role10: bool = False,
    tp_mode: str = "PARTIAL_BE",
    cost_mult: float = 1.0,
    cooldown_bars: int = 3,
    r5_kwargs: dict | None = None,
    e4_kwargs: dict | None = None,
) -> tuple[dict, list[dict]]:
    r5_kw = r5_kwargs or {}
    e4_kw = e4_kwargs or {}
    n = len(m5["close"])
    dates = ctx["dates"]
    start_i = min(250, max(25, n // 8))
    cd_until = -1
    trades = []
    raw_sigs = exp_cnt = miss_w = 0
    days = set()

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
        if use_r5 and not _passes_r5_cfg(feat, cand, m5, i, **r5_kw):
            continue
        if use_role10 and not _passes_role10(feat, cand, m5, i):
            continue
        raw_sigs += 1
        cd_until = i + cooldown_bars
        if use_e4:
            cand = _apply_e4(feat, cand, **e4_kw)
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
            exp_cnt += 1
            if sim.get("missed_winner"):
                miss_w += 1
            continue
        trades.append(sim)

    summ = summarize_trades(trades, raw_signals=raw_sigs, expired_count=exp_cnt, missed_winners=miss_w, active_days=max(1, len(days)))
    return summ, trades


def run_dedup_portfolio(
    m5: dict,
    ctx: dict,
    sleeves_cfg: list[tuple[str, bool, bool]],
    start_date: str,
    end_date: str,
    *,
    max_concurrent: int = 1,
    cooldown_bars: int = 3,
    tp_mode: str = "PARTIAL_BE",
    cost_mult: float = 1.0,
) -> tuple[dict, list[dict]]:
    """Chronological bar-by-bar deduplicated multi-sleeve router."""
    n = len(m5["close"])
    dates = ctx["dates"]
    start_i = min(250, max(25, n // 8))
    cd_per_fam = {fid: -1 for fid, _, _ in sleeves_cfg}
    global_last_sig = -99
    active_exits: list[int] = []
    trades = []
    raw_sigs = exp_cnt = miss_w = 0
    days = set()

    for i in range(start_i, n - 12):
        d = dates[i]
        if d < start_date or d > end_date:
            continue
        days.add(d)
        active_exits = [ex for ex in active_exits if ex > i]
        if len(active_exits) >= max_concurrent:
            continue
        if (i - global_last_sig) < 1:
            continue
        feat = bar_features(m5, ctx, i)
        if not feat:
            continue

        chosen = None
        for fid, use_r5, use_e4 in sleeves_cfg:
            if i < cd_per_fam[fid]:
                continue
            cand = detect_family_candidate(fid, m5, ctx, feat, i)
            if not cand:
                continue
            if use_r5 and not _passes_r5_cfg(feat, cand, m5, i):
                continue
            chosen = (fid, use_e4, cand)
            break
        if not chosen:
            continue

        fid, use_e4, cand = chosen
        raw_sigs += 1
        cd_per_fam[fid] = i + cooldown_bars
        global_last_sig = i
        if use_e4:
            cand = _apply_e4(feat, cand)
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
            exp_cnt += 1
            if sim.get("missed_winner"):
                miss_w += 1
            continue
        active_exits.append(sim["exit_idx"])
        trades.append(sim)

    summ = summarize_trades(trades, raw_signals=raw_sigs, expired_count=exp_cnt, missed_winners=miss_w, active_days=max(1, len(days)))
    return summ, trades


def _bucket_breakdown(trades: list[dict], key: str) -> dict:
    groups = defaultdict(list)
    for t in trades:
        groups[str(t.get(key, "UNK"))].append(t)
    out = {}
    for k, grp in sorted(groups.items()):
        m = summarize_trades(grp)
        out[k] = {"n": m["filled_trades"], "wr_pct": m["win_rate_pct"], "pf": m["profit_factor"], "net_r": m["net_r"], "dd_r": m["max_dd_r"]}
    return out


def _eval_split_pack(runner_fn, m5_hist, ctx_hist, m5_bq, ctx_bq) -> tuple[dict, list[dict]]:
    sp = {}
    oos_tr = []
    oos_raw = oos_exp = oos_miss = oos_days = 0
    is_and_oos_trades = []
    for sname, sdt, edt in SPLITS:
        m, tr = runner_fn(m5_hist, ctx_hist, sdt, edt)
        sp[sname] = m
        is_and_oos_trades.extend(tr)
        if sname != "IS_TRAIN":
            oos_tr.extend(tr)
            oos_raw += m["raw_signals"]
            oos_exp += m["expired_count"]
            oos_miss += m["missed_winners"]
            oos_days += m["active_days"]
    sp["POOLED_OOS"] = summarize_trades(oos_tr, raw_signals=oos_raw, expired_count=oos_exp, missed_winners=oos_miss, active_days=max(1, oos_days))
    m_bq, _ = runner_fn(m5_bq, ctx_bq, "2026-12-02", "2026-12-10")
    sp["PROSPECTIVE_BIQUOTE"] = m_bq
    sp["MONTE_CARLO_POOLED_OOS"] = monte_carlo_dd([float(t["net_r"]) for t in oos_tr], paths=1000, seed=42)
    sp["SESSION_BREAKDOWN_OOS"] = _bucket_breakdown(oos_tr, "session")
    sp["REGIME_BREAKDOWN_OOS"] = _bucket_breakdown(oos_tr, "regime")
    return sp, is_and_oos_trades


def main():
    bundle = get_dataset_bundle()
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]

    # 1. Check refined additional families (R5 + E4 + PARTIAL_BE)
    extra_candidates = ["F05_M5_MOMENTUM_SCALP", "F04_FVG_OB_RETEST", "F06_BREAKOUT_RETEST", "F02_SMC_ICT_BOS_CHOCH", "F07_LONDON_NY_SESSION", "F09_RANGE_REVERSAL"]
    refined_extras = {}
    qualified_extras = []
    for fid in extra_candidates:
        sp, _ = _eval_split_pack(lambda m5, ctx, s, e, _f=fid: run_sleeve(m5, ctx, _f, s, e, use_r5=True, use_e4=True, tp_mode="PARTIAL_BE"), m5_hist, ctx_hist, m5_bq, ctx_bq)
        is_m, oo_m = sp["IS_TRAIN"], sp["POOLED_OOS"]
        qual = (is_m["filled_trades"] >= 30 and (is_m["profit_factor"] or 0.0) >= 1.10 and (oo_m["profit_factor"] or 0.0) >= 1.15)
        refined_extras[fid] = {"splits": sp, "qualified": qual}
        if qual:
            qualified_extras.append((fid, oo_m["profit_factor"] or 0.0))

    # Pick Track E sleeve cleanly
    qualified_extras.sort(key=lambda x: x[1], reverse=True)
    track_e_fid = qualified_extras[0][0] if qualified_extras else "F05_M5_MOMENTUM_SCALP"
    track_e_status = "QUALIFIED_IS_AND_OOS" if qualified_extras else "RESEARCH_UNQUALIFIED_NO_NON_S1_PASSED_IS_GATE"

    # 2. Daily Frequency Tiers (1-3, 3-5, 5-8, 8-12/day)
    freq_tiers = {
        "TIER_0_PRECISION_~0.6D": ([("F01_FROZEN_V41_S1", True, True)], 1),
        "TIER_1_1_TO_3_PER_DAY": ([("F01_FROZEN_V41_S1", False, True), ("F05_M5_MOMENTUM_SCALP", True, True)], 1),
        "TIER_2_3_TO_5_PER_DAY": ([("F01_FROZEN_V41_S1", False, True), ("F05_M5_MOMENTUM_SCALP", False, True), ("F02_SMC_ICT_BOS_CHOCH", False, True)], 2),
        "TIER_3_5_TO_8_PER_DAY": ([("F01_FROZEN_V41_S1", False, True), ("F05_M5_MOMENTUM_SCALP", False, True), ("F02_SMC_ICT_BOS_CHOCH", False, True), ("F04_FVG_OB_RETEST", False, True), ("F06_BREAKOUT_RETEST", False, True)], 2),
        "TIER_4_8_TO_12_PER_DAY": ([("F01_FROZEN_V41_S1", False, True), ("F07_LONDON_NY_SESSION", False, True), ("F04_FVG_OB_RETEST", False, True), ("F05_M5_MOMENTUM_SCALP", False, True), ("F02_SMC_ICT_BOS_CHOCH", False, True), ("F06_BREAKOUT_RETEST", False, True), ("F09_RANGE_REVERSAL", False, False)], 3),
    }
    freq_results = {}
    for tname, (scfg, conc) in freq_tiers.items():
        sp, _ = _eval_split_pack(lambda m5, ctx, s, e, _sc=scfg, _mc=conc: run_dedup_portfolio(m5, ctx, _sc, s, e, max_concurrent=_mc), m5_hist, ctx_hist, m5_bq, ctx_bq)
        freq_results[tname] = sp

    # 3. Full 6-Track Evaluation (A..F)
    track_runners = {
        "Track_A_Frozen_v41": lambda m5, ctx, s, e, cm=1.0: run_sleeve(m5, ctx, "F01_FROZEN_V41_S1", s, e, use_r5=False, use_e4=False, tp_mode="SINGLE", cost_mult=cm),
        "Track_B_Improved_Det_R5": lambda m5, ctx, s, e, cm=1.0: run_sleeve(m5, ctx, "F01_FROZEN_V41_S1", s, e, use_r5=True, use_e4=False, tp_mode="PARTIAL_BE", cost_mult=cm),
        "Track_C_Improved_Entry_E4": lambda m5, ctx, s, e, cm=1.0: run_sleeve(m5, ctx, "F01_FROZEN_V41_S1", s, e, use_r5=True, use_e4=True, tp_mode="PARTIAL_BE", cost_mult=cm),
        "Track_D_AI_Assisted": lambda m5, ctx, s, e, cm=1.0: run_sleeve(m5, ctx, "F01_FROZEN_V41_S1", s, e, use_r5=False, use_e4=True, use_role10=True, tp_mode="PARTIAL_BE", cost_mult=cm),
        "Track_E_Extra_Sleeve": lambda m5, ctx, s, e, cm=1.0: run_sleeve(m5, ctx, track_e_fid, s, e, use_r5=True, use_e4=True, tp_mode="PARTIAL_BE", cost_mult=cm),
        "Track_F_Multi_Portfolio": lambda m5, ctx, s, e, cm=1.0: run_dedup_portfolio(m5, ctx, [("F01_FROZEN_V41_S1", True, True), (track_e_fid, True, True)], s, e, max_concurrent=1, cost_mult=cm),
    }

    tracks_out = {}
    for tname, rfn in track_runners.items():
        sp, all_tr = _eval_split_pack(rfn, m5_hist, ctx_hist, m5_bq, ctx_bq)
        for tr in all_tr:
            tr["track"] = tname
        export_trades_csv(FINAL_RESULTS_DIR / f"{tname.lower()}_trades.csv", all_tr)

        # Cost stress (1.0x, 1.5x, 2.0x) on POOLED_OOS
        cost_stress = {}
        for cm in (1.0, 1.5, 2.0):
            oos_cm = []
            for _sn, sdt, edt in SPLITS[1:]:
                _, t_cm = rfn(m5_hist, ctx_hist, sdt, edt, cm=cm)
                oos_cm.extend(t_cm)
            m_cm = summarize_trades(oos_cm)
            cost_stress[f"{cm:.1f}x"] = {"n": m_cm["filled_trades"], "wr_pct": m_cm["win_rate_pct"], "pf": m_cm["profit_factor"], "net_r": m_cm["net_r"], "max_dd_r": m_cm["max_dd_r"]}
        sp["COST_STRESS_POOLED_OOS"] = cost_stress
        if tname == "Track_E_Extra_Sleeve":
            sp["sleeve_id"] = track_e_fid
            sp["qualification_status"] = track_e_status
        tracks_out[tname] = sp

    # Attach actual live Ollama FROZEN_UNSEEN metrics into Track D reference if available
    ai_json = FINAL_RESULTS_DIR / "role_ablation_and_ai.json"
    if ai_json.exists():
        ai_doc = json.loads(ai_json.read_text(encoding="utf-8"))
        tracks_out["Track_D_Ollama_Unseen_Live"] = ai_doc.get("ollama_unseen_eval")

    # Parameter sensitivity (+/-15% around Track C R5+E4 params) on IS & POOLED_OOS
    param_sens = {}
    sens_cases = [
        ("baseline", {}, {}),
        ("tighter_-15pct", {"max_ema_dist": 1.87, "min_opp_r": 0.63, "max_rng_atr": 2.21}, {"retrace_atr": 0.255, "retrace_body": 0.212}),
        ("looser_+15pct", {"max_ema_dist": 2.53, "min_opp_r": 0.47, "max_rng_atr": 2.99}, {"retrace_atr": 0.345, "retrace_body": 0.288}),
    ]
    for cname, rkw, ekw in sens_cases:
        m_is, _ = run_sleeve(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", "2025-05-01", "2026-02-05", use_r5=True, use_e4=True, tp_mode="PARTIAL_BE", r5_kwargs=rkw, e4_kwargs=ekw)
        oos_s = []
        for _sn, sdt, edt in SPLITS[1:]:
            _, tr_s = run_sleeve(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", sdt, edt, use_r5=True, use_e4=True, tp_mode="PARTIAL_BE", r5_kwargs=rkw, e4_kwargs=ekw)
            oos_s.extend(tr_s)
        m_oos = summarize_trades(oos_s)
        param_sens[cname] = {
            "is_n": m_is["filled_trades"], "is_wr": m_is["win_rate_pct"], "is_pf": m_is["profit_factor"], "is_r": m_is["net_r"],
            "oos_n": m_oos["filled_trades"], "oos_wr": m_oos["win_rate_pct"], "oos_pf": m_oos["profit_factor"], "oos_r": m_oos["net_r"],
        }

    doc = {
        "refined_extra_families": refined_extras,
        "track_e_selected": track_e_fid,
        "track_e_status": track_e_status,
        "frequency_buckets": freq_results,
        "tracks": tracks_out,
        "track_c_param_sensitivity": param_sens,
    }
    (FINAL_RESULTS_DIR / "six_track_comparison.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")

    print("=== REFINED NON-S1 SLEEVES (R5+E4+PARTIAL_BE) ===")
    for fid, fd in refined_extras.items():
        mi, mo = fd["splits"]["IS_TRAIN"], fd["splits"]["POOLED_OOS"]
        print(f"  {fid:28s} | IS: N={mi['filled_trades']:3d} WR={mi['win_rate_pct']}% PF={mi['profit_factor']} R={mi['net_r']:+6.2f} | OOS: N={mo['filled_trades']:3d} WR={mo['win_rate_pct']}% PF={mo['profit_factor']} R={mo['net_r']:+6.2f} | qual={fd['qualified']}")

    print("\n=== DAILY FREQUENCY BUCKETS (IS vs POOLED OOS) ===")
    for bn, sp in freq_results.items():
        mi, mo = sp["IS_TRAIN"], sp["POOLED_OOS"]
        print(f"  {bn:24s} | IS: sig/d={mi['signals_per_day']:4.2f} N={mi['filled_trades']:4d} WR={mi['win_rate_pct']}% PF={mi['profit_factor']} R={mi['net_r']:+7.2f} | OOS: sig/d={mo['signals_per_day']:4.2f} N={mo['filled_trades']:4d} WR={mo['win_rate_pct']}% SL={mo['sl_hit_rate_pct']}% PF={mo['profit_factor']} R={mo['net_r']:+7.2f} DD={mo['max_dd_r']:5.2f} CostR={mo['total_cost_r']:6.2f}")

    print("\n=== 6-TRACK COMPARISON (IS vs POOLED OOS + MC + COST STRESS) ===")
    for tn, sp in tracks_out.items():
        if not isinstance(sp, dict) or "IS_TRAIN" not in sp:
            continue
        mi, mo, mc, cs = sp["IS_TRAIN"], sp["POOLED_OOS"], sp["MONTE_CARLO_POOLED_OOS"], sp["COST_STRESS_POOLED_OOS"]
        print(f"  {tn:26s} | IS: N={mi['filled_trades']:3d} WR={mi['win_rate_pct']}% PF={mi['profit_factor']} R={mi['net_r']:+6.2f} | OOS: N={mo['filled_trades']:3d} WR={mo['win_rate_pct']}% CI={mo['wilson_ci95_wr']} SL={mo['sl_hit_rate_pct']}% PF={mo['profit_factor']} R={mo['net_r']:+6.2f} Exp={mo['expectancy_r']} DD={mo['max_dd_r']:5.2f} MC95={mc['dd_95_r']} | 1.5xPF={cs['1.5x']['pf']} 2.0xPF={cs['2.0x']['pf']}")

    print("\n=== TRACK C PARAMETER SENSITIVITY ===")
    print(json.dumps(param_sens, indent=2))


if __name__ == "__main__":
    main()
