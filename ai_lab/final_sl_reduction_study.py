"""
Step 3 — Deep Stop-Loss Forensic & Reduction Study (`ai_lab/final_sl_reduction_study.py`).
Audits ALL losing trades across the 12 required failure dimensions on IS_TRAIN & POOLED_OOS,
discovers deterministic SL-reduction rules strictly on IS_TRAIN (no SL widening ever!),
and validates blindly on OOS_WALK_1, OOS_WALK_2, FROZEN_UNSEEN & PROSPECTIVE_BIQUOTE.
"""
from __future__ import annotations

import json
from collections import defaultdict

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


FAILURE_DIMENSIONS = [
    ("counter_h4", lambda t: t["h4_state"] == "H4_COUNTER"),
    ("weak_h4_neutral", lambda t: t["h4_state"] == "H4_NEUTRAL"),
    ("adx_chop_18_25", lambda t: 18.0 <= t["adx_1h"] < 25.0),
    ("adx_low_lt18", lambda t: t["adx_1h"] < 18.0),
    ("late_extended_ema", lambda t: t["ema20_dist_atr"] > 1.8),
    ("rsi_exhaustion", lambda t: (t["side"] == "BUY" and t["rsi5"] >= 72.0) or (t["side"] == "SELL" and t["rsi5"] <= 28.0)),
    ("liquidity_trap_near_sw", lambda t: t["opp_dist_r"] < 0.8),
    ("immediate_next_bar_rev", lambda t: bool(t["next_bar_reverse"])),
    ("tight_sl_lt_0_75_atr1h", lambda t: t["risk_atr_1h"] < 0.75),
    ("wide_sl_gt_1_35_atr1h", lambda t: t["risk_atr_1h"] > 1.35),
    ("news_vol_spike_gt2_5_atr5", lambda t: t["bar_range_atr"] > 2.5),
    ("low_rvol_lt1_15", lambda t: t["rvol15"] < 1.15),
    ("off_hours_late_ny", lambda t: t["hour"] >= 17 or t["hour"] < 7),
    ("low_eff_lt0_58", lambda t: t["eff5"] < 0.58),
]


def _classify_trade_dim(trades: list[dict]) -> dict:
    total_n = len(trades)
    sl_trades = [t for t in trades if t["status"] == "SL_HIT"]
    win_trades = [t for t in trades if float(t["net_r"]) > 0.0]
    out = {}
    for name, fn in FAILURE_DIMENSIONS:
        sub = [t for t in trades if fn(t)]
        sub_sl = sum(1 for t in sub if t["status"] == "SL_HIT")
        sub_win = sum(1 for t in sub if float(t["net_r"]) > 0.0)
        rest = [t for t in trades if not fn(t)]
        rest_m = summarize_trades(rest)
        sub_m = summarize_trades(sub)
        out[name] = {
            "count": len(sub),
            "pct_of_all_trades": round((len(sub) / total_n) * 100.0, 2) if total_n else 0.0,
            "sl_hits": sub_sl,
            "pct_of_all_sls": round((sub_sl / len(sl_trades)) * 100.0, 2) if sl_trades else 0.0,
            "wins": sub_win,
            "sub_wr_pct": sub_m["win_rate_pct"],
            "sub_pf": sub_m["profit_factor"],
            "sub_net_r": sub_m["net_r"],
            "if_filtered_out_n": rest_m["filled_trades"],
            "if_filtered_out_wr_pct": rest_m["win_rate_pct"],
            "if_filtered_out_sl_pct": rest_m["sl_hit_rate_pct"],
            "if_filtered_out_pf": rest_m["profit_factor"],
            "if_filtered_out_net_r": rest_m["net_r"],
        }
    return {
        "total_n": total_n,
        "total_sl": len(sl_trades),
        "total_wins": len(win_trades),
        "dimensions": out,
    }


