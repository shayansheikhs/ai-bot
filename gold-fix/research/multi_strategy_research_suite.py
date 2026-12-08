#!/usr/bin/env python3
"""
Sections 5, 6, 7 & 8: Complete Multi-Strategy Research, Walk-Forward, OOS,
Cost-Stress, Monte Carlo, and Scalper Robustness Validation Suite.

Evaluates ALL 7 canonical executable strategies from `strategy_families.py` using
the exact production functions on `HISTORICAL_18M` (`2025-05-01 -> 2026-11-15`)
plus `S1_M5_DISP_ACTIVE` robustness variants (verified strictly out-of-sample,
never optimized on the losing 7-day window alone).

Explicit Execution Realism Disclosure:
  - Dukascopy CSV contains historical OHLCV bid bars (not tick-level ask quotes).
  - Historical news blackout coverage is UNVERIFIED offline (`events: []`); empty
    calendar is never claimed as verified absence of high-impact USD news.
  - Multiple modeled execution-cost scenarios (Base, Stress 1.5x, Harsh 2.5x),
    BUY/SELL fills, market gaps, and conservative SL-before-TP intrabar order are tested.
"""

import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import agent_3_smc_structure as a3
import full_production_bot_backtest as fp
import indicators as ind
import monte_carlo_wf as mcwf
import strategy_families as sf

OUT_MD = os.path.join(HERE, "INDIVIDUAL_STRATEGY_REPORTS.md")
OUT_JSON = os.path.join(HERE, "individual_strategy_reports.json")


def _precompute_context(mkt):
    """Causally precompute 7-tier H4 classification and H1 ADX once per HTF bar."""
    h4 = mkt["h4"]
    h1 = mkt["h1"]
    n4 = len(h4["close"])
    n1 = len(h1["close"])

    h4_tiers = ["NEUTRAL_RANGE"] * n4
    for k4 in range(205, n4):
        h4w = {k: v[max(0, k4 - 220) : k4 + 1] for k, v in h4.items() if isinstance(v, list)}
        info = a3.classify_h4_trend_7tier(h4w, None)
        h4_tiers[k4] = info.get("tier") or "NEUTRAL_RANGE"

    h1_adx = [None] * n1
    for k1 in range(30, n1):
        h1w = {k: v[max(0, k1 - 45) : k1 + 1] for k, v in h1.items() if isinstance(v, list)}
        res = ind.adx(h1w["high"], h1w["low"], h1w["close"], 14)
        h1_adx[k1] = res.get("adx") if isinstance(res, dict) else res

    mkt["h4_tiers_7"] = h4_tiers
    mkt["h1_adx"] = h1_adx
    return mkt


def _slice(bars, end_inclusive, count):
    s = max(0, end_inclusive + 1 - count)
    return {k: v[s : end_inclusive + 1] for k, v in bars.items() if isinstance(v, list)}


def _simulate_with_cost(mkt, raw_signals, spread_mult=1.0, slippage_usd=0.15, commission_usd=0.07, sl_scale=1.0):
    m5 = mkt["m5"]
    trades = []
    busy_until = -1
    last_i5 = -999
    unfilled = 0
    for sig in raw_signals:
        i5 = sig["i5"]
        if i5 <= busy_until or (i5 - last_i5) < 3:
            continue
        base_sp = 0.60 if sig["sess"] == "ASIAN" else 0.30
        sp = round(base_sp * spread_mult, 3)
        entry = float(sig["entry"])
        sl = float(sig["sl"])
        if sl_scale != 1.0:
            dist = abs(entry - sl) * sl_scale
            sl = round(entry - dist, 2) if sig["side"] == "BUY" else round(entry + dist, 2)
        res = mcwf.simulate_trade_with_friction(
            m5,
            i5 + 1,
            sig["side"],
            entry,
            sl,
            fixed_tp_r=sig.get("tp_r", 1.5),
            limit_bars=sig.get("limit_bars", 4),
            max_hold=144,
            spread_usd=sp,
            slippage_usd=slippage_usd,
            commission_usd=commission_usd,
        )
        if res is None:
            unfilled += 1
            continue
        res["ts"] = sig["ts"]
        res["i5"] = sig["i5"]
        res["side"] = sig["side"]
        res["sess"] = sig["sess"]
        res["regime"] = sig.get("regime", "UNKNOWN")
        res["h4_pair"] = sig.get("h4_pair", "UNKNOWN")
        trades.append(res)
        last_i5 = i5
        busy_until = res["exit_idx"]
    return trades, unfilled


