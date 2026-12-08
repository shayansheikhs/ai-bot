"""
Step 4 — Comprehensive 6-Method Entry Optimization Study (`ai_lab/final_entry_optimization.py`).
Compares all 6 entry methods on IDENTICAL signal triggers (both Frozen S1 & Track B R5 Anti-Exhaustion):
  1. E1_EXISTING_LIMIT (0.40 retracement inside trigger candle, 4-bar expiry)
  2. E4_VOL_ADJUSTED_RETEST (shallow 0.25*atr5 / 0.25*body pullback, 4-bar expiry)
  3. E2_CONFIRMED_MARKET (immediate next-bar open fill)
  4. E5_STRUCTURAL_PULLBACK (deep 0.65*body FVG/structure pullback, 5-bar expiry)
  5. E3_BREAKOUT_CONTINUATION (stop entry beyond trigger bar high/low +/- $0.10, 3-bar expiry)
  6. E6_EARLY_MOMENTUM (micro-pullback 0.12*body confirmation, 2-bar expiry)
"""
from __future__ import annotations

import json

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


ENTRY_METHODS = [
    "E1_EXISTING_LIMIT",
    "E4_VOL_ADJUSTED_RETEST",
    "E2_CONFIRMED_MARKET",
    "E5_STRUCTURAL_PULLBACK",
    "E3_BREAKOUT_CONTINUATION",
    "E6_EARLY_MOMENTUM",
]


def _passes_r5(feat: dict, cand: dict, m5: dict, i: int) -> bool:
    side = cand["side"]
    entry = float(cand["entry"])
    sl = float(cand["sl"])
    risk = max(0.5, abs(entry - sl))
    ema_dist_atr = ((feat["c"] - feat["e20"]) / feat["atr5"]) if side == "BUY" else ((feat["e20"] - feat["c"]) / feat["atr5"])
    bar_rng_atr = feat["rng"] / max(0.2, feat["atr5"])
    if ema_dist_atr > 2.2 or bar_rng_atr > 2.6:
        return False
    if (side == "BUY" and feat["rsi5"] >= 74.0) or (side == "SELL" and feat["rsi5"] <= 26.0):
        return False
    look_sw = m5["high"][max(0, i - 20) : i] if side == "BUY" else m5["low"][max(0, i - 20) : i]
    if look_sw:
        opp_px = max(look_sw) if side == "BUY" else min(look_sw)
        if ((side == "BUY" and opp_px > entry) or (side == "SELL" and opp_px < entry)):
            if abs(opp_px - entry) / risk < 0.55:
                return False
    return True


def _build_entry_variant(method: str, feat: dict, cand: dict) -> dict:
    v = dict(cand)
    side = cand["side"]
    c, h, l, body = feat["c"], feat["h"], feat["l"], feat["body"]
    if method == "E1_EXISTING_LIMIT":
        return v
    if method == "E4_VOL_ADJUSTED_RETEST":
        pull = min(0.30 * feat["atr5"], 0.25 * body)
        v["entry"] = round(c - pull, 2) if side == "BUY" else round(c + pull, 2)
        v["ot"] = "LIMIT"
        v["lb"] = 4
    elif method == "E2_CONFIRMED_MARKET":
        v["entry"] = round(c, 2)
        v["ot"] = "MARKET"
        v["lb"] = 1
    elif method == "E5_STRUCTURAL_PULLBACK":
        pull = 0.65 * body
        v["entry"] = round(c - pull, 2) if side == "BUY" else round(c + pull, 2)
        v["ot"] = "LIMIT"
        v["lb"] = 5
    elif method == "E3_BREAKOUT_CONTINUATION":
        v["entry"] = round(h + 0.10, 2) if side == "BUY" else round(l - 0.10, 2)
        v["ot"] = "STOP"
        v["lb"] = 3
    elif method == "E6_EARLY_MOMENTUM":
        pull = 0.12 * body
        v["entry"] = round(c - pull, 2) if side == "BUY" else round(c + pull, 2)
        v["ot"] = "LIMIT"
        v["lb"] = 2

    # Ensure SL is NEVER widened (capped at <= orig risk_usd and fixed structural SL)
    v["sl"] = float(cand["sl"])
    return v