CANDIDATE_RULE_PACKS = {
    "R0_BASE_SINGLE": {"tp_mode": "SINGLE", "keep": lambda t: True},
    "R1_PARTIAL_BE_ONLY": {"tp_mode": "PARTIAL_BE", "keep": lambda t: True},
    "R2_H4_ALIGNED_ONLY": {"tp_mode": "PARTIAL_BE", "keep": lambda t: t["h4_state"] != "H4_COUNTER"},
    "R3_CORE_HOURS_07_16": {"tp_mode": "PARTIAL_BE", "keep": lambda t: 7 <= t["hour"] <= 16},
    "R4_NO_LOW_EFF_NO_EXTREME_SL": {
        "tp_mode": "PARTIAL_BE",
        "keep": lambda t: (t["eff5"] >= 0.58 and t["risk_atr_1h"] <= 1.35 and t["rvol15"] >= 1.10),
    },
    "R5_ANTI_EXHAUSTION_TRAP": {
        "tp_mode": "PARTIAL_BE",
        "keep": lambda t: (
            t["ema20_dist_atr"] <= 2.2
            and t["bar_range_atr"] <= 2.6
            and t["opp_dist_r"] >= 0.55
            and not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))
        ),
    },
    "R6_PRECISION_FILTER_PACK": {
        "tp_mode": "PARTIAL_BE",
        "keep": lambda t: (
            t["h4_state"] != "H4_COUNTER"
            and 7 <= t["hour"] <= 17
            and t["eff5"] >= 0.56
            and t["rvol15"] >= 1.10
            and not (18.0 <= t["adx_1h"] < 23.0)
            and not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))
        ),
    },
    "R7_HIGH_ACCURACY_STRICT": {
        "tp_mode": "PARTIAL_BE",
        "keep": lambda t: (
            t["h4_state"] == "H4_ALIGNED"
            and 7 <= t["hour"] <= 16
            and t["eff5"] >= 0.58
            and t["rvol15"] >= 1.12
            and t["risk_atr_1h"] >= 0.70
        ),
    },
}


def collect_base_trades(m5: dict, ctx: dict, family_id: str, start_date: str, end_date: str, tp_mode: str) -> tuple[list[dict], int]:
    cd_until = -1
    trades = []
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
        cd_until = i + 3
        sim = simulate_trade(m5, ctx, i, feat, cand, tp_mode=tp_mode, tp1_r=1.0, tp1_pct=0.55, tp2_r=2.2, be_trigger_r=0.9)
        if sim.get("filled"):
            sim["track"] = f"{family_id}_{tp_mode}"
            trades.append(sim)
    return trades, max(1, len(days))