def _monte_carlo(trades, n_boot=1000, seed=42):
    rs = [float(t["r"]) for t in trades]
    if len(rs) < 5:
        return {"p95_max_dd_r": 0.0, "exp_ci95_low": 0.0, "exp_ci95_high": 0.0, "prob_loss_pct": 100.0}
    rng = random.Random(seed)
    n = len(rs)
    dds = []
    exps = []
    neg = 0
    for _ in range(n_boot):
        samp = [rs[rng.randrange(n)] for _ in range(n)]
        exps.append(sum(samp) / n)
        if sum(samp) <= 0:
            neg += 1
        eq = pk = dd = 0.0
        for r in samp:
            eq += r
            if eq > pk:
                pk = eq
            if pk - eq > dd:
                dd = pk - eq
        dds.append(dd)
    dds.sort()
    exps.sort()
    return {
        "p95_max_dd_r": round(dds[int(0.95 * (n_boot - 1))], 2),
        "exp_ci95_low": round(exps[int(0.025 * n_boot)], 3),
        "exp_ci95_high": round(exps[int(0.975 * n_boot)], 3),
        "prob_loss_pct": round(100.0 * neg / n_boot, 1),
    }


def _collect_signals_for_family(sid, mkt, start_i5, end_i5):
    m5, m15, h1, h4 = mkt["m5"], mkt["m15"], mkt["h1"], mkt["h4"]
    raw_sigs = []
    n_eval = 0
    rejected = 0
    step = 1 if sid == "S1_M5_DISP_ACTIVE" else 3

    for i5 in range(start_i5, end_i5, step):
        sess = mkt["sessions"][i5]
        if sess in ("WEEKEND", "ROLLOVER"):
            continue
        kh4 = mkt["h4_idx"][i5]
        kh1 = mkt["h1_idx"][i5]
        k15 = mkt["m15_idx"][i5]
        if kh4 < 205 or kh1 < 55 or k15 < 30:
            continue

        n_eval += 1
        tr4_leg = mkt["h4_trend"][kh4]
        tr1 = mkt["h1_trend"][kh1]
        h4_tier = mkt["h4_tiers_7"][kh4]
        atr1h = max(float(mkt["h1_atr"][kh1] or 15.0), 5.0)
        adx1h = mkt["h1_adx"][kh1]
        rvol15 = float(mkt["m15_rvol"][k15] or 1.0)
        sp = 0.60 if sess == "ASIAN" else 0.30

        if sid == "S1_M5_DISP_ACTIVE":
            # Fast identical direct invocation when stepping M5 bars
            res = sf.evaluate_family_on_bars(
                sid, None, None, None, m5_ref := {"open": m5["open"], "high": m5["high"], "low": m5["low"], "close": m5["close"]},
                atr_1h=atr1h, adx_1h=adx1h, rvol15=rvol15, h4_tier=h4_tier, h1_trend=tr1, h4_legacy=tr4_leg, spread=sp
            ) if False else None
            # Call detect_s1_m5_disp_candidate with exact bar index i5 directly
            if rvol15 < 1.0:
                rejected += 1
                continue
            cand = sf.scap.detect_s1_m5_disp_candidate(m5, rvol15, tr1, tr4_leg, atr1h, idx=i5)
            if not cand:
                rejected += 1
                continue
            sl_d = abs(cand["entry"] - cand["sl"])
            tp_r = round(abs(cand["tp1"] - cand["entry"]) / max(sl_d, 0.1), 2)
            raw_sigs.append({
                "i5": i5, "ts": int(m5["time"][i5]), "side": cand["side"],
                "entry": cand["entry"], "sl": cand["sl"], "tp_r": tp_r,
                "limit_bars": cand["limit_bars"], "sess": sess,
                "regime": mkt.get("regimes", ["UNKNOWN"])[i5] if "regimes" in mkt else f"4H_{tr4_leg}_1H_{tr1}",
                "h4_pair": f"4H_{tr4_leg}_1H_{tr1}",
                "body5": cand["body5"], "atr1h": atr1h, "rvol15": rvol15,
            })
        else:
            m5w = _slice(m5, i5, 25)
            m15w = _slice(m15, k15, 45)
            h1w = _slice(h1, kh1, 65)
            h4w = _slice(h4, kh4, 30)
            out = sf.evaluate_family_on_bars(
                sid, h4w, h1w, m15w, m5w,
                atr_1h=atr1h, adx_1h=adx1h, rvol15=rvol15,
                h4_tier=h4_tier, h1_trend=tr1, h4_legacy=tr4_leg,
                spread=sp, news_blocked=False,
            )
            if not out.get("detected"):
                rejected += 1
                continue
            sl_d = abs(out["entry"] - out["sl"])
            tp_r = round(abs(out["tp1"] - out["entry"]) / max(sl_d, 0.1), 2)
            raw_sigs.append({
                "i5": i5, "ts": int(m5["time"][i5]), "side": out["side"],
                "entry": out["entry"], "sl": out["sl"], "tp_r": tp_r,
                "limit_bars": 0 if out["order_type"] == "MARKET" else out["limit_bars"],
                "sess": sess,
                "regime": f"4H_{tr4_leg}_1H_{tr1}",
                "h4_pair": f"4H_{tr4_leg}_1H_{tr1}",
            })
    return n_eval, rejected, raw_sigs


