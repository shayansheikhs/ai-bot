#!/usr/bin/env python3
"""
Section 4: Identical-Dataset, Identical-Friction Production Configuration Comparison.

Compares strictly without mocks or curve-fitting:
  - Config A: Scalper Only (`S1_M5_DISP_ACTIVE`)
  - Config B: Main Coordinator Only (`Track A — SWEEP_MSS_FVG_RETEST`)
  - Config C: Combined Portfolio (`Track A + Track B`, shared exposure MAX_OPEN_POSITIONS=1)

Evaluates identical datasets (`RECENT_40D` & `HISTORICAL_18M`), Train (60%) / Val (20%) /
Frozen Holdout (20%) with 288-bar embargo, Base / 1.5x Stress / 2.5x Harsh Stress costs,
and 1,000-resample Monte Carlo risk-adjusted metrics to select the optimal production config.
"""

import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import full_production_bot_backtest as fp
import monte_carlo_wf as mcwf
import multi_strategy_research_suite as msr

OUT_MD = os.path.join(HERE, "PRODUCTION_CONFIG_COMPARISON.md")
OUT_JSON = os.path.join(HERE, "production_config_comparison.json")


def _eval_config(label, mkt18, mkt40, sigs18, sigs40, start18, end18):
    n_span = end18 - start18
    embargo = 288
    tr_end = int(mkt18["m5"]["time"][start18 + int(0.60 * n_span)])
    val_start = int(mkt18["m5"]["time"][start18 + int(0.60 * n_span) + embargo])
    val_end = int(mkt18["m5"]["time"][start18 + int(0.80 * n_span)])
    ho_start = int(mkt18["m5"]["time"][start18 + int(0.80 * n_span) + embargo])
    t_min18 = int(mkt18["m5"]["time"][start18])
    t_max18 = int(mkt18["m5"]["time"][end18])

    full_tr, unf, ucnt = _sim(mkt18, sigs18, t_min18, t_max18)
    tr_tr, _, _ = _sim(mkt18, sigs18, t_min18, tr_end)
    val_tr, _, _ = _sim(mkt18, sigs18, val_start, val_end)
    ho_tr, _, _ = _sim(mkt18, sigs18, ho_start, t_max18)

    s15_tr, _, _ = _sim(mkt18, sigs18, t_min18, t_max18, spread_mult=1.5, slip=0.22, comm=0.10)
    s25_tr, _, _ = _sim(mkt18, sigs18, t_min18, t_max18, spread_mult=2.5, slip=0.35, comm=0.15)
    ho_s15_tr, _, _ = _sim(mkt18, sigs18, ho_start, t_max18, spread_mult=1.5, slip=0.22, comm=0.10)

    # Recent 40d / 30d / 7d
    t_max40 = int(mkt40["m5"]["time"][-10])
    t_min40 = int(mkt40["m5"]["time"][0])
    r30_tr, _, _ = _sim(mkt40, sigs40, t_max40 - 30 * 86400, t_max40)
    r7_tr, _, _ = _sim(mkt40, sigs40, t_max40 - 7 * 86400, t_max40)

    st_full = mcwf.compute_detailed_stats(full_tr)
    st_ho = mcwf.compute_detailed_stats(ho_tr)
    st_ho_s15 = mcwf.compute_detailed_stats(ho_s15_tr)
    st_s15 = mcwf.compute_detailed_stats(s15_tr)
    st_s25 = mcwf.compute_detailed_stats(s25_tr)
    mc = msr._monte_carlo(full_tr, n_boot=1000, seed=77)
    ret_dd = round(st_full["total_r"] / max(st_full["max_dd_r"], 0.1), 2)
    ho_ret_dd = round(st_ho["total_r"] / max(st_ho["max_dd_r"], 0.1), 2)

    return {
        "config": label,
        "unique_signals": ucnt,
        "unfilled": unf,
        "full": st_full,
        "train": mcwf.compute_detailed_stats(tr_tr),
        "val": mcwf.compute_detailed_stats(val_tr),
        "holdout": st_ho,
        "holdout_stress_1_5x": st_ho_s15,
        "stress_1_5x": st_s15,
        "stress_2_5x": st_s25,
        "recent_30d": mcwf.compute_detailed_stats(r30_tr),
        "recent_7d": mcwf.compute_detailed_stats(r7_tr),
        "monte_carlo": mc,
        "return_to_maxdd": ret_dd,
        "holdout_return_to_maxdd": ho_ret_dd,
    }


def _sim(mkt, raw_sigs, t0, t1, spread_mult=1.0, slip=0.15, comm=0.07):
    tr, ucnt, unf = fp._simulate_signals(
        mkt, raw_sigs, t_start=t0, t_end=t1,
        spread_mult=spread_mult, slippage_usd=slip, commission_usd=comm
    )
    return tr, unf, ucnt


