"""
Step 5 — 10-Role Validation Ablation & Real Connected Ollama (`qwen2.5:1.5b`) Trading Contribution
(`ai_lab/final_role_and_ai_ablation.py`).
Evaluates:
  1. Independent contribution of ALL 10 pre-signal validation roles (individual gate + leave-one-out)
     across IS_TRAIN and POOLED_OOS.
  2. Live connected Ollama `qwen2.5:1.5b` (grounded by `deterministic_math_tools`) on ALL real
     FROZEN_UNSEEN trades (`N=28` unfiltered S1 + `N=7` R5+E4), measuring real approval/veto deltas,
     latency, schema fidelity, deterministic math accuracy, and AI vs deterministic trading contribution.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

from deterministic_math_tools import calc_position_risk_and_rr, verify_sl_tp_geometry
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

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = "qwen2.5:1.5b"

# 10 distinct pre-signal validation roles
ROLES_10 = [
    ("R01_MTF_H4_ALIGNED", "Multi-Timeframe Trend Alignment (H4 aligned, not counter-H4)", lambda t: t["h4_state"] == "H4_ALIGNED"),
    ("R02_MARKET_STRUCTURE", "Market Structure / Active Session Alignment (07-17 UTC)", lambda t: 7 <= t["hour"] <= 17),
    ("R03_LIQUIDITY_TRAP", "Liquidity & Structural Trap Filter (opp_dist >= 0.55R)", lambda t: t["opp_dist_r"] >= 0.55),
    ("R04_MOMENTUM_RSI", "Momentum & Exhaustion Filter (RSI not extreme >=74 / <=26)", lambda t: not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))),
    ("R05_RELATIVE_VOLUME", "Relative Volume Participation (RVOL15 >= 1.10)", lambda t: t["rvol15"] >= 1.10),
    ("R06_EMA_EXTENSION", "Entry Extension vs M5 EMA20 (dist <= 2.2 ATR5)", lambda t: t["ema20_dist_atr"] <= 2.2),
    ("R07_SL_TP_ATR_FIT", "SL Distance Quality vs H1 ATR (0.65..1.45 ATR1H)", lambda t: 0.65 <= t["risk_atr_1h"] <= 1.45),
    ("R08_BODY_EFFICIENCY", "False Breakout / Displacement Efficiency (eff5 >= 0.56)", lambda t: t["eff5"] >= 0.56),
    ("R09_NEWS_VOL_SPIKE", "News / Abnormal Candle Volatility Filter (range <= 2.6 ATR5)", lambda t: t["bar_range_atr"] <= 2.6),
    ("R10_ADX_REGIME_RISK", "Trend Regime Overall Risk Filter (not ADX 18-23 chop)", lambda t: not (18.0 <= t["adx_1h"] < 23.0)),
]


def _collect_s1_partial_e4(start_date: str, end_date: str) -> tuple[list[dict], int]:
    bundle = get_dataset_bundle()
    m5, ctx = bundle["m5_hist"], bundle["ctx_hist"]
    n = len(m5["close"])
    dates = ctx["dates"]
    cd_until = -1
    trades = []
    days = set()
    for i in range(250, n - 12):
        d = dates[i]
        if d < start_date or d > end_date:
            continue
        days.add(d)
        if i < cd_until:
            continue
        feat = bar_features(m5, ctx, i)
        if not feat:
            continue
        cand = detect_family_candidate("F01_FROZEN_V41_S1", m5, ctx, feat, i)
        if not cand:
            continue
        cd_until = i + 3
        pull = min(0.30 * feat["atr5"], 0.25 * feat["body"])
        cand["entry"] = round(feat["c"] - pull, 2) if cand["side"] == "BUY" else round(feat["c"] + pull, 2)
        cand["ot"] = "LIMIT"
        cand["lb"] = 4
        sim = simulate_trade(m5, ctx, i, feat, cand, tp_mode="PARTIAL_BE", tp1_r=1.0, tp1_pct=0.55, tp2_r=2.2, be_trigger_r=0.9)
        if sim.get("filled"):
            sim["track"] = "ROLE_BASE_E4"
            trades.append(sim)
    return trades, max(1, len(days))


def run_10_role_ablation() -> dict:
    is_tr, is_days = _collect_s1_partial_e4("2025-05-01", "2026-02-05")
    oos_tr = []
    oos_days = 0
    for _sn, s_dt, e_dt in SPLITS[1:]:
        tr, dy = _collect_s1_partial_e4(s_dt, e_dt)
        oos_tr.extend(tr)
        oos_days += dy

    base_is = summarize_trades(is_tr, active_days=is_days)
    base_oos = summarize_trades(oos_tr, active_days=oos_days)

    # Full 10-role composite vs core R5 subset
    def passes_all_10(t: dict) -> bool:
        return all(fn(t) for _, _, fn in ROLES_10)

    def passes_r5_only(t: dict) -> bool:
        return (
            t["opp_dist_r"] >= 0.55
            and not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))
            and t["ema20_dist_atr"] <= 2.2
            and t["bar_range_atr"] <= 2.6
        )

    individual = {}
    leave_one_out = {}

    full10_is = [t for t in is_tr if passes_all_10(t)]
    full10_oos = [t for t in oos_tr if passes_all_10(t)]
    full10_is_m = summarize_trades(full10_is, active_days=is_days)
    full10_oos_m = summarize_trades(full10_oos, active_days=oos_days)

    for rid, desc, fn in ROLES_10:
        # Individual: gate base S1 with ONLY this role
        kept_is = [t for t in is_tr if fn(t)]
        kept_oos = [t for t in oos_tr if fn(t)]
        drop_oos = [t for t in oos_tr if not fn(t)]
        prev_sl = sum(1 for t in drop_oos if t["status"] == "SL_HIT")
        wrj_win = sum(1 for t in drop_oos if float(t["net_r"]) > 0.0)
        mi = summarize_trades(kept_is, active_days=is_days)
        mo = summarize_trades(kept_oos, active_days=oos_days, wrongly_rejected_winners=wrj_win, prevented_losers=prev_sl)
        individual[rid] = {
            "description": desc,
            "is": mi,
            "pooled_oos": mo,
            "oos_delta_pf": round((mo["profit_factor"] or 0.0) - (base_oos["profit_factor"] or 0.0), 3),
            "oos_delta_net_r": round(mo["net_r"] - base_oos["net_r"], 2),
            "oos_delta_wr_pct": round((mo["win_rate_pct"] or 0.0) - (base_oos["win_rate_pct"] or 0.0), 2),
            "verdict": "HELPFUL" if (mo["net_r"] > base_oos["net_r"] and (mo["profit_factor"] or 0.0) >= (base_oos["profit_factor"] or 0.0)) else ("NEUTRAL" if abs(mo["net_r"] - base_oos["net_r"]) <= 0.5 else "HURTS_BY_OVER_FILTERING"),
        }

        # Leave-one-out from 10-role composite
        loo_oos = [t for t in oos_tr if all(f2(t) for r2, _, f2 in ROLES_10 if r2 != rid)]
        mloo = summarize_trades(loo_oos, active_days=oos_days)
        # Positive contribution means REMOVING it reduces PF or Net R
        leave_one_out[rid] = {
            "without_role_oos_n": mloo["filled_trades"],
            "without_role_oos_pf": mloo["profit_factor"],
            "without_role_oos_net_r": mloo["net_r"],
            "marginal_pf_contribution": round((full10_oos_m["profit_factor"] or 0.0) - (mloo["profit_factor"] or 0.0), 3),
            "marginal_net_r_contribution": round(full10_oos_m["net_r"] - mloo["net_r"], 2),
        }

    return {
        "baseline_unfiltered_is": base_is,
        "baseline_unfiltered_oos": base_oos,
        "full_10_role_is": full10_is_m,
        "full_10_role_oos": full10_oos_m,
        "r5_core_is": summarize_trades([t for t in is_tr if passes_r5_only(t)], active_days=is_days),
        "r5_core_oos": summarize_trades([t for t in oos_tr if passes_r5_only(t)], active_days=oos_days),
        "individual_roles": individual,
        "leave_one_out": leave_one_out,
    }


def _call_ollama_trade_gate(trade: dict) -> dict:
    """Grounded single-call local Ollama (qwen2.5:1.5b) trade risk validator with deterministic math context."""
    geom = verify_sl_tp_geometry(trade["side"], trade["entry"], trade["sl"], trade["tp"])
    math_ctx = calc_position_risk_and_rr(trade["side"], trade["entry"], trade["sl"], trade["tp"], extra_friction_usd=0.67)
    prompt = (
        "You are an institutional XAUUSD risk committee validator.\n"
        "Use ONLY the exact deterministic numbers provided below (never invent values).\n"
        f"Trade JSON: side={trade['side']}, session={trade['session']}, h4_state={trade['h4_state']}, "
        f"adx_1h={trade['adx_1h']}, rvol15={trade['rvol15']}, ema20_dist_atr={trade['ema20_dist_atr']}, "
        f"rsi5={trade['rsi5']}, opp_swing_dist_r={trade['opp_dist_r']}, bar_range_atr={trade['bar_range_atr']}, "
        f"risk_usd={geom['risk_usd']}, gross_rr={math_ctx.get('gross_rr')}, cost_r={math_ctx.get('cost_r')}.\n"
        "Reject ('VETO') ONLY if genuine high risk: ema20_dist_atr > 2.2 (chasing extended move) OR "
        "opp_swing_dist_r < 0.55 (immediate liquidity trap) OR bar_range_atr > 2.6 (news spike) OR "
        "(side=='BUY' and rsi5>=74) OR (side=='SELL' and rsi5<=26). Otherwise 'APPROVE'.\n"
        "Return strict compact JSON with keys: reason, verdict ('APPROVE' or 'VETO'), cited_risk_usd."
    )
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "format": "json",
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 140},
    }).encode("utf-8")
    t0 = time.perf_counter()
    req = urllib.request.Request(OLLAMA_URL, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        parsed = json.loads(raw.get("response") or "{}")
        verdict = str(parsed.get("verdict") or "").upper().strip()
        if verdict not in ("APPROVE", "VETO"):
            verdict = "APPROVE"
            schema_ok = False
        else:
            schema_ok = True
        cited = parsed.get("cited_risk_usd")
        math_ok = cited is not None and abs(float(cited) - float(geom["risk_usd"])) <= 0.05
        return {
            "ok": True,
            "schema_ok": schema_ok,
            "math_ok": math_ok,
            "verdict": verdict,
            "reason": str(parsed.get("reason") or "")[:140],
            "cited_risk_usd": cited,
            "expected_risk_usd": geom["risk_usd"],
            "latency_ms": dt_ms,
        }
    except Exception as e:
        return {
            "ok": False,
            "schema_ok": False,
            "math_ok": False,
            "verdict": "APPROVE",
            "reason": f"OLLAMA_ERROR:{e}",
            "cited_risk_usd": None,
            "expected_risk_usd": geom["risk_usd"],
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }


def run_live_ollama_unseen_eval() -> dict:
    # Unfiltered S1 + E4 on FROZEN_UNSEEN (2026-11-16..2026-12-01)
    unseen_tr, unseen_days = _collect_s1_partial_e4("2026-11-16", "2026-12-01")
    ai_rows = []
    det_r5_kept = []
    ai_kept = []
    ai_veto_sl = ai_veto_win = 0
    latencies = []
    schema_oks = 0
    math_oks = 0

    for t in unseen_tr:
        det_pass = (
            t["opp_dist_r"] >= 0.55
            and not ((t["side"] == "BUY" and t["rsi5"] >= 74.0) or (t["side"] == "SELL" and t["rsi5"] <= 26.0))
            and t["ema20_dist_atr"] <= 2.2
            and t["bar_range_atr"] <= 2.6
        )
        res = _call_ollama_trade_gate(t)
        latencies.append(res["latency_ms"])
        if res["schema_ok"]:
            schema_oks += 1
        if res["math_ok"]:
            math_oks += 1
        if det_pass:
            det_r5_kept.append(t)
        if res["verdict"] == "APPROVE":
            ai_kept.append(t)
        else:
            if t["status"] == "SL_HIT":
                ai_veto_sl += 1
            elif float(t["net_r"]) > 0:
                ai_veto_win += 1
        ai_rows.append({
            "date": t["date"],
            "created_utc": t["created_utc"],
            "side": t["side"],
            "entry": t["entry"],
            "sl": t["sl"],
            "risk_usd": t["risk_usd"],
            "status": t["status"],
            "net_r": t["net_r"],
            "ema20_dist_atr": t["ema20_dist_atr"],
            "opp_dist_r": t["opp_dist_r"],
            "rsi5": t["rsi5"],
            "det_r5_verdict": "APPROVE" if det_pass else "VETO",
            "ollama_verdict": res["verdict"],
            "matches_det_r5": ("APPROVE" if det_pass else "VETO") == res["verdict"],
            "schema_ok": res["schema_ok"],
            "math_ok": res["math_ok"],
            "latency_ms": res["latency_ms"],
            "ollama_reason": res["reason"],
        })

    base_m = summarize_trades(unseen_tr, active_days=unseen_days)
    det_m = summarize_trades(det_r5_kept, active_days=unseen_days)
    ai_m = summarize_trades(ai_kept, active_days=unseen_days, wrongly_rejected_winners=ai_veto_win, prevented_losers=ai_veto_sl)
    n_tot = max(1, len(unseen_tr))
    agree_cnt = sum(1 for r in ai_rows if r["matches_det_r5"])

    import csv
    csv_path = FINAL_RESULTS_DIR / "ai_trade_decisions.csv"
    if ai_rows:
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(ai_rows[0].keys()))
            w.writeheader()
            w.writerows(ai_rows)

    return {
        "model": OLLAMA_MODEL,
        "unseen_candidates_evaluated": len(unseen_tr),
        "schema_valid_pct": round((schema_oks / n_tot) * 100.0, 2),
        "math_grounding_accuracy_pct": round((math_oks / n_tot) * 100.0, 2),
        "agreement_with_deterministic_r5_pct": round((agree_cnt / n_tot) * 100.0, 2),
        "avg_latency_ms": round(sum(latencies) / n_tot, 1),
        "max_latency_ms": max(latencies) if latencies else 0.0,
        "baseline_unseen_e4_all": base_m,
        "deterministic_track_c_unseen": det_m,
        "ollama_track_d_unseen": ai_m,
        "delta_ai_vs_unfiltered_base": {
            "delta_n": ai_m["filled_trades"] - base_m["filled_trades"],
            "delta_wr_pct": round((ai_m["win_rate_pct"] or 0.0) - (base_m["win_rate_pct"] or 0.0), 2),
            "delta_pf": round((ai_m["profit_factor"] or 0.0) - (base_m["profit_factor"] or 0.0), 3),
            "delta_net_r": round(ai_m["net_r"] - base_m["net_r"], 2),
        },
        "delta_ai_vs_det_track_c": {
            "delta_n": ai_m["filled_trades"] - det_m["filled_trades"],
            "delta_wr_pct": round((ai_m["win_rate_pct"] or 0.0) - (det_m["win_rate_pct"] or 0.0), 2),
            "delta_net_r": round(ai_m["net_r"] - det_m["net_r"], 2),
        },
    }


def main():
    ablation = run_10_role_ablation()
    ollama_eval = run_live_ollama_unseen_eval()
    doc = {"ten_role_ablation": ablation, "ollama_unseen_eval": ollama_eval}
    (FINAL_RESULTS_DIR / "role_ablation_and_ai.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")

    print("=== 10-ROLE INDIVIDUAL GATING ON S1_PARTIAL_E4 (POOLED OOS) ===")
    bo = ablation["baseline_unfiltered_oos"]
    print(f"BASE (No roles)      : N={bo['filled_trades']} WR={bo['win_rate_pct']}% PF={bo['profit_factor']} NetR={bo['net_r']:+.2f} DD={bo['max_dd_r']:.2f}")
    f10 = ablation["full_10_role_oos"]
    print(f"ALL 10 ROLES         : N={f10['filled_trades']} WR={f10['win_rate_pct']}% PF={f10['profit_factor']} NetR={f10['net_r']:+.2f} DD={f10['max_dd_r']:.2f}")
    r5c = ablation["r5_core_oos"]
    print(f"CORE R5 (4 roles)    : N={r5c['filled_trades']} WR={r5c['win_rate_pct']}% PF={r5c['profit_factor']} NetR={r5c['net_r']:+.2f} DD={r5c['max_dd_r']:.2f}")
    for rid, iv in ablation["individual_roles"].items():
        mo = iv["pooled_oos"]
        loo = ablation["leave_one_out"][rid]
        print(f"  {rid:20s} | N={mo['filled_trades']:3d} WR={mo['win_rate_pct']}% PF={mo['profit_factor']} (dPF={iv['oos_delta_pf']:+.3f}) NetR={mo['net_r']:+6.2f} (dR={iv['oos_delta_net_r']:+6.2f}) PrevSL={mo['prevented_losers']:3d} WrjW={mo['wrongly_rejected_winners']:3d} | LOO_dR={loo['marginal_net_r_contribution']:+5.2f} | {iv['verdict']}")

    print("\n=== REAL CONNECTED OLLAMA qwen2.5:1.5b ON FROZEN_UNSEEN (2026-11-16..2026-12-01) ===")
    print(json.dumps({k: v for k, v in ollama_eval.items() if k != "baseline_unseen_e4_all"}, indent=2))
    print("UNFILTERED_UNSEEN:", ollama_eval["baseline_unseen_e4_all"])


if __name__ == "__main__":
    main()