def run_entry_matrix(base_pack: str, filter_r5: bool, tp_mode: str) -> tuple[dict, list[dict]]:
    bundle = get_dataset_bundle()
    m5_hist, ctx_hist = bundle["m5_hist"], bundle["ctx_hist"]
    m5_bq, ctx_bq = bundle["m5_bq"], bundle["ctx_bq"]

    out = {}
    all_trades = []
    for em in ENTRY_METHODS:
        sp_res = {}
        oos_trades = []
        oos_raw = oos_exp = oos_miss = oos_days = 0
        for sname, sdt, edt in SPLITS + [("PROSPECTIVE_BIQUOTE", "2026-12-02", "2026-12-10")]:
            m5 = m5_bq if sname == "PROSPECTIVE_BIQUOTE" else m5_hist
            ctx = ctx_bq if sname == "PROSPECTIVE_BIQUOTE" else ctx_hist
            cd_until = -1
            trades = []
            raw_sigs = exp_cnt = miss_w = 0
            days = set()
            n = len(m5["close"])
            start_i = min(250, max(25, n // 8))
            dates = ctx["dates"]

            for i in range(start_i, n - 12):
                d = dates[i]
                if d < sdt or d > edt:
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
                if filter_r5 and not _passes_r5(feat, cand, m5, i):
                    continue
                raw_sigs += 1
                cd_until = i + 3
                var_cand = _build_entry_variant(em, feat, cand)
                sim = simulate_trade(
                    m5, ctx, i, feat, var_cand,
                    tp_mode=tp_mode, tp1_r=1.0, tp1_pct=0.55, tp2_r=2.2, be_trigger_r=0.9,
                    counterfactual_if_unfilled=True,
                )
                if not sim.get("filled"):
                    exp_cnt += 1
                    if sim.get("missed_winner"):
                        miss_w += 1
                    continue
                sim["track"] = f"{base_pack}_{em}"
                trades.append(sim)
                if em in ("E1_EXISTING_LIMIT", "E4_VOL_ADJUSTED_RETEST") and sname != "PROSPECTIVE_BIQUOTE":
                    all_trades.append(sim)
            summ = summarize_trades(trades, raw_signals=raw_sigs, expired_count=exp_cnt, missed_winners=miss_w, active_days=max(1, len(days)))
            sp_res[sname] = summ
            if sname in ("OOS_WALK_1", "OOS_WALK_2", "FROZEN_UNSEEN"):
                oos_trades.extend(trades)
                oos_raw += raw_sigs
                oos_exp += exp_cnt
                oos_miss += miss_w
                oos_days += max(1, len(days))
        sp_res["POOLED_OOS"] = summarize_trades(oos_trades, raw_signals=oos_raw, expired_count=oos_exp, missed_winners=oos_miss, active_days=max(1, oos_days))
        out[em] = sp_res
    return out, all_trades


def main():
    base_res, t1 = run_entry_matrix("FROZEN_S1", False, "PARTIAL_BE")
    r5_res, t2 = run_entry_matrix("R5_FILTERED", True, "PARTIAL_BE")
    doc = {"FROZEN_S1_PARTIAL_BE": base_res, "R5_FILTERED_PARTIAL_BE": r5_res}
    (FINAL_RESULTS_DIR / "entry_optimization_summary.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    export_trades_csv(FINAL_RESULTS_DIR / "entry_optimization_trades.csv", t1 + t2)

    for grp, res in doc.items():
        print(f"\n=== ENTRY OPTIMIZATION: {grp} ===")
        for em in ENTRY_METHODS:
            m_is = res[em]["IS_TRAIN"]
            m_oo = res[em]["POOLED_OOS"]
            m_un = res[em]["FROZEN_UNSEEN"]
            print(
                f"  {em:24s} | IS: N={m_is['filled_trades']:3d}/{m_is['raw_signals']:3d} ({str(m_is['fill_rate_pct']):>5s}%) WR={m_is['win_rate_pct']}% PF={m_is['profit_factor']} R={m_is['net_r']:+6.2f}"
                f" | OOS: N={m_oo['filled_trades']:3d}/{m_oo['raw_signals']:3d} ({str(m_oo['fill_rate_pct']):>5s}%) missW={m_oo['missed_winners']:2d} WR={m_oo['win_rate_pct']}% SL={m_oo['sl_hit_rate_pct']}% PF={m_oo['profit_factor']} R={m_oo['net_r']:+6.2f} DD={m_oo['max_dd_r']:.2f}"
                f" | UNSEEN: N={m_un['filled_trades']:2d} PF={m_un['profit_factor']}"
            )


if __name__ == "__main__":
    main()
