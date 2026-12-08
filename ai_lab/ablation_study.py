"""
Signal Validation Ablation Study (Strict IS -> OOS -> Held-Out 40D Anti-Leakage Protocol).
Features:
- Lists every individual REJECTED trade from Phase 1 RECENT_40D to diagnose root cause.
- Path-dependent cooldown simulation: when a candidate is rejected, cooldown does NOT lock subsequent bars.
- Individual single-filter ablations discovered on 18M_IS, verified on 18M_OOS, then audited on RECENT_40D.
- Role score Pearson correlation matrix to separate independent signals from duplicated filters.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from research_10_signals_daily import (
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    _simulate_trade_outcome,
    load_m5_csv,
    summarize_trades,
)


CONFIG_POLICIES = (
    "BASELINE_SAFETY_ONLY",          # Frozen S1 + mandatory safety/spread/RVOL/SL invariants only
    "PHASE1_10ROLE_STRICT",          # Phase 1 rule: Role 1 ADX>=16 + eff>=0.50 + RVOL>=1.0 + adverse<0.60
    "ABLATE_NO_ADX_GATE",            # Remove ADX>=16 veto (make ADX advisory)
    "ADD_STRICT_H4_ALIGN_VETO",      # Veto unless H4 == BULL/BEAR aligned (no H1 fallback)
    "ADD_RVOL_115_VETO",             # Tighten RVOL veto >= 1.15x
    "ADD_EFF_055_VETO",              # Tighten displacement candle efficiency >= 0.55
    "ADD_COST_RATIO_022_VETO",       # Veto if spread+friction > 22% of SL risk
    "ADVISORY_ONLY_NO_VETO",         # Scores logged only; zero vetoes beyond baseline
    "ALL_AGREE_STRICT_VETO",         # Require ALL heuristic checks (ADX>=16, RVOL>=1.15, Eff>=0.55, Cost<=0.22)
)


def evaluate_policy_gate(policy: str, feat: dict) -> tuple[bool, list[str]]:
    """Evaluate a candidate against a specific ablation filter policy cleanly."""
    reasons = []
    if feat["emergency_stop"] or feat["news_blocked"] or feat["spread"] > 0.80 or not feat["geometry_ok"]:
        return False, ["Mandatory safety/risk invariant failed"]

    if policy in ("BASELINE_SAFETY_ONLY", "ADVISORY_ONLY_NO_VETO"):
        return True, []

    if policy == "PHASE1_10ROLE_STRICT":
        if feat["adx_1h"] < 16.0 or feat["atr_1h"] < 4.0:
            reasons.append("Role1 ADX<16")
        if not feat["mtf_ok_fallback"]:
            reasons.append("Role2 MTF mismatch")
        if feat["rvol15"] < 1.0:
            reasons.append("Role3 RVOL<1.0")
        if feat["eff5"] < 0.50 or feat["exhaustion"]:
            reasons.append("Role5 Weak eff/exhaustion")
        if feat["cost_to_risk"] > 0.30:
            reasons.append("Role6 Cost/Risk>0.30")
        if feat["adverse_score"] >= 0.60:
            reasons.append("Role9 Adverse>=0.60")
    elif policy == "ABLATE_NO_ADX_GATE":
        if not feat["mtf_ok_fallback"]:
            reasons.append("Role2 MTF mismatch")
        if feat["rvol15"] < 1.0:
            reasons.append("Role3 RVOL<1.0")
        if feat["eff5"] < 0.50 or feat["exhaustion"]:
            reasons.append("Role5 Weak eff/exhaustion")
        if feat["cost_to_risk"] > 0.30:
            reasons.append("Role6 Cost/Risk>0.30")
        if feat["adverse_score"] >= 0.60:
            reasons.append("Role9 Adverse>=0.60")
    elif policy == "ADD_STRICT_H4_ALIGN_VETO":
        if not feat["aligned_h4"]:
            reasons.append("Strict H4 non-aligned")
    elif policy == "ADD_RVOL_115_VETO":
        if feat["rvol15"] < 1.15:
            reasons.append("RVOL<1.15")
    elif policy == "ADD_EFF_055_VETO":
        if feat["eff5"] < 0.55:
            reasons.append("Eff5<0.55")
    elif policy == "ADD_COST_RATIO_022_VETO":
        if feat["cost_to_risk"] > 0.22:
            reasons.append("Cost/Risk>0.22")
    elif policy == "ALL_AGREE_STRICT_VETO":
        if feat["adx_1h"] < 16.0:
            reasons.append("ADX<16")
        if feat["rvol15"] < 1.15:
            reasons.append("RVOL<1.15")
        if feat["eff5"] < 0.55 or feat["exhaustion"]:
            reasons.append("Eff<0.55")
        if feat["cost_to_risk"] > 0.22:
            reasons.append("Cost/Risk>0.22")

    return len(reasons) == 0, reasons


def run_path_dependent_ablation(m5, *, is_split: bool = False):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)

    active_days_all = sorted({datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat() for ts in m5["time"]})
    mid_day = active_days_all[len(active_days_all) // 2] if is_split and len(active_days_all) > 1 else None

    cooldown = {p: -1 for p in CONFIG_POLICIES}
    trades_by_policy = {p: [] for p in CONFIG_POLICIES}
    rejected_log_phase1 = []
    feature_rows_for_corr = []

    n = len(m5["close"])
    for i in range(250, n - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if not (7 <= dt.hour <= 20):
            continue
        c_h1 = m5_to_h1[i]
        c_m15 = m5_to_m15[i]
        c_h4 = m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue

        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 25.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        m5_slice = {
            "time": m5["time"][i - 15 : i + 1],
            "open": m5["open"][i - 15 : i + 1],
            "high": m5["high"][i - 15 : i + 1],
            "low": m5["low"][i - 15 : i + 1],
            "close": m5["close"][i - 15 : i + 1],
            "vol": m5["vol"][i - 15 : i + 1],
        }
        cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
        if not cand:
            continue

        entry = float(cand["entry"])
        sl = float(cand["sl"])
        tp = float(cand["tp2"])
        side = str(cand["side"])
        risk = abs(entry - sl)
        if risk <= 0:
            continue

        sim = _simulate_trade_outcome(m5, i + 1, side, entry, sl, tp, "LIMIT", int(cand.get("limit_bars") or 4), latency_shift=0)
        if sim is None:
            continue
        net_r, exit_idx = sim
        d_str = dt.date().isoformat()
        is_oos = bool(mid_day and d_str >= mid_day)

        aligned_h1 = (side == "BUY" and h1_tr == "BULL") or (side == "SELL" and h1_tr == "BEAR")
        aligned_h4 = (side == "BUY" and h4_tr == "BULL") or (side == "SELL" and h4_tr == "BEAR")
        mtf_ok_fallback = aligned_h4 or (h4_tr == "NEUTRAL" and aligned_h1)
        eff5 = float(cand.get("eff5") or 0.6)
        body5 = float(cand.get("body5") or 2.0)
        exhaustion = body5 > (1.8 * atr_1h) or eff5 < 0.45
        cost_to_risk = 0.67 / risk

        adverse = 0.0
        if h4_tr == "NEUTRAL":
            adverse += 0.15
        elif not aligned_h4:
            adverse += 0.45
        if rvol15 < 1.15:
            adverse += 0.20
        if cost_to_risk > 0.22:
            adverse += 0.25
        if eff5 < 0.55:
            adverse += 0.20
        if exhaustion:
            adverse += 0.30
        if adx_1h < 18.0:
            adverse += 0.20

        feat = {
            "emergency_stop": False,
            "news_blocked": False,
            "spread": 0.30,
            "geometry_ok": risk >= 1.50,
            "adx_1h": adx_1h,
            "atr_1h": atr_1h,
            "rvol15": rvol15,
            "eff5": eff5,
            "body5": body5,
            "exhaustion": exhaustion,
            "aligned_h4": aligned_h4,
            "mtf_ok_fallback": mtf_ok_fallback,
            "cost_to_risk": cost_to_risk,
            "adverse_score": round(min(1.0, adverse), 3),
        }

        if not is_oos:
            feature_rows_for_corr.append({
                "adx_1h": adx_1h,
                "atr_1h": atr_1h,
                "rvol15": rvol15,
                "eff5": eff5,
                "body5": body5,
                "cost_to_risk": cost_to_risk,
                "adverse_score": feat["adverse_score"],
                "net_r": net_r,
            })

        # Path-dependent cooldown tracking PER POLICY
        for pol in CONFIG_POLICIES:
            if i < cooldown[pol]:
                continue
            ok, reasons = evaluate_policy_gate(pol, feat)
            if ok:
                trades_by_policy[pol].append({"day": d_str, "is_oos": is_oos, "net_r": round(net_r, 4)})
                cooldown[pol] = exit_idx + 2
            elif pol == "PHASE1_10ROLE_STRICT" and not is_split:
                rejected_log_phase1.append({
                    "time_utc": dt.isoformat(),
                    "side": side,
                    "entry": round(entry, 2),
                    "sl": round(sl, 2),
                    "tp": round(tp, 2),
                    "risk_usd": round(risk, 2),
                    "adx_1h": round(adx_1h, 2),
                    "atr_1h": round(atr_1h, 2),
                    "rvol15": round(rvol15, 2),
                    "eff5": round(eff5, 3),
                    "cost_to_risk": round(cost_to_risk, 3),
                    "h4_trend": h4_tr,
                    "h1_trend": h1_tr,
                    "veto_reasons": reasons,
                    "actual_net_r": round(net_r, 3),
                })

    if not is_split:
        return {
            "active_days": len(active_days_all),
            "policies": {p: summarize_trades(trades_by_policy[p], len(active_days_all)) for p in CONFIG_POLICIES},
            "rejected_trades_detail": rejected_log_phase1,
        }

    is_days = sum(1 for d in active_days_all if d < mid_day)
    oos_days = sum(1 for d in active_days_all if d >= mid_day)
    return {
        "split_date_utc": mid_day,
        "IS": {p: summarize_trades([t for t in trades_by_policy[p] if not t["is_oos"]], is_days) for p in CONFIG_POLICIES},
        "OOS": {p: summarize_trades([t for t in trades_by_policy[p] if t["is_oos"]], oos_days) for p in CONFIG_POLICIES},
        "corr_matrix_18m_is": compute_pearson_matrix(feature_rows_for_corr),
    }


def compute_pearson_matrix(rows: list[dict]) -> dict:
    if len(rows) < 10:
        return {}
    cols = ["adx_1h", "atr_1h", "rvol15", "eff5", "cost_to_risk", "adverse_score", "net_r"]
    mat = {}
    for c1 in cols:
        mat[c1] = {}
        x = [r[c1] for r in rows]
        mx = sum(x) / len(x)
        sx = math.sqrt(sum((v - mx) ** 2 for v in x))
        for c2 in cols:
            y = [r[c2] for r in rows]
            my = sum(y) / len(y)
            sy = math.sqrt(sum((v - my) ** 2 for v in y))
            cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
            mat[c1][c2] = round(cov / (sx * sy), 3) if (sx > 1e-9 and sy > 1e-9) else 0.0
    return mat


def main():
    print("Running IS/OOS + Held-Out 40D Path-Dependent Ablation Study...")
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))

    res_18m = run_path_dependent_ablation(m5_18m, is_split=True)
    res_40d = run_path_dependent_ablation(m5_40d, is_split=False)

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": "Strict IS (<2026-02-06) -> OOS (>=2026-02-06) -> Untouched RECENT_40D with Path-Dependent Cooldown",
        "HISTORICAL_18M": res_18m,
        "RECENT_40D": res_40d,
    }
    out_p = LOGS_DIR / "ablation_study.json"
    out_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("WROTE:", out_p)
    for pol in CONFIG_POLICIES:
        print(
            f"{pol:28s} | 18M_IS PF={res_18m['IS'][pol]['profit_factor']:5.3f} Net={res_18m['IS'][pol]['net_r']:+6.2f}R "
            f"| 18M_OOS PF={res_18m['OOS'][pol]['profit_factor']:5.3f} Net={res_18m['OOS'][pol]['net_r']:+6.2f}R "
            f"| 40D PF={res_40d['policies'][pol]['profit_factor']:5.3f} Net={res_40d['policies'][pol]['net_r']:+6.2f}R"
        )
    print("REJECTED_DETAIL_COUNT:", len(res_40d["rejected_trades_detail"]))


if __name__ == "__main__":
    main()