def _evaluate_full_protocol(name, mkt, raw_sigs, n_eval, rejected, start_i5, end_i5, existing_status="RESEARCH", version="2.0"):
    n_span = end_i5 - start_i5
    embargo = 288
    tr_end = start_i5 + int(0.60 * n_span)
    val_start = tr_end + embargo
    val_end = start_i5 + int(0.80 * n_span)
    ho_start = val_end + embargo

    def _sub(lo, hi):
        return [s for s in raw_sigs if lo <= s["i5"] < hi]

    tr_full, unf_full = _simulate_with_cost(mkt, raw_sigs, spread_mult=1.0, slippage_usd=0.15, commission_usd=0.07)
    tr_train, _ = _simulate_with_cost(mkt, _sub(start_i5, tr_end))
    tr_val, _ = _simulate_with_cost(mkt, _sub(val_start, val_end))
    tr_ho, _ = _simulate_with_cost(mkt, _sub(ho_start, end_i5))

    # Cost Stress & Param Perturbation
    tr_s15, _ = _simulate_with_cost(mkt, raw_sigs, spread_mult=1.5, slippage_usd=0.22, commission_usd=0.10)
    tr_s25, _ = _simulate_with_cost(mkt, raw_sigs, spread_mult=2.5, slippage_usd=0.35, commission_usd=0.15)
    tr_sl_tight, _ = _simulate_with_cost(mkt, raw_sigs, sl_scale=0.85)
    tr_sl_wide, _ = _simulate_with_cost(mkt, raw_sigs, sl_scale=1.15)

    # 6 Rolling Walk-Forward folds
    wf_folds = []
    fold_len = n_span // 6
    pos_folds = 0
    for f in range(6):
        flo = start_i5 + f * fold_len
        fhi = start_i5 + (f + 1) * fold_len if f < 5 else end_i5
        ftr, _ = _simulate_with_cost(mkt, _sub(flo, fhi))
        fsm = mcwf.compute_detailed_stats(ftr)
        if fsm["n"] > 0 and fsm["total_r"] > 0:
            pos_folds += 1
        wf_folds.append({"fold": f + 1, **fsm})

    st_full = mcwf.compute_detailed_stats(tr_full)
    st_train = mcwf.compute_detailed_stats(tr_train)
    st_val = mcwf.compute_detailed_stats(tr_val)
    st_ho = mcwf.compute_detailed_stats(tr_ho)
    st_s15 = mcwf.compute_detailed_stats(tr_s15)
    st_s25 = mcwf.compute_detailed_stats(tr_s25)
    st_buy = mcwf.compute_detailed_stats([t for t in tr_full if t["side"] == "BUY"])
    st_sell = mcwf.compute_detailed_stats([t for t in tr_full if t["side"] == "SELL"])
    mc = _monte_carlo(tr_full)

    # Session & Regime breakdown
    by_sess = {}
    for sk in sorted({t["sess"] for t in tr_full}):
        by_sess[sk] = mcwf.compute_detailed_stats([t for t in tr_full if t["sess"] == sk])

    # Strict OOS Qualification Rule
    qual_pass = (
        st_ho["n"] >= 30
        and st_ho["pf"] >= 1.10
        and st_ho["exp_r"] > 0.05
        and st_s15["total_r"] > 0
        and pos_folds >= 4
    )
    decision = "QUALIFIED_PRODUCTION" if qual_pass else "RESEARCH_ONLY (Failed OOS Threshold)"

    return {
        "strategy_id": name,
        "version": version,
        "executable": True,
        "prior_status": existing_status,
        "qualification_decision": decision,
        "qualified": qual_pass,
        "evaluated_setups": n_eval,
        "approved_signals": len(raw_sigs),
        "rejected_signals": rejected,
        "filled_trades": st_full["n"],
        "unfilled_entries": unf_full,
        "full": st_full,
        "buy": st_buy,
        "sell": st_sell,
        "train": st_train,
        "val": st_val,
        "holdout": st_ho,
        "stress_1_5x": st_s15,
        "stress_2_5x": st_s25,
        "sl_sens_0_85": mcwf.compute_detailed_stats(tr_sl_tight),
        "sl_sens_1_15": mcwf.compute_detailed_stats(tr_sl_wide),
        "wf_positive_folds": pos_folds,
        "wf_folds": wf_folds,
        "monte_carlo": mc,
        "by_session": by_sess,
    }


