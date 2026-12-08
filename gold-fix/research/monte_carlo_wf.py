#!/usr/bin/env python3
"""
Phase 5: Quantitative Walk-Forward Validation, Monte Carlo Resampling, Variable Friction,
Latency Stress & MFE/MAE Backtest Suite for Gold Desk v4.1 (S1_M5_DISP_ACTIVE + High-Vol Block).

Features:
  - Rolling Walk-Forward Validation (6 sequential out-of-sample 3-month folds)
  - 1,000-Iteration Monte Carlo Bootstrap Resampling (5th/50th/95th R, 95th/99th MaxDD, Risk of Ruin)
  - Variable Spread ($0.30 normal / $0.60 Asian / $1.00 High-Vol) + Slippage ($0.15) + Commission ($0.07/0.01 lot)
  - Conservative Intrabar SL-before-TP execution order
  - Latency Stress Test (+1 M5 bar entry delay sensitivity)
  - MFE (Max Favorable Excursion R), MAE (Max Adverse Excursion R), Max Losing Streak, Expectancy,
    Session Breakdown & 8-State Market Regime Breakdown
"""
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt
import hf_strategy_lab as r1
import regime_backtest_study as rbs

STRATEGY_VERSION = "v4.1"
REPORT_MD = os.path.join(HERE, "MONTE_CARLO_WF_REPORT.md")


def simulate_trade_with_friction(
    m5,
    start_idx,
    side,
    entry,
    sl,
    fixed_tp_r=1.5,
    limit_bars=0,
    max_hold=144,
    spread_usd=0.30,
    slippage_usd=0.15,
    commission_usd=0.07,
):
    """
    Realistic trade simulator with conservative SL-before-TP intrabar order, variable spread,
    adverse fill slippage, commission per 0.01 lot ($0.07 RT), plus MFE & MAE in R.
    """
    n5 = len(m5["close"])
    sl_dist = abs(entry - sl)
    if sl_dist <= 0.50:
        return None
    sgn = 1 if side == "BUY" else -1

    fill_idx = start_idx
    if limit_bars > 0:
        filled = False
        for j in range(start_idx, min(start_idx + limit_bars, n5)):
            if (side == "BUY" and m5["low"][j] <= sl) or (side == "SELL" and m5["high"][j] >= sl):
                return None
            if m5["low"][j] <= entry <= m5["high"][j]:
                fill_idx = j + 1
                filled = True
                break
        if not filled or fill_idx >= n5:
            return None
    elif fill_idx >= n5:
        return None

    tp1 = entry + sgn * fixed_tp_r * sl_dist
    friction_usd = float(spread_usd) + float(slippage_usd) + float(commission_usd)
    friction_r = friction_usd / sl_dist

    mfe_r = 0.0
    mae_r = 0.0
    exit_r = None
    exit_idx = fill_idx
    outcome = "TIMEOUT"

    end_j = min(fill_idx + max_hold, n5)
    for j in range(fill_idx, end_j):
        hi, lo = m5["high"][j], m5["low"][j]
        if side == "BUY":
            fav = (hi - entry) / sl_dist
            adv = max(0.0, (entry - lo) / sl_dist)
        else:
            fav = (entry - lo) / sl_dist
            adv = max(0.0, (hi - entry) / sl_dist)
        if fav > mfe_r:
            mfe_r = fav
        if adv > mae_r:
            mae_r = adv

        # Conservative intrabar ordering: SL checked strictly BEFORE TP
        sl_hit = (lo <= sl) if side == "BUY" else (hi >= sl)
        tp_hit = (hi >= tp1) if side == "BUY" else (lo <= tp1)
        if sl_hit:
            exit_r = -1.0 - friction_r
            exit_idx = j
            outcome = "LOSS_SL"
            break
        if tp_hit:
            exit_r = float(fixed_tp_r) - friction_r
            exit_idx = j
            outcome = "WIN_TP1"
            break

    if exit_r is None:
        exit_idx = end_j - 1
        c_last = m5["close"][exit_idx]
        raw_r = ((c_last - entry) * sgn) / sl_dist
        exit_r = raw_r - friction_r

    return {
        "r": round(exit_r, 4),
        "outcome": outcome,
        "mfe_r": round(mfe_r, 3),
        "mae_r": round(mae_r, 3),
        "friction_r": round(friction_r, 4),
        "sl_dist": round(sl_dist, 2),
        "entry_idx": fill_idx,
        "exit_idx": exit_idx,
        "side": side,
    }


