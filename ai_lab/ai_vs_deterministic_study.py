"""
4-Way Quantitative Attribution Study (`ai_lab/ai_vs_deterministic_study.py`):
Compares:
  A. Frozen Production Baseline (S1_M5_DISP_ACTIVE)
  B. Corrected Deterministic Filters WITHOUT LLM (attributes ADX veto removal strictly to deterministic rules)
  C. Deterministic Filters + Live Local Ollama Advisory Critique (qwen2.5:1.5b on STRICTLY_UNSEEN_HOLDOUT)
  D. Full Autonomous Multi-Agent Shadow System (AdversarialAnalyzer 11-dim + Live Ollama + Deterministic Cross-Check)

Uses strictly non-overlapping chronological datasets:
  - IS_TRAIN: 2025-05-01 .. 2026-02-05 (from 18M CSV)
  - OOS_WALK_1: 2026-02-06 .. 2026-08-01 (from 18M CSV)
  - OOS_WALK_2: 2026-08-02 .. 2026-11-15 (from 18M CSV — overlaps recent-40d pre-11/16, handled explicitly)
  - STRICTLY_UNSEEN_HOLDOUT: 2026-11-16 .. 2026-12-01 (from recent-40d >= 2026-11-16, 0% overlap with 18M)
Bid/Ask-correct friction (NO spread double counting): $0.30 active / $0.60 Asian spread + $0.37 slippage/comm.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

from paths import CSV_18M, CSV_40D, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from adversarial_analyzer import analyze_candidate_adversarial
from llm_client import LLMClient
from metrics_engine import compute_track_metrics
from research_10_signals_daily import (
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    load_m5_csv,
)


def _bid_ask_cost_r(ts_utc: int, risk: float) -> tuple[float, float]:
    """Spread baked into Bid/Ask once ($0.30 active / $0.60 Asian) + $0.37 slippage+comm (zero double counting)."""
    hr = datetime.fromtimestamp(ts_utc, tz=timezone.utc).hour
    spread = 0.30 if 7 <= hr <= 20 else 0.60
    cost_usd = spread + 0.37
    return cost_usd, cost_usd / max(0.5, risk)


def _simulate_causal_trade(m5, start_bar: int, side: str, entry: float, sl: float, tp: float, limit_bars: int):
    n = len(m5["close"])
    risk = abs(entry - sl)
    if risk < 1.50 or start_bar >= n - 1:
        return None
    filled_idx = None
    for k in range(start_bar, min(n, start_bar + max(1, limit_bars))):
        if m5["low"][k] <= entry <= m5["high"][k]:
            filled_idx = k
            break
    if filled_idx is None:
        return None
    cost_usd, cost_r = _bid_ask_cost_r(m5["time"][filled_idx], risk)
    max_hold = min(n, filled_idx + 72)
    for k in range(filled_idx, max_hold):
        lo, hi = m5["low"][k], m5["high"][k]
        # Ambiguity-safe conservative resolution: if BOTH SL and TP hit same M5 bar, count SL conservatively
        if side == "BUY":
            if lo <= sl:
                return round(-1.0 - cost_r, 4), k, "SL_HIT", cost_usd, cost_r
            if hi >= tp:
                return round(((tp - entry) / risk) - cost_r, 4), k, "TP_HIT", cost_usd, cost_r
        else:
            if hi >= sl:
                return round(-1.0 - cost_r, 4), k, "SL_HIT", cost_usd, cost_r
            if lo <= tp:
                return round(((entry - tp) / risk) - cost_r, 4), k, "TP_HIT", cost_usd, cost_r
    exit_c = m5["close"][max_hold - 1]
    raw_r = (exit_c - entry) / risk if side == "BUY" else (entry - exit_c) / risk
    return round(raw_r - cost_r, 4), max_hold - 1, "EXPIRED_CLOSED", cost_usd, cost_r


def run_window(m5, start_date: str, end_date: str, *, run_live_ollama: bool = False, cli: LLMClient | None = None):
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)

    days_set = set()
    tracks = ("A_FROZEN_BASELINE", "B0_PHASE2_NAIVE_ADX_VETO", "B_DET_CORRECTED_NO_LLM", "C_DET_PLUS_LLM_ADVISORY", "D_FULL_AUTONOMOUS_SHADOW")
    trades = {k: [] for k in tracks}
    cd = {k: -1 for k in tracks}
    ollama_veto_or_flag_count = 0
    ollama_contradictions = 0
    ollama_calls = 0

    for i in range(250, len(m5["close"]) - 12):
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d_str = dt.date().isoformat()
        if d_str < start_date or d_str > end_date:
            continue
        days_set.add(d_str)
        if not (7 <= dt.hour <= 20):
            continue
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        m5_slice = {k: m5[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
        if not cand:
            continue

        entry, sl, tp = float(cand["entry"]), float(cand["sl"]), float(cand["tp2"])
        sim = _simulate_causal_trade(m5, i + 1, cand["side"], entry, sl, tp, int(cand.get("limit_bars") or 4))
        if sim is None:
            continue
        net_r, exit_idx, st_lbl, cost_usd, cost_r = sim
        t_rec = {
            "id": i,
            "created_utc": dt.isoformat(),
            "closed_utc": datetime.fromtimestamp(m5["time"][exit_idx], tz=timezone.utc).isoformat(),
            "exit_idx": exit_idx,
            "status": st_lbl,
            "net_r": net_r,
            "fill_price": entry,
            "meta": {"cost_usd": cost_usd, "cost_r": cost_r},
        }

        # Track A: Frozen S1 baseline
        if i >= cd["A_FROZEN_BASELINE"]:
            trades["A_FROZEN_BASELINE"].append(t_rec)
            cd["A_FROZEN_BASELINE"] = exit_idx + 2

        # Track B: Deterministic safety + geometry + RVOL>=1.0 + cost/risk<=0.35 (ADX advisory-only)
        risk = abs(entry - sl)
        det_ok = (risk >= 1.50) and ((cost_usd / risk) <= 0.35) and (rvol15 >= 1.0)
        b0_ok = det_ok and (adx_1h >= 18.0)
        if i >= cd["B0_PHASE2_NAIVE_ADX_VETO"] and b0_ok:
            trades["B0_PHASE2_NAIVE_ADX_VETO"].append(t_rec)
            cd["B0_PHASE2_NAIVE_ADX_VETO"] = exit_idx + 2

        if i >= cd["B_DET_CORRECTED_NO_LLM"] and det_ok:
            trades["B_DET_CORRECTED_NO_LLM"].append(t_rec)
            cd["B_DET_CORRECTED_NO_LLM"] = exit_idx + 2

        # Track C & D: Run ACTUAL local Ollama + Adversarial cross-check on STRICTLY_UNSEEN_HOLDOUT
        llm_advisory_block = False
        full_shadow_ok = det_ok
        if run_live_ollama and det_ok and cli is not None and i >= min(cd["C_DET_PLUS_LLM_ADVISORY"], cd["D_FULL_AUTONOMOUS_SHADOW"]):
            ollama_calls += 1
            adv = analyze_candidate_adversarial(
                cand,
                {"atr_1h": atr_1h, "adx_1h": adx_1h, "h1_trend": h1_tr, "h4_trend": h4_tr, "spread": 0.30, "tick_age_sec": 0.5, "news_blocked": False, "emergency_stop": False, "data_quality_ok": True, "mid": entry, "m5": m5_slice},
                llm_client=cli,
                allow_llm=True,
            )
            if not adv["deterministic_verification"]["deterministic_cross_check_passed"]:
                ollama_contradictions += 1
            # In C, simulate trusting an advisory AI caution only if model explicitly outputs HIGH_RISK / AVOID
            txt_low = (adv.get("ai_synthesis") or "").lower()
            if "avoid" in txt_low or "do not take" in txt_low or "high risk" in txt_low:
                llm_advisory_block = True
                ollama_veto_or_flag_count += 1
            # In D (Full Autonomous Shadow with Deterministic Verification), mandatory safety & verified rules govern gate
            full_shadow_ok = adv["mandatory_safety_ok"] and det_ok

        if i >= cd["C_DET_PLUS_LLM_ADVISORY"] and det_ok and not llm_advisory_block:
            trades["C_DET_PLUS_LLM_ADVISORY"].append(t_rec)
            cd["C_DET_PLUS_LLM_ADVISORY"] = exit_idx + 2

        if i >= cd["D_FULL_AUTONOMOUS_SHADOW"] and full_shadow_ok:
            trades["D_FULL_AUTONOMOUS_SHADOW"].append(t_rec)
            cd["D_FULL_AUTONOMOUS_SHADOW"] = exit_idx + 2

    out = {"active_days": len(days_set), "start_date": start_date, "end_date": end_date, "tracks": {}}
    for tr in tracks:
        m = compute_track_metrics(trades[tr])
        m["signals_per_active_day"] = round(m["closed_trades"] / max(1, len(days_set)), 2)
        out["tracks"][tr] = m
    if run_live_ollama:
        out["ollama_eval_stats"] = {"calls": ollama_calls, "cautions_triggered": ollama_veto_or_flag_count, "contradictions_caught": ollama_contradictions}
    return out


def main():
    m5_18m = load_m5_csv(str(CSV_18M))
    m5_40d = load_m5_csv(str(CSV_40D))
    cli = LLMClient(model="qwen2.5:1.5b", timeout_sec=60.0)

    print("Running 4-way non-overlapping IS -> OOS1 -> OOS2 -> Unseen Holdout...")
    w_is = run_window(m5_18m, "2025-05-01", "2026-02-05", run_live_ollama=False)
    w_oos1 = run_window(m5_18m, "2026-02-06", "2026-08-01", run_live_ollama=False)
    w_oos2 = run_window(m5_18m, "2026-08-02", "2026-11-15", run_live_ollama=False)
    # Strictly unseen dates >= 2026-11-16 (zero overlap with 18M!) evaluated with REAL Ollama calls!
    w_unseen = run_window(m5_40d, "2026-11-16", "2026-12-01", run_live_ollama=True, cli=cli)

    doc = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "overlap_audit_note": "xauusd-m5-recent-40d.csv spans 2026-08-02..2026-12-01; rows <= 2026-11-15 overlap 18M CSV. Therefore ONLY >= 2026-11-16 is evaluated as STRICTLY_UNSEEN_HOLDOUT.",
        "IS_TRAIN_2025_05_to_2026_02_05": w_is,
        "OOS_WALK_1_2026_02_to_2026_08_01": w_oos1,
        "OOS_WALK_2_2026_08_to_2026_11_15": w_oos2,
        "STRICTLY_UNSEEN_HOLDOUT_2026_11_16_to_12_01": w_unseen,
    }
    p = LOGS_DIR / "ai_vs_deterministic.json"
    p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print("WROTE:", p)
    for nm, w in (("IS_TRAIN", w_is), ("OOS_WALK_1", w_oos1), ("OOS_WALK_2", w_oos2), ("UNSEEN_HOLDOUT", w_unseen)):
        print(f"=== {nm} ({w['active_days']}d) ===")
        for tk, m in w["tracks"].items():
            print(f"  {tk:26s}: N={m['closed_trades']:3d} PF={str(m['profit_factor']):>5s} ({m['profit_factor_label']}) Net={m['net_r']:+6.2f}R DD={m['max_dd_r']:5.2f}R")
    print("UNSEEN_OLLAMA_STATS:", w_unseen.get("ollama_eval_stats"))


if __name__ == "__main__":
    main()