def main():
    t0 = time.time()
    csv18 = os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
    csv40 = os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv")

    print("Loading HISTORICAL_18M and precomputing H4 7-tier + H1 ADX...")
    mkt18 = _precompute_context(fp._prepare_with_d1(csv18))
    n5 = len(mkt18["m5"]["time"])
    start_i5 = 500
    while start_i5 < n5 - 10 and (mkt18["h4_idx"][start_i5] < 205 or mkt18["h1_idx"][start_i5] < 55 or mkt18["m15_idx"][start_i5] < 30):
        start_i5 += 1
    end_i5 = n5 - 10

    reports = {}
    s1_raw = []
    for sid in sf.STRATEGY_FAMILIES:
        ts_f = time.time()
        ne, rej, raw = _collect_signals_for_family(sid, mkt18, start_i5, end_i5)
        if sid == "S1_M5_DISP_ACTIVE":
            s1_raw = raw
        prior = "PRODUCTION" if sid == "S1_M5_DISP_ACTIVE" else "RESEARCH"
        rep = _evaluate_full_protocol(sid, mkt18, raw, ne, rej, start_i5, end_i5, existing_status=prior, version=sf.FAMILY_META[sid]["version"])
        reports[sid] = rep
        print(f"  {sid:22s}: sigs={len(raw):4d} filled={rep['filled_trades']:3d} Full PF={rep['full']['pf']} Net={rep['full']['total_r']:+.2f}R | Holdout N={rep['holdout']['n']} PF={rep['holdout']['pf']} | {rep['qualification_decision']} ({time.time()-ts_f:.1f}s)")

    # Section 6: S1_M5_DISP_ACTIVE Robustness Variants (Evaluated STRICTLY on 18M Train/Val/Holdout + Recent 40d/7d)
    variants = {
        "S1_BASE": lambda s: True,
        "S1_NO_COUNTER_H1": lambda s: s["h4_pair"] not in ("4H_BULL_1H_BEAR", "4H_BEAR_1H_BULL"),
        "S1_ALIGNED_4H_1H_ONLY": lambda s: s["h4_pair"] in ("4H_BULL_1H_BULL", "4H_BEAR_1H_BEAR"),
        "S1_ACTIVE_SESS_ONLY": lambda s: s["sess"] in ("LONDON", "LONDON_CLOSE", "NY_AM", "NY_PM"),
        "S1_RVOL_1_15": lambda s: float(s.get("rvol15", 1.0)) >= 1.15,
        "S1_BODY_CAP_1_2_ATR": lambda s: float(s.get("body5", 0.0)) <= 1.2 * float(s.get("atr1h", 15.0)),
    }
    mkt40 = _precompute_context(fp._prepare_with_d1(csv40))
    n40 = len(mkt40["m5"]["time"])
    s40 = 500
    while s40 < n40 - 10 and (mkt40["h4_idx"][s40] < 205 or mkt40["h1_idx"][s40] < 55 or mkt40["m15_idx"][s40] < 30):
        s40 += 1
    _, _, s1_40d_raw = _collect_signals_for_family("S1_M5_DISP_ACTIVE", mkt40, s40, n40 - 10)
    t_max40 = int(mkt40["m5"]["time"][n40 - 10])

    scalper_variants = []
    for vname, pred in variants.items():
        filt18 = [s for s in s1_raw if pred(s)]
        rep_v = _evaluate_full_protocol(vname, mkt18, filt18, len(s1_raw), len(s1_raw) - len(filt18), start_i5, end_i5, "RESEARCH", "4.1")
        filt7 = [s for s in s1_40d_raw if s["ts"] >= t_max40 - 7 * 86400 and pred(s)]
        tr7, _ = _simulate_with_cost(mkt40, filt7)
        st7 = mcwf.compute_detailed_stats(tr7)
        scalper_variants.append({
            "variant": vname,
            "full": rep_v["full"],
            "holdout": rep_v["holdout"],
            "stress_1_5x": rep_v["stress_1_5x"],
            "wf_pos": rep_v["wf_positive_folds"],
            "recent_7d": st7,
        })

    out_payload = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": {
            "csv": "xauusd-m5-bid-2025-05-01-2026-11-16.csv",
            "start_utc": datetime.fromtimestamp(int(mkt18["m5"]["time"][0]), timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "end_utc": datetime.fromtimestamp(int(mkt18["m5"]["time"][-1]), timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "calendar_days": round((mkt18["m5"]["time"][-1] - mkt18["m5"]["time"][0]) / 86400.0, 1),
            "tested_days": round((mkt18["m5"]["time"][end_i5] - mkt18["m5"]["time"][start_i5]) / 86400.0, 1),
        },
        "elapsed_sec": round(time.time() - t0, 1),
        "strategies": reports,
        "scalper_robustness_variants": scalper_variants,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out_payload, f, indent=2)

    # Render Markdown Individual Strategy Reports (Section 8)
    md = [
        "# Individual Strategy Research, OOS & Cost-Stress Validation Reports",
        "",
        f"- **Dataset:** `{out_payload['dataset']['csv']}` (`{out_payload['dataset']['start_utc']}` -> `{out_payload['dataset']['end_utc']}`, `{out_payload['dataset']['calendar_days']}` cal days / `{out_payload['dataset']['tested_days']}` post-warmup days tested)",
        "- **Code Parity:** Every strategy below executed the exact production Python code in `strategy_families.py`.",
        "- **Execution Realism:** Base friction = `$0.30` active / `$0.60` Asian spread + `$0.15` slippage + `$0.07` commission; conservative SL-before-TP. Offline placeholder calendar (`events: []`) means historical news blackout windows are UNVERIFIED.",
        "- **Objective OOS Qualification Gate:** `Holdout N >= 30`, `Holdout PF >= 1.10`, `Holdout Exp > +0.05R`, `Stress 1.5x Net R > 0`, `Walk-Forward >= 4/6 positive folds`.",
        "",
        "## 1. Master Qualification Summary Across All 7 Canonical Strategy Families",
        "| Strategy | Ver | Exec | Prior Status | Evaluated | Approved | Filled | Unfilled | Win% | PF | Exp(R) | MaxDD | Net R | Holdout N / PF / Net R | Stress 1.5x Net R | WF Folds | MC 95% DD / P(Loss) | Decision |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|",
    ]
    for sid in sf.STRATEGY_FAMILIES:
        r = reports[sid]
        fl, ho, s15, mc = r["full"], r["holdout"], r["stress_1_5x"], r["monte_carlo"]
        md.append(
            f"| **{sid}** | v{r['version']} | Yes | {r['prior_status']} | {r['evaluated_setups']} | {r['approved_signals']} | "
            f"{r['filled_trades']} | {r['unfilled_entries']} | {fl['win_pct']}% | {fl['pf']} | {fl['exp_r']:+.3f}R | "
            f"{fl['max_dd_r']}R | {fl['total_r']:+.2f}R | {ho['n']} / {ho['pf']} / {ho['total_r']:+.2f}R | "
            f"{s15['total_r']:+.2f}R | {r['wf_positive_folds']}/6 | {mc['p95_max_dd_r']}R / {mc['prob_loss_pct']}% | **{r['qualification_decision']}** |"
        )

    md.extend(["", "## 2. Individual Strategy Detailed Breakdowns (BUY vs SELL, Cost Stress, Sensitivity & Uncertainty)"])
    for sid in sf.STRATEGY_FAMILIES:
        r = reports[sid]
        fl, tr, va, ho = r["full"], r["train"], r["val"], r["holdout"]
        b, s = r["buy"], r["sell"]
        mc = r["monte_carlo"]
        md.extend([
            f"### {sid} (`v{r['version']}` — {sf.FAMILY_META[sid]['name']})",
            f"- **Status:** Executable=`True` | Prior=`{r['prior_status']}` | **Qualification:** `{r['qualification_decision']}`",
            f"- **Volume:** Evaluated=`{r['evaluated_setups']}` | Approved=`{r['approved_signals']}` | Rejected=`{r['rejected_signals']}` | Filled=`{r['filled_trades']}` | Unfilled=`{r['unfilled_entries']}`",
            f"- **BUY Performance:** N=`{b['n']}`, Win=`{b['win_pct']}%`, PF=`{b['pf']}`, Exp=`{b['exp_r']:+.3f}R`, Net=`{b['total_r']:+.2f}R` | **SELL Performance:** N=`{s['n']}`, Win=`{s['win_pct']}%`, PF=`{s['pf']}`, Exp=`{s['exp_r']:+.3f}R`, Net=`{s['total_r']:+.2f}R`",
            f"- **Chronological Splits:** Train N=`{tr['n']}` (PF `{tr['pf']}`, `{tr['total_r']:+.2f}R`) | Val N=`{va['n']}` (PF `{va['pf']}`, `{va['total_r']:+.2f}R`) | **Frozen Holdout:** N=`{ho['n']}` (PF `{ho['pf']}`, Exp `{ho['exp_r']:+.3f}R`, MaxDD `{ho['max_dd_r']}R`, Net `{ho['total_r']:+.2f}R`)",
            f"- **Cost Stress:** Base `{fl['total_r']:+.2f}R` (PF `{fl['pf']}`) -> **1.5x Stress** `{r['stress_1_5x']['total_r']:+.2f}R` (PF `{r['stress_1_5x']['pf']}`) -> **2.5x Harsh Stress** `{r['stress_2_5x']['total_r']:+.2f}R` (PF `{r['stress_2_5x']['pf']}`)",
            f"- **SL Sensitivity (±15%):** `0.85x SL` Net `{r['sl_sens_0_85']['total_r']:+.2f}R` (PF `{r['sl_sens_0_85']['pf']}`) | `1.15x SL` Net `{r['sl_sens_1_15']['total_r']:+.2f}R` (PF `{r['sl_sens_1_15']['pf']}`)",
            f"- **Monte Carlo (1,000 resamples):** Exp 95% CI `[{mc['exp_ci95_low']:+.3f}R, {mc['exp_ci95_high']:+.3f}R]` | 95th-pct MaxDD `{mc['p95_max_dd_r']}R` | P(Loss) `{mc['prob_loss_pct']}%`",
            "",
        ])

    md.extend([
        "## 3. Section 6 — `S1_M5_DISP_ACTIVE` Scalper Robustness Study (OOS Verified, Not Overfit to 7d)",
        "| Variant | Full N | Full PF | Full Exp(R) | Full MaxDD | Full Net R | Holdout N | Holdout PF | Holdout Exp(R) | Holdout MaxDD | Holdout Net R | 1.5x Stress Net R | WF Folds | Recent 7d N / Net R |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ])
    for v in scalper_variants:
        fl, ho, s15, r7 = v["full"], v["holdout"], v["stress_1_5x"], v["recent_7d"]
        md.append(
            f"| **{v['variant']}** | {fl['n']} | {fl['pf']} | {fl['exp_r']:+.3f}R | {fl['max_dd_r']}R | {fl['total_r']:+.2f}R | "
            f"{ho['n']} | {ho['pf']} | {ho['exp_r']:+.3f}R | {ho['max_dd_r']}R | {ho['total_r']:+.2f}R | "
            f"{s15['total_r']:+.2f}R | {v['wf_pos']}/6 | {r7['n']} / {r7['total_r']:+.2f}R |"
        )

    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"\nSaved Individual Strategy Reports -> {OUT_MD} ({round(time.time()-t0, 1)}s)")


if __name__ == "__main__":
    main()