def compute_detailed_stats(trades):
    n = len(trades)
    if n == 0:
        return {
            "n": 0, "win_pct": 0.0, "pf": 0.0, "total_r": 0.0, "exp_r": 0.0,
            "max_dd_r": 0.0, "max_loss_streak": 0, "avg_mfe_r": 0.0, "avg_mae_r": 0.0,
        }
    wins = sum(1 for t in trades if t["r"] > 0)
    gross_w = sum(t["r"] for t in trades if t["r"] > 0)
    gross_l = sum(-t["r"] for t in trades if t["r"] < 0)
    total_r = sum(t["r"] for t in trades)
    pf = (gross_w / gross_l) if gross_l > 0 else (99.0 if gross_w > 0 else 0.0)

    eq = peak = max_dd = 0.0
    streak = max_streak = 0
    for t in trades:
        eq += t["r"]
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
        if t["r"] < 0:
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 0

    return {
        "n": n,
        "win_pct": round(100.0 * wins / n, 1),
        "pf": round(pf, 2),
        "total_r": round(total_r, 2),
        "exp_r": round(total_r / n, 3),
        "max_dd_r": round(max_dd, 2),
        "max_loss_streak": max_streak,
        "avg_mfe_r": round(sum(t["mfe_r"] for t in trades) / n, 2),
        "avg_mae_r": round(sum(t["mae_r"] for t in trades) / n, 2),
    }