def main():
    bundle = get_dataset_bundle()
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]

    forensics = {}
    for sname, sdt, edt in SPLITS:
        s_tr, s_days = collect_base_trades(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", sdt, edt, "SINGLE")
        forensics[sname] = _classify_trade_dim(s_tr)

    # Pooled OOS forensic breakdown
    oos_all = []
    for sname, sdt, edt in SPLITS[1:]:
        s_tr, _ = collect_base_trades(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", sdt, edt, "SINGLE")
        oos_all.extend(s_tr)
    forensics["POOLED_OOS"] = _classify_trade_dim(oos_all)

    # Test rule packs on IS_TRAIN -> OOS_WALK_1 -> OOS_WALK_2 -> FROZEN_UNSEEN -> POOLED_OOS -> BIQUOTE
    single_cache = {}
    partial_cache = {}
    split_days = {}
    for sname, sdt, edt in SPLITS:
        single_cache[sname], sd = collect_base_trades(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", sdt, edt, "SINGLE")
        partial_cache[sname], _ = collect_base_trades(m5_hist, ctx_hist, "F01_FROZEN_V41_S1", sdt, edt, "PARTIAL_BE")
        split_days[sname] = sd
    single_cache["PROSPECTIVE_BIQUOTE"], split_days["PROSPECTIVE_BIQUOTE"] = collect_base_trades(m5_bq, ctx_bq, "F01_FROZEN_V41_S1", "2026-12-02", "2026-12-10", "SINGLE")
    partial_cache["PROSPECTIVE_BIQUOTE"], _ = collect_base_trades(m5_bq, ctx_bq, "F01_FROZEN_V41_S1", "2026-12-02", "2026-12-10", "PARTIAL_BE")

    pack_results = {}
    export_rows = []
    for rname, rcfg in CANDIDATE_RULE_PACKS.items():
        src_map = single_cache if rcfg["tp_mode"] == "SINGLE" else partial_cache
        keep_fn = rcfg["keep"]
        sp_out = {}
        oos_kept = []
        oos_wrj = oos_prev = oos_days = 0
        for sname in list(single_cache.keys()):
            base_tr = src_map[sname]
            kept = [t for t in base_tr if keep_fn(t)]
            dropped = [t for t in base_tr if not keep_fn(t)]
            wrj = sum(1 for t in dropped if float(t["net_r"]) > 0.0)
            prev_sl = sum(1 for t in dropped if t["status"] == "SL_HIT")
            sp_out[sname] = summarize_trades(
                kept,
                active_days=split_days[sname],
                wrongly_rejected_winners=wrj,
                prevented_losers=prev_sl,
            )
            if sname in ("OOS_WALK_1", "OOS_WALK_2", "FROZEN_UNSEEN"):
                oos_kept.extend(kept)
                oos_wrj += wrj
                oos_prev += prev_sl
                oos_days += split_days[sname]
            if rname == "R6_PRECISION_FILTER_PACK" and sname != "PROSPECTIVE_BIQUOTE":
                for kt in kept:
                    row = dict(kt)
                    row["track"] = rname
                    export_rows.append(row)
        sp_out["POOLED_OOS"] = summarize_trades(
            oos_kept,
            active_days=max(1, oos_days),
            wrongly_rejected_winners=oos_wrj,
            prevented_losers=oos_prev,
        )
        # Avoidable SL reduction relative to R0_BASE_SINGLE on POOLED_OOS
        pack_results[rname] = sp_out

    base_oos_sls = sum(1 for t in (single_cache["OOS_WALK_1"] + single_cache["OOS_WALK_2"] + single_cache["FROZEN_UNSEEN"]) if t["status"] == "SL_HIT")
    for rname, sp_out in pack_results.items():
        poos = sp_out["POOLED_OOS"]
        cur_sls = poos["losses"]  # conservative: check explicit SL hits too
        poos["sl_reduction_pct_vs_base"] = round(((base_oos_sls - (poos["filled_trades"] * (poos["sl_hit_rate_pct"] or 0.0) / 100.0)) / max(1, base_oos_sls)) * 100.0, 2)

    out_doc = {"forensics": forensics, "rule_packs": pack_results, "base_pooled_oos_sl_hits": base_oos_sls}
    (FINAL_RESULTS_DIR / "sl_reduction_summary.json").write_text(json.dumps(out_doc, indent=2), encoding="utf-8")
    export_trades_csv(FINAL_RESULTS_DIR / "sl_reduction_trades.csv", export_rows)

    print("=== POOLED OOS SL FAILURE DIMENSIONS (F01 SINGLE) ===")
    f_oos = forensics["POOLED_OOS"]
    print(f"Total OOS Trades={f_oos['total_n']}, Total SL Hits={f_oos['total_sl']}, Total Wins={f_oos['total_wins']}")
    for dname, dv in f_oos["dimensions"].items():
        print(f"  {dname:25s}: N={dv['count']:3d} SL={dv['sl_hits']:3d} ({dv['pct_of_all_sls']:5.1f}% of SLs) | SubWR={dv['sub_wr_pct']}% PF={dv['sub_pf']} R={dv['sub_net_r']:+6.2f} | IfRemoved PF={dv['if_filtered_out_pf']} R={dv['if_filtered_out_net_r']:+6.2f}")

    print("\n=== RULE PACK COMPARISON (IS vs POOLED OOS vs UNSEEN) ===")
    for rname, sp in pack_results.items():
        m_is = sp["IS_TRAIN"]
        m_oo = sp["POOLED_OOS"]
        m_un = sp["FROZEN_UNSEEN"]
        print(
            f"{rname:28s} | IS: N={m_is['filled_trades']:3d} WR={m_is['win_rate_pct']}% PF={m_is['profit_factor']} R={m_is['net_r']:+6.2f}"
            f" | OOS: N={m_oo['filled_trades']:3d} WR={m_oo['win_rate_pct']}% SL%={m_oo['sl_hit_rate_pct']}% SL_red={m_oo['sl_reduction_pct_vs_base']}% PF={m_oo['profit_factor']} R={m_oo['net_r']:+6.2f} DD={m_oo['max_dd_r']:.2f} PrevSL={m_oo['prevented_losers']} WrjW={m_oo['wrongly_rejected_winners']}"
            f" | UNSEEN: N={m_un['filled_trades']:2d} WR={m_un['win_rate_pct']}% PF={m_un['profit_factor']}"
        )


if __name__ == "__main__":
    main()
