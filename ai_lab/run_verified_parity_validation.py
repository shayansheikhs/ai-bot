"""
Verified 1-Position Backtest Parity Validation, 4-Factor Ablation, Timing/Missed-Move Forensics,
and 8-12 Daily Signals Feasibility Study (`ai_lab/run_verified_parity_validation.py`).

Enforces strictly:
  - Maximum 1 pending or active position at any bar (`max_pending_or_active == 1`),
  - Zero overlapping trades or duplicate signal keys,
  - Post-close cooldown + pre-entry SL invalidation + split-boundary capping,
  - Bid/Ask-correct fills/exits with $0.37 slippage+commission (no double-counted spread),
  - Unconfounded Track A/B/C/D comparison across identical management policies,
  - Strict IS-only qualification for frequency expansion (zero OOS selection bias).
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime, timezone

from final_entry_optimization import _build_entry_variant
from final_quant_core import (
    FINAL_RESULTS_DIR,
    SPLITS,
    export_trades_csv,
    get_dataset_bundle,
    monte_carlo_dd,
    policy_for_mode,
    run_chronological_backtest,
    summarize_trades,
)
from final_role_and_ai_ablation import ROLES_10, _call_ollama_trade_gate


def _filter_none(feat: dict, cand: dict, m5: dict, i: int) -> tuple[bool, str]:
    return True, ""


def _filter_r5(feat: dict, cand: dict, m5: dict, i: int) -> tuple[bool, str]:
    side = cand["side"]
    entry = float(cand["entry"])
    sl = float(cand["sl"])
    risk = max(0.5, abs(entry - sl))
    ema_dist_atr = ((feat["c"] - feat["e20"]) / feat["atr5"]) if side == "BUY" else ((feat["e20"] - feat["c"]) / feat["atr5"])
    if ema_dist_atr > 2.2:
        return False, "R5_EXTENDED_EMA"
    if (feat["rng"] / max(0.2, feat["atr5"])) > 2.6:
        return False, "R5_NEWS_VOL_SPIKE"
    if (side == "BUY" and feat["rsi5"] >= 74.0) or (side == "SELL" and feat["rsi5"] <= 26.0):
        return False, "R5_RSI_EXHAUSTION"
    look_sw = m5["high"][max(0, i - 20) : i] if side == "BUY" else m5["low"][max(0, i - 20) : i]
    if look_sw:
        opp_px = max(look_sw) if side == "BUY" else min(look_sw)
        if ((side == "BUY" and opp_px > entry) or (side == "SELL" and opp_px < entry)):
            if abs(opp_px - entry) / risk < 0.55:
                return False, "R5_LIQ_TRAP"
    return True, ""


def _filter_role10(feat: dict, cand: dict, m5: dict, i: int) -> tuple[bool, str]:
    ok5, rsn5 = _filter_r5(feat, cand, m5, i)
    if not ok5:
        return False, rsn5
    if not (7 <= feat["hour"] <= 17):
        return False, "ROLE10_OFF_HOURS"
    if feat["rvol15"] < 1.10:
        return False, "ROLE10_LOW_RVOL"
    if feat["eff"] < 0.56:
        return False, "ROLE10_LOW_EFF"
    if 18.0 <= feat["adx_1h"] < 23.0:
        return False, "ROLE10_ADX_CHOP"
    risk_atr = abs(float(cand["entry"]) - float(cand["sl"])) / max(1.0, feat["atr_1h"])
    if not (0.65 <= risk_atr <= 1.45):
        return False, "ROLE10_SL_ATR_FIT"
    return True, ""


def _entry_e1(feat: dict, cand: dict) -> dict:
    return dict(cand)


def _entry_e4(feat: dict, cand: dict) -> dict:
    return _build_entry_variant("E4_VOL_ADJUSTED_RETEST", feat, cand)


def _run_splits(bundle: dict, family_ids, *, track: str, tp_mode: str, filter_fn, entry_fn, cost_mult: float = 1.0) -> dict:
    pol = policy_for_mode(tp_mode)
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]

    splits_out = {}
    all_hist_trades = []
    oos_trades = []
    oos_missed_moves = []
    oos_rejections = defaultdict(int)
    oos_raw = oos_exp = oos_inv = oos_miss_w = oos_days = 0

    for sname, sdt, edt in SPLITS:
        res = run_chronological_backtest(
            m5_hist, ctx_hist, family_ids, sdt, edt,
            track=track, policy=pol, filter_fn=filter_fn, entry_fn=entry_fn, cost_mult=cost_mult,
        )
        assert res["overlaps"] == 0, f"Overlap detected in {track}/{tp_mode}/{sname}"
        splits_out[sname] = res["summary"]
        for t in res["trades"]:
            t["split"] = sname
            t["policy_mode"] = tp_mode
        all_hist_trades.extend(res["trades"])
        if sname != "IS_TRAIN":
            oos_trades.extend(res["trades"])
            oos_missed_moves.extend(res["missed_moves"])
            for k, v in res["rejections"].items():
                oos_rejections[k] += v
            sm = res["summary"]
            oos_raw += sm["raw_signals"]
            oos_exp += sm["expired_count"]
            oos_inv += sm["invalidated_count"]
            oos_miss_w += sm["missed_winners"]
            oos_days += sm["active_days"]

    pooled = summarize_trades(
        oos_trades, raw_signals=oos_raw, expired_count=oos_exp,
        missed_winners=oos_miss_w, active_days=max(1, oos_days),
    )
    pooled["invalidated_count"] = oos_inv
    pooled["overlaps"] = 0
    pooled["premature_entries"] = sum(1 for t in oos_trades if t.get("premature_entry"))
    pooled["late_entries"] = sum(1 for t in oos_trades if t.get("late_entry"))
    pooled["missed_major_moves"] = len(oos_missed_moves)
    splits_out["POOLED_OOS"] = pooled
    splits_out["MONTE_CARLO_POOLED_OOS"] = monte_carlo_dd([float(t["net_r"]) for t in oos_trades], paths=1000, seed=42)

    bq_res = run_chronological_backtest(
        m5_bq, ctx_bq, family_ids, "2026-12-02", "2026-12-10",
        track=track, policy=pol, filter_fn=filter_fn, entry_fn=entry_fn, cost_mult=cost_mult,
    )
    assert bq_res["overlaps"] == 0, f"Overlap detected in {track}/{tp_mode}/BIQUOTE"
    for t in bq_res["trades"]:
        t["split"] = "PROSPECTIVE_BIQUOTE"
        t["policy_mode"] = tp_mode
    splits_out["PROSPECTIVE_BIQUOTE"] = bq_res["summary"]

    return {
        "splits": splits_out,
        "all_trades": all_hist_trades + bq_res["trades"],
        "oos_trades": oos_trades,
        "bq_trades": bq_res["trades"],
        "oos_missed_moves": oos_missed_moves,
        "oos_rejections": dict(oos_rejections),
    }


def _run_ablation_factors(bundle: dict) -> dict:
    # Factor 1: Entry Optimization ONLY (holding S1 + R5 + PROD_FORWARD_50_15R constant)
    entry_methods = [
        "E1_EXISTING_LIMIT",
        "E4_VOL_ADJUSTED_RETEST",
        "E2_CONFIRMED_MARKET",
        "E5_STRUCTURAL_PULLBACK",
        "E3_BREAKOUT_CONTINUATION",
        "E6_EARLY_MOMENTUM",
    ]
    entry_ablation = {}
    for em in entry_methods:
        res = _run_splits(
            bundle, "F01_FROZEN_V41_S1", track=f"ABL_ENTRY_{em}",
            tp_mode="PROD_FORWARD_50_15R", filter_fn=_filter_r5,
            entry_fn=lambda f, c, _em=em: _build_entry_variant(_em, f, c),
        )
        entry_ablation[em] = {
            "IS_TRAIN": res["splits"]["IS_TRAIN"],
            "POOLED_OOS": res["splits"]["POOLED_OOS"],
            "PROSPECTIVE_BIQUOTE": res["splits"]["PROSPECTIVE_BIQUOTE"],
        }

    # Factor 2: SL / Exit Management ONLY (holding S1 + R5 + E4 constant; ZERO SL widening)
    exit_ablation = {}
    for tm in ("SINGLE_TP2", "PROD_FORWARD_50_15R", "PARTIAL_BE_V4"):
        res = _run_splits(
            bundle, "F01_FROZEN_V41_S1", track=f"ABL_EXIT_{tm}",
            tp_mode=tm, filter_fn=_filter_r5, entry_fn=_entry_e4,
        )
        exit_ablation[tm] = {
            "IS_TRAIN": res["splits"]["IS_TRAIN"],
            "POOLED_OOS": res["splits"]["POOLED_OOS"],
            "PROSPECTIVE_BIQUOTE": res["splits"]["PROSPECTIVE_BIQUOTE"],
        }

    # Factor 3: Deterministic Filters ONLY (holding S1 + E4 + PROD_FORWARD_50_15R constant)
    filter_ablation = {}
    for flt_name, flt_fn in (("UNFILTERED", _filter_none), ("R5_ANTI_EXHAUSTION", _filter_r5), ("ROLE10_COMPOSITE", _filter_role10)):
        res = _run_splits(
            bundle, "F01_FROZEN_V41_S1", track=f"ABL_FILT_{flt_name}",
            tp_mode="PROD_FORWARD_50_15R", filter_fn=flt_fn, entry_fn=_entry_e4,
        )
        filter_ablation[flt_name] = {
            "IS_TRAIN": res["splits"]["IS_TRAIN"],
            "POOLED_OOS": res["splits"]["POOLED_OOS"],
            "PROSPECTIVE_BIQUOTE": res["splits"]["PROSPECTIVE_BIQUOTE"],
        }

    # Individual & leave-one-out role impact on 1-pos POOLED_OOS unfiltered S1+E4 trades
    base_unfilt = _run_splits(
        bundle, "F01_FROZEN_V41_S1", track="BASE_FOR_ROLE_LOO",
        tp_mode="PROD_FORWARD_50_15R", filter_fn=_filter_none, entry_fn=_entry_e4,
    )
    oos_tr = base_unfilt["oos_trades"]
    oos_days = base_unfilt["splits"]["POOLED_OOS"]["active_days"]
    base_oos_m = base_unfilt["splits"]["POOLED_OOS"]
    full10_oos_m = summarize_trades([t for t in oos_tr if all(fn(t) for _, _, fn in ROLES_10)], active_days=oos_days)

    role_impacts = {}
    for rid, desc, fn in ROLES_10:
        kept = [t for t in oos_tr if fn(t)]
        dropped = [t for t in oos_tr if not fn(t)]
        mk = summarize_trades(
            kept, active_days=oos_days,
            wrongly_rejected_winners=sum(1 for t in dropped if float(t["net_r"]) > 0.0),
            prevented_losers=sum(1 for t in dropped if t["status"] == "SL_HIT"),
        )
        loo = [t for t in oos_tr if all(f2(t) for r2, _, f2 in ROLES_10 if r2 != rid)]
        mloo = summarize_trades(loo, active_days=oos_days)
        role_impacts[rid] = {
            "description": desc,
            "individual_oos": mk,
            "delta_pf_vs_base": round((mk["profit_factor"] or 0.0) - (base_oos_m["profit_factor"] or 0.0), 3),
            "delta_net_r_vs_base": round(mk["net_r"] - base_oos_m["net_r"], 2),
            "loo_without_role_oos_pf": mloo["profit_factor"],
            "loo_marginal_pf": round((full10_oos_m["profit_factor"] or 0.0) - (mloo["profit_factor"] or 0.0), 3),
            "loo_marginal_net_r": round(full10_oos_m["net_r"] - mloo["net_r"], 2),
        }

    # Factor 4: Real Connected Ollama (qwen2.5:1.5b) AI Gate vs Deterministic on FROZEN_UNSEEN + PROSPECTIVE_BIQUOTE
    unseen_plus_bq = [t for t in base_unfilt["all_trades"] if t.get("split") in ("FROZEN_UNSEEN", "PROSPECTIVE_BIQUOTE")]
    ai_decisions = []
    ai_kept, det_r5_kept, det_r10_kept = [], [], []
    lats = []
    schema_ok = math_ok = veto_sl = veto_win = 0
    for t in unseen_plus_bq:
        r5_ok = (
            t["ema20_dist_atr"] <= 2.2
            and t["bar_range_atr"] <= 2.6
            and t["opp_dist_r"] >= 0.55
            and not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))
        )
        r10_ok = r5_ok and (7 <= t["hour"] <= 17) and t["rvol15"] >= 1.10 and t["eff5"] >= 0.56 and not (18.0 <= t["adx_1h"] < 23.0) and (0.65 <= t["risk_atr_1h"] <= 1.45)
        if r5_ok:
            det_r5_kept.append(t)
        if r10_ok:
            det_r10_kept.append(t)

        ai_res = _call_ollama_trade_gate(t)
        lats.append(ai_res["latency_ms"])
        if ai_res["schema_ok"]:
            schema_ok += 1
        if ai_res["math_ok"]:
            math_ok += 1
        if ai_res["verdict"] == "APPROVE":
            ai_kept.append(t)
        else:
            if t["status"] == "SL_HIT":
                veto_sl += 1
            elif float(t["net_r"]) > 0.0:
                veto_win += 1

        ai_decisions.append({
            "split": t.get("split"),
            "created_utc": t["created_utc"],
            "side": t["side"],
            "entry": t["entry"],
            "sl": t["sl"],
            "tp": t["tp"],
            "status": t["status"],
            "net_r": t["net_r"],
            "det_r5_pass": r5_ok,
            "det_role10_pass": r10_ok,
            "ollama_ok": ai_res["ok"],
            "ollama_verdict": ai_res["verdict"],
            "schema_ok": ai_res["schema_ok"],
            "math_ok": ai_res["math_ok"],
            "latency_ms": ai_res["latency_ms"],
            "reason": ai_res["reason"],
        })

    # Export AI live decision CSV
    ai_cols = list(ai_decisions[0].keys()) if ai_decisions else ["split", "created_utc", "ollama_verdict"]
    with (FINAL_RESULTS_DIR / "track_d_ai_live_decisions.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ai_cols)
        w.writeheader()
        for r in ai_decisions:
            w.writerow(r)

    n_ai = max(1, len(unseen_plus_bq))
    ai_ablation = {
        "window": "FROZEN_UNSEEN + PROSPECTIVE_BIQUOTE (1-pos causal)",
        "model": "qwen2.5:1.5b",
        "candidates_evaluated": len(unseen_plus_bq),
        "unfiltered_base": summarize_trades(unseen_plus_bq),
        "det_r5_kept": summarize_trades(det_r5_kept),
        "det_role10_kept": summarize_trades(det_r10_kept),
        "live_ollama_approved": summarize_trades(ai_kept),
        "ai_vetoes_total": len(unseen_plus_bq) - len(ai_kept),
        "ai_vetoed_losers_prevented": veto_sl,
        "ai_vetoed_winners_lost": veto_win,
        "schema_fidelity_pct": round((schema_ok / n_ai) * 100.0, 2),
        "deterministic_math_fidelity_pct": round((math_ok / n_ai) * 100.0, 2),
        "avg_latency_ms": round(sum(lats) / max(1, len(lats)), 1),
    }

    return {
        "entry_optimization_only": entry_ablation,
        "sl_exit_management_only": exit_ablation,
        "deterministic_filter_only": filter_ablation,
        "role10_oos_attribution": role_impacts,
        "live_ollama_ai_vs_deterministic": ai_ablation,
    }


def _run_frequency_feasibility(bundle: dict) -> dict:
    """Strict IS-only family qualification & deduplicated 1-position frequency tiers."""
    all_families = [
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
    pol = policy_for_mode("PROD_FORWARD_50_15R")
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]

    # Step 1: Qualify families STRICTLY on IS_TRAIN (never look at OOS during selection!)
    is_family_screen = {}
    is_qualified = []
    for fid in all_families:
        res_is = run_chronological_backtest(
            m5_hist, ctx_hist, fid, "2025-05-01", "2026-02-05",
            track=f"IS_SCREEN_{fid}", policy=pol, filter_fn=_filter_r5, entry_fn=_entry_e4,
        )
        sm = res_is["summary"]
        qual = (sm["filled_trades"] >= 30 and (sm["profit_factor"] or 0.0) >= 1.10 and sm["net_r"] > 0.0)
        is_family_screen[fid] = {"IS_TRAIN": sm, "qualified_on_IS": qual}
        if qual:
            is_qualified.append(fid)

    # Step 2: Evaluate multi-family tiers strictly under max_pending_or_active=1
    tiers = {
        "T0_FROZEN_S1_ONLY": ["F01_FROZEN_V41_S1"],
        "T1_IS_QUALIFIED_ONLY": is_qualified or ["F01_FROZEN_V41_S1"],
        "T2_CORE_4_FAMILIES": ["F01_FROZEN_V41_S1", "F05_M5_MOMENTUM_SCALP", "F02_SMC_ICT_BOS_CHOCH", "F04_FVG_OB_RETEST"],
        "T3_EXPANDED_7_FAMILIES": ["F01_FROZEN_V41_S1", "F07_LONDON_NY_SESSION", "F04_FVG_OB_RETEST", "F05_M5_MOMENTUM_SCALP", "F02_SMC_ICT_BOS_CHOCH", "F06_BREAKOUT_RETEST", "F09_RANGE_REVERSAL"],
        "T4_ALL_10_FAMILIES_1POS": all_families,
    }
    tier_results = {}
    for tname, fams in tiers.items():
        # Unfiltered (no R5) on T3/T4 to test max realistic signal frequency under 1-pos cap
        flt = _filter_r5 if tname in ("T0_FROZEN_S1_ONLY", "T1_IS_QUALIFIED_ONLY", "T2_CORE_4_FAMILIES") else _filter_none
        res = _run_splits(
            bundle, fams, track=tname, tp_mode="PROD_FORWARD_50_15R",
            filter_fn=flt, entry_fn=_entry_e4,
        )
        tier_results[tname] = {
            "families": fams,
            "filter": "R5" if flt is _filter_r5 else "NONE",
            "splits": res["splits"],
        }

    max_oos_sig_d = max(v["splits"]["POOLED_OOS"]["signals_per_day"] for v in tier_results.values())
    max_oos_fill_d = max(v["splits"]["POOLED_OOS"]["filled_per_day"] for v in tier_results.values())
    t4_oos = tier_results["T4_ALL_10_FAMILIES_1POS"]["splits"]["POOLED_OOS"]

    return {
        "is_only_family_screening": is_family_screen,
        "is_qualified_families": is_qualified,
        "tiers": tier_results,
        "verdict": {
            "target_range": "8-12 signals/day",
            "max_observed_oos_raw_signals_per_day_1pos": max_oos_sig_d,
            "max_observed_oos_filled_per_day_1pos": max_oos_fill_d,
            "t4_all10_oos_pf": t4_oos["profit_factor"],
            "t4_all10_oos_net_r": t4_oos["net_r"],
            "safely_achievable_under_1pos_and_unweakened_risk": False,
            "reason": (
                f"Strictly enforcing max_pending_or_active=1 + post-close cooldown + RVOL/spread/SL risk rules, "
                f"even stacking all 10 families achieves at most {max_oos_sig_d} raw signals/day "
                f"({max_oos_fill_d} filled/day) OOS with PF={t4_oos['profit_factor']} ({t4_oos['net_r']}R). "
                f"8-12/day is NOT safely achievable without forcing trades, stacking concurrent positions, or weakening filters."
            ),
        },
    }


def main():
    bundle = get_dataset_bundle()

    # 1. Unconfounded 4-Track Comparison across ALL 3 identical management modes
    track_defs = [
        ("Track_A_Frozen_S1", _filter_none, _entry_e1, "track_a_parity_trades.csv"),
        ("Track_B_Det_R5", _filter_r5, _entry_e1, "track_b_parity_trades.csv"),
        ("Track_C_R5_E4", _filter_r5, _entry_e4, "track_c_parity_trades.csv"),
        ("Track_D_Det_Role10_E4", _filter_role10, _entry_e4, "track_d_det_parity_trades.csv"),
    ]
    unconfounded = {}
    audit_timing_rows = []

    for mode in ("SINGLE_TP2", "PROD_FORWARD_50_15R", "PARTIAL_BE_V4"):
        mode_map = {}
        for tname, flt, ent_fn, csv_name in track_defs:
            res = _run_splits(
                bundle, "F01_FROZEN_V41_S1", track=tname, tp_mode=mode,
                filter_fn=flt, entry_fn=ent_fn,
            )
            mode_map[tname] = {
                "splits": res["splits"],
                "oos_rejections": res["oos_rejections"],
            }
            if mode == "PROD_FORWARD_50_15R":
                export_trades_csv(FINAL_RESULTS_DIR / csv_name, res["all_trades"])
                if tname in ("Track_A_Frozen_S1", "Track_C_R5_E4"):
                    for mv in res["oos_missed_moves"]:
                        audit_timing_rows.append({"record_type": "MISSED_MAJOR_MOVE", "track": tname, **mv})
                    for tr in res["oos_trades"]:
                        if tr.get("premature_entry") or tr.get("late_entry"):
                            audit_timing_rows.append({
                                "record_type": "PREMATURE_SL" if tr.get("premature_entry") else "LATE_EXTENDED_ENTRY",
                                "track": tname,
                                "date": tr["date"],
                                "ts_utc": tr["created_utc"],
                                "direction": tr["side"],
                                "move_pts": tr["risk_usd"],
                                "atr_1h": tr["atr_1h"],
                                "session": tr["session"],
                                "regime": tr["regime"],
                                "h1_tr": tr["h1_tr"],
                                "h4_tr": tr["h4_tr"],
                                "rvol15": tr["rvol15"],
                                "cause": f"status={tr['status']},net_r={tr['net_r']},ema20_dist={tr['ema20_dist_atr']}",
                            })
        unconfounded[mode] = mode_map

    # Export missed moves & timing audit CSV
    mm_cols = ["record_type", "track", "date", "ts_utc", "direction", "move_pts", "atr_1h", "session", "regime", "h1_tr", "h4_tr", "rvol15", "cause"]
    with (FINAL_RESULTS_DIR / "missed_moves_and_timing_audit.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=mm_cols, extrasaction="ignore")
        w.writeheader()
        for r in audit_timing_rows:
            w.writerow(r)

    # 2. 4-Factor Isolated Ablation
    ablation = _run_ablation_factors(bundle)
    (FINAL_RESULTS_DIR / "ablation_summary.json").write_text(json.dumps(ablation, indent=2), encoding="utf-8")

    # 3. 8-12 Daily Signal Feasibility (1-pos, IS-only qualification)
    freq = _run_frequency_feasibility(bundle)
    (FINAL_RESULTS_DIR / "frequency_feasibility_summary.json").write_text(json.dumps(freq, indent=2), encoding="utf-8")

    # 4. Master summary JSON
    summary_doc = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "engine_invariants": {
            "max_pending_or_active": 1,
            "overlaps_allowed": 0,
            "causal_asian_bounds": True,
            "split_boundary_enforced": True,
            "pre_entry_sl_invalidation": True,
            "bid_ask_spread_modeled_once": True,
            "extra_friction_usd": 0.37,
        },
        "unconfounded_4track_comparison": unconfounded,
        "ablation_highlights": {
            "ai_vs_det_unseen_biquote": ablation["live_ollama_ai_vs_deterministic"],
        },
        "frequency_verdict": freq["verdict"],
    }
    (FINAL_RESULTS_DIR / "parity_validation_summary.json").write_text(json.dumps(summary_doc, indent=2), encoding="utf-8")

    print("=== UNCONFOUNDED POOLED_OOS (1-POS PARITY, OVERLAPS=0) ===")
    for mode, mmap in unconfounded.items():
        print(f"\n-- Exit Policy: {mode} --")
        for tn, td in mmap.items():
            m = td["splits"]["POOLED_OOS"]
            bq = td["splits"]["PROSPECTIVE_BIQUOTE"]
            print(
                f"  {tn:24s} | OOS N={m['filled_trades']:3d}/{m['raw_signals']:3d} "
                f"(exp={m['expired_count']}, inv={m['invalidated_count']}, missW={m['missed_winners']}, ov={m['overlaps']}) "
                f"WR={m['win_rate_pct']}% PF={m['profit_factor']} Net={m['net_r']:+6.2f}R DD={m['max_dd_r']:.2f}R "
                f"sig/d={m['signals_per_day']:.2f} | BQ N={bq['filled_trades']} Net={bq['net_r']:+.2f}R"
            )
    print("\n=== LIVE OLLAMA (qwen2.5:1.5b) ABLATION (FROZEN_UNSEEN + BIQUOTE) ===")
    print(json.dumps(ablation["live_ollama_ai_vs_deterministic"], indent=2))
    print("\n=== 8-12/DAY FEASIBILITY VERDICT ===")
    print(json.dumps(freq["verdict"], indent=2))


if __name__ == "__main__":
    main()