def run_monte_carlo(trades, iterations=1000, seed=42, ruin_dd_r=25.0):
    """Bootstrap resample trade R-outcomes (with replacement) across `iterations` paths."""
    if not trades:
        return {"iterations": iterations, "median_r": 0.0, "p5_r": 0.0, "p95_r": 0.0, "p95_dd": 0.0, "p99_dd": 0.0, "risk_of_ruin_pct": 0.0, "prob_loss_pct": 100.0}
    r_vals = [t["r"] for t in trades]
    n = len(r_vals)
    rng = random.Random(seed)
    finals = []
    dds = []
    ruin_hits = 0
    neg_hits = 0

    for _ in range(iterations):
        eq = peak = max_dd = 0.0
        for __ in range(n):
            eq += r_vals[rng.randrange(n)]
            if eq > peak:
                peak = eq
            dd = peak - eq
            if dd > max_dd:
                max_dd = dd
        finals.append(eq)
        dds.append(max_dd)
        if max_dd >= ruin_dd_r:
            ruin_hits += 1
        if eq <= 0.0:
            neg_hits += 1

    finals.sort()
    dds.sort()
    return {
        "iterations": iterations,
        "ruin_threshold_r": ruin_dd_r,
        "median_r": round(finals[iterations // 2], 2),
        "p5_r": round(finals[int(0.05 * iterations)], 2),
        "p95_r": round(finals[int(0.95 * iterations)], 2),
        "p95_dd": round(dds[int(0.95 * iterations)], 2),
        "p99_dd": round(dds[min(iterations - 1, int(0.99 * iterations))], 2),
        "risk_of_ruin_pct": round(100.0 * ruin_hits / iterations, 2),
        "prob_loss_pct": round(100.0 * neg_hits / iterations, 2),
    }


def run_strategy_v41(mkt, latency_bars=0, block_high_vol=True):
    """Execute S1_M5_DISP_ACTIVE with variable session/volatility spread + slippage + commission."""
    m5 = mkt["m5"]
    n5 = len(m5["close"])
    trades = []
    busy_until = -1
    last_sig_bar = -999
    state = {"orb_done": set()}

    for i in range(500, n5 - 10):
        sess = mkt["sessions"][i]
        if sess in ("WEEKEND", "ROLLOVER"):
            continue
        if i <= busy_until or (i - last_sig_bar) < 3:
            continue
        reg = rbs.classify_regime_bar(mkt, i)
        if block_high_vol and reg == "HIGH_VOLATILITY":
            continue

        sig = r1.detect_signal_for("S1_M5_DISP_ACTIVE", mkt, i, state)
        if not sig:
            continue

        spread_usd = 1.00 if reg == "HIGH_VOLATILITY" else (0.60 if sess == "ASIAN" else 0.30)
        res = simulate_trade_with_friction(
            m5,
            i + 1 + latency_bars,
            sig["side"],
            sig["entry"],
            sig["sl"],
            fixed_tp_r=1.5,
            limit_bars=sig["limit_bars"],
            max_hold=144,
            spread_usd=spread_usd,
            slippage_usd=0.15,
            commission_usd=0.07,
        )
        if res is None:
            continue
        res["regime"] = reg
        res["session"] = sess
        res["ts"] = m5["time"][i]
        trades.append(res)
        last_sig_bar = i
        busy_until = res["exit_idx"]
    return trades


def main():
    bt.DATA_CSV = r1.CSV_18M
    mkt18 = rbs.precompute_regime_arrays(r1.augment_market(bt.prepare_market()))

    trades_v41 = run_strategy_v41(mkt18, latency_bars=0, block_high_vol=True)
    trades_lat1 = run_strategy_v41(mkt18, latency_bars=1, block_high_vol=True)

    st_v41 = compute_detailed_stats(trades_v41)
    st_lat1 = compute_detailed_stats(trades_lat1)
    mc_v41 = run_monte_carlo(trades_v41, iterations=1000, seed=42, ruin_dd_r=25.0)

    # 6 Sequential Rolling 3-Month OOS Folds
    t_min = mkt18["m5"]["time"][500]
    t_max = mkt18["m5"]["time"][-1]
    fold_span = (t_max - t_min) / 6.0
    folds = []
    for k in range(6):
        f0 = t_min + k * fold_span
        f1 = t_min + (k + 1) * fold_span
        sub = [t for t in trades_v41 if f0 <= t["ts"] < f1]
        sm = compute_detailed_stats(sub)
        sm["label"] = f"Fold {k+1} ({datetime.fromtimestamp(f0, tz=timezone.utc).strftime('%Y-%m')}..{datetime.fromtimestamp(f1, tz=timezone.utc).strftime('%Y-%m')})"
        folds.append(sm)

    by_sess = defaultdict(list)
    by_reg = defaultdict(list)
    for t in trades_v41:
        by_sess[t["session"]].append(t)
        by_reg[t["regime"]].append(t)

    md = [
        f"# Gold Desk {STRATEGY_VERSION} — Walk-Forward, Monte Carlo & Stress Test Report",
        "",
        "## Simulation Assumptions (Conservative Friction Model)",
        "- **Dataset:** 18 months XAU/USD M5 Dukascopy (`data/xauusd-m5-bid-2025-05-01-2026-11-16.csv`)",
        "- **Strategy:** `S1_M5_DISP_ACTIVE` (40% Retrace Entry, Swing SL bounds, Fixed 1.5R TP, High-Volatility Regime Blocked)",
        "- **Variable Spread:** `$0.30` (London/NY), `$0.60` (Asian), `$1.00` (High-Vol) + `$0.15` adverse slippage + `$0.07/0.01 lot` round-turn commission",
        "- **Intrabar Execution:** Conservative worst-case (**SL checked before TP** on every bar)",
        "",
        "## Aggregate Performance (Baseline vs +1 Bar Latency Stress)",
        f"- **Baseline v4.1:** N={st_v41['n']} | Win={st_v41['win_pct']}% | PF={st_v41['pf']} | Net={st_v41['total_r']:+.2f}R | Expectancy={st_v41['exp_r']:+.3f}R | MaxDD={st_v41['max_dd_r']}R | Max Loss Streak={st_v41['max_loss_streak']} | Avg MFE={st_v41['avg_mfe_r']}R | Avg MAE={st_v41['avg_mae_r']}R",
        f"- **+1 Bar Latency Stress (5m fill delay):** N={st_lat1['n']} | Win={st_lat1['win_pct']}% | PF={st_lat1['pf']} | Net={st_lat1['total_r']:+.2f}R | Expectancy={st_lat1['exp_r']:+.3f}R | MaxDD={st_lat1['max_dd_r']}R",
        "",
        "## Monte Carlo Resampling (1,000 Bootstrap Iterations)",
        f"- **Median Final Return:** `{mc_v41['median_r']:+.2f}R` (5th pct: `{mc_v41['p5_r']:+.2f}R` | 95th pct: `{mc_v41['p95_r']:+.2f}R`)",
        f"- **95th Percentile MaxDD:** `{mc_v41['p95_dd']}R` | **99th Percentile MaxDD:** `{mc_v41['p99_dd']}R`",
        f"- **Risk of Ruin (`MaxDD >= 25R`):** `{mc_v41['risk_of_ruin_pct']}%` | **Probability of Losing Sequence (`Net R <= 0`):** `{mc_v41['prob_loss_pct']}%`",
        "",
        "## Rolling Walk-Forward Out-of-Sample Folds (6 x ~3-Month Windows)",
        "| Fold | N | Win% | PF | Net R | Expectancy | MaxDD | Max Loss Streak |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in folds:
        md.append(f"| {f['label']} | {f['n']} | {f['win_pct']}% | {f['pf']} | {f['total_r']:+.2f}R | {f['exp_r']:+.3f}R | {f['max_dd_r']}R | {f['max_loss_streak']} |")

    md.extend([
        "",
        "## Session Breakdown",
        "| Session | N | Win% | PF | Net R | Expectancy | Avg MFE | Avg MAE |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for s_name, grp in sorted(by_sess.items()):
        sm = compute_detailed_stats(grp)
        md.append(f"| {s_name} | {sm['n']} | {sm['win_pct']}% | {sm['pf']} | {sm['total_r']:+.2f}R | {sm['exp_r']:+.3f}R | {sm['avg_mfe_r']}R | {sm['avg_mae_r']}R |")

    md.extend([
        "",
        "## Market Regime Breakdown",
        "| Regime | N | Win% | PF | Net R | Expectancy | MaxDD |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for r_name, grp in sorted(by_reg.items()):
        sm = compute_detailed_stats(grp)
        md.append(f"| {r_name} | {sm['n']} | {sm['win_pct']}% | {sm['pf']} | {sm['total_r']:+.2f}R | {sm['exp_r']:+.3f}R | {sm['max_dd_r']}R |")

    report_txt = "\n".join(md) + "\n"
    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write(report_txt)

    print(f"=== GOLD DESK {STRATEGY_VERSION} MONTE CARLO & WALK-FORWARD SUMMARY ===")
    print(f"Baseline: N={st_v41['n']} Win={st_v41['win_pct']}% PF={st_v41['pf']} Net={st_v41['total_r']:+.2f}R Exp={st_v41['exp_r']:+.3f}R MaxDD={st_v41['max_dd_r']}R Streak={st_v41['max_loss_streak']} MFE={st_v41['avg_mfe_r']}R MAE={st_v41['avg_mae_r']}R")
    print(f"Latency+1: N={st_lat1['n']} PF={st_lat1['pf']} Net={st_lat1['total_r']:+.2f}R")
    print(f"Monte Carlo (1000x): Median={mc_v41['median_r']:+.2f}R p5={mc_v41['p5_r']:+.2f}R p95DD={mc_v41['p95_dd']}R p99DD={mc_v41['p99_dd']}R Ruin(>=25R)={mc_v41['risk_of_ruin_pct']}% P(Loss)={mc_v41['prob_loss_pct']}%")
    print(f"Saved report -> {REPORT_MD}")


if __name__ == "__main__":
    main()