def main():
    cache = fp.load_validated_cache(clean_cache=False)

    def _prep_a(raw_list):
        out = []
        for s in raw_list:
            tp_r = 2.0
            if s.get("tp1") is not None and abs(s["entry"] - s["sl"]) > 0.1:
                tp_r = round(abs(s["tp1"] - s["entry"]) / abs(s["entry"] - s["sl"]), 2)
            out.append({**s, "tp_r": tp_r})
        return out

    sigs_a_40 = _prep_a(cache["recent_40d"]["approved_signals"])
    sigs_a_18 = _prep_a(cache["historical_18m"]["approved_signals"])

    mkt40 = fp._prepare_with_d1(os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv"))
    s40 = 500
    while s40 < len(mkt40["m5"]["time"]) - 10 and (mkt40["h4_idx"][s40] < 205 or mkt40["h1_idx"][s40] < 55 or mkt40["m15_idx"][s40] < 30):
        s40 += 1
    _, sigs_b_40 = fp._run_track_b_scalper(mkt40, s40)

    mkt18 = fp._prepare_with_d1(os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv"))
    s18 = 500
    while s18 < len(mkt18["m5"]["time"]) - 10 and (mkt18["h4_idx"][s18] < 205 or mkt18["h1_idx"][s18] < 55 or mkt18["m15_idx"][s18] < 30):
        s18 += 1
    end18 = len(mkt18["m5"]["time"]) - 10
    _, sigs_b_18 = fp._run_track_b_scalper(mkt18, s18)

    cfg_a = _eval_config("A. Scalper Only (S1_M5_DISP_ACTIVE)", mkt18, mkt40, sigs_b_18, sigs_b_40, s18, end18)
    cfg_b = _eval_config("B. Main Coordinator Only (Track A)", mkt18, mkt40, sigs_a_18, sigs_a_40, s18, end18)
    cfg_c = _eval_config("C. Combined Portfolio (Track A + Track B)", mkt18, mkt40, sigs_a_18 + sigs_b_18, sigs_a_40 + sigs_b_40, s18, end18)
    configs = [cfg_a, cfg_b, cfg_c]

    # Select production configuration by robust risk-adjusted OOS metrics:
    # Score uses Frozen Holdout 1.5x Stress Expectancy, Full Return/MaxDD, Holdout PF, and (100 - MC P(Loss))
    def _rank_score(c):
        if c["holdout"]["n"] < 20 or c["holdout"]["pf"] < 1.05:
            return -999.0
        return round(
            (c["holdout_stress_1_5x"]["exp_r"] * 10.0)
            + c["return_to_maxdd"]
            + c["holdout_return_to_maxdd"]
            + (c["stress_1_5x"]["pf"] - 1.0) * 5.0
            - (c["monte_carlo"]["prob_loss_pct"] / 10.0),
            3,
        )

    for c in configs:
        c["risk_adjusted_oos_score"] = _rank_score(c)
    winner = max(configs, key=lambda c: c["risk_adjusted_oos_score"])

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cache_manifest_verified": True,
        "selected_configuration": winner["config"],
        "selection_rationale": (
            f"Selected by highest OOS risk-adjusted composite score ({winner['risk_adjusted_oos_score']}), "
            f"weighing Frozen Holdout 1.5x Stress Expectancy, Return/MaxDD, Holdout PF, and Monte Carlo P(Loss)."
        ),
        "configs": configs,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    md = [
        "# Production Configuration Comparison (Scalper Only vs Coordinator Only vs Combined)",
        "",
        f"- **Generated (UTC):** `{payload['generated_at_utc']}` | **Replay Cache Manifest:** `VERIFIED`",
        "- **Identical Assumptions:** Same Dukascopy 18m (`516.8d` tested / `564.0d` cal) & 40d datasets, same 288-bar embargo Train/Val/Frozen Holdout splits, shared `MAX_OPEN_POSITIONS=1` exposure, Base (`$0.30/$0.60+$0.15+$0.07`), `1.5x` Stress, `2.5x` Harsh Stress.",
        "",
        "## 1. Full Historical & Frozen Out-of-Sample Comparison",
        "| Config | Filled | Win% | Full PF | Net R | MaxDD | Ret/DD | Frozen Holdout N / PF / Net R | Holdout Ret/DD | 1.5x Stress Net R (PF) | 2.5x Harsh Net R | MC 95% DD / P(Loss) | OOS Risk Score |",
        "|---|---:|---:|---:|---:|---:|---:|---|---:|---|---:|---|---:|",
    ]
    for c in configs:
        fl, ho, s15, s25, mc = c["full"], c["holdout"], c["stress_1_5x"], c["stress_2_5x"], c["monte_carlo"]
        md.append(
            f"| **{c['config']}** | {fl['n']} | {fl['win_pct']}% | {fl['pf']} | {fl['total_r']:+.2f}R | {fl['max_dd_r']}R | {c['return_to_maxdd']} | "
            f"{ho['n']} / {ho['pf']} / {ho['total_r']:+.2f}R | {c['holdout_return_to_maxdd']} | "
            f"{s15['total_r']:+.2f}R ({s15['pf']}) | {s25['total_r']:+.2f}R | {mc['p95_max_dd_r']}R / {mc['prob_loss_pct']}% | **{c['risk_adjusted_oos_score']}** |"
        )

    md.extend([
        "",
        "## 2. Recent Out-of-Sample Windows (`RECENT_40D` & Frozen Holdout Stress)",
        "| Config | Recent 30d N / PF / Net R | Recent 7d N / PF / Net R | Frozen Holdout 1.5x Stress N / PF / Net R |",
        "|---|---|---|---|",
    ])
    for c in configs:
        r30, r7, hs = c["recent_30d"], c["recent_7d"], c["holdout_stress_1_5x"]
        md.append(
            f"| {c['config']} | {r30['n']} / {r30['pf']} / {r30['total_r']:+.2f}R | {r7['n']} / {r7['pf']} / {r7['total_r']:+.2f}R | {hs['n']} / {hs['pf']} / {hs['total_r']:+.2f}R |"
        )

    md.extend([
        "",
        "## 3. Selected Production Configuration",
        f"- **Winner:** **`{winner['config']}`**",
        f"- **Rationale:** {payload['selection_rationale']}",
        "- **Unqualified Strategies:** All `RESEARCH` strategies remain disabled in `select_production_strategy()`.",
    ])
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"Saved Production Config Comparison -> {OUT_MD} | Winner: {winner['config']}")


if __name__ == "__main__":
    main()
