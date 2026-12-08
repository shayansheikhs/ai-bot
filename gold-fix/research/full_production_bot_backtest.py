#!/usr/bin/env python3
"""
Complete Production Bot Multi-Window Backtest & Portfolio Comparison (Sections 7 & 9).

Loads verified non-mocked Track A (`gold_coordinator.audit_trade_setup`) replay
cache from `research/track_a_replay_cache.json`, executes Track B (`S1_M5_DISP_ACTIVE`)
and candidate `MOMENTUM_CONTINUATION` (`strategy_families.py`), and enforces shared
portfolio exposure (`MAX_OPEN_POSITIONS=1`) & duplicate setup prevention across:
  - RECENT_40D (`2026-08-02 22:00 UTC -> 2026-12-01 21:00 UTC`, 121.0 cal days / 75.7 tested days):
      Last 7d, Last 14d, Last 30d
  - HISTORICAL_18M (`2025-05-01 00:00 UTC -> 2026-11-15 23:55 UTC`, 564.0 cal days / 516.8 tested days):
      Last 90d, Last 6m (180d), Last 12m (365d), Full Available Historical Period

Explicit Execution Realism Disclosure:
  - Dukascopy CSV contains historical bid OHLCV bars (variable spread modeled: $0.30 active / $0.60 Asian).
  - Stress 1.5x scenario tests 1.5x spread + $0.22 slippage + $0.10 commission.
  - Historical news blackout timestamps are UNVERIFIED offline (`events: []`).
"""

import argparse
import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import agent_scalper as scap
import backtest_live_scanner as bt
import gold_config as cfg
import hf_strategy_lab as r1
import monte_carlo_wf as mcwf
import multi_strategy_research_suite as msr
import replay_backtest as rb
import replay_cache_guard as rcg
import strategy_families as sf

REPORT_MD = os.path.join(HERE, "FULL_PRODUCTION_BOT_REPORT.md")
REPORT_JSON = os.path.join(HERE, "full_production_bot_report.json")
CACHE_JSON = os.path.join(HERE, "track_a_replay_cache.json")


class FastReplaySource:
    """Zero-lookahead causal MarketData wrapper backed by pre-aligned historical bars."""

    is_demo = True
    live_broker_verified = False
    is_realtime_verified = False
    is_delayed = False
    candles_delayed = False
    is_proxy = False
    name = "HISTORICAL_REPLAY"
    feed_classification = "HISTORICAL_REPLAY"
    data_quality = "HISTORICAL_REPLAY"
    symbol = "XAUUSD"

    def __init__(self, mkt):
        self.mkt = mkt
        self.i5 = 0
        self._cache = {}

    def set_i5(self, i5):
        self.i5 = i5
        self._cache.clear()

    def find_optional(self, *args, **kwargs):
        return None

    def calc_margin(self, *args, **kwargs):
        return 100.0

    def get_account(self):
        return {
            "balance": 10000.0,
            "equity": 10000.0,
            "margin_free": 10000.0,
            "leverage": 100,
            "login": 99999,
            "trade_allowed": False,
        }

    def get_symbol_info(self):
        return {
            "point": 0.01,
            "digits": 2,
            "tick_size": 0.01,
            "tick_value": 1.0,
            "contract_size": 100.0,
            "volume_min": 0.01,
            "volume_max": 100.0,
            "volume_step": 0.01,
            "spread_points": 30,
            "trade_allowed": True,
        }

    def get_open_positions(self):
        return []

    def get_pending_orders(self):
        return []

    def get_tick(self):
        c = float(self.mkt["m5"]["close"][self.i5])
        t = int(self.mkt["m5"]["time"][self.i5])
        sess = self.mkt["sessions"][self.i5]
        sp = 0.60 if sess == "ASIAN" else 0.30
        return {"bid": round(c, 2), "ask": round(c + sp, 2), "time": t, "age_sec": 0.0}

    def get_rates(self, tf, count):
        key = (tf, count)
        if key in self._cache:
            return self._cache[key]
        if tf == "M5":
            b, end = self.mkt["m5"], self.i5 + 1
        elif tf == "M15":
            b, end = self.mkt["m15"], self.mkt["m15_idx"][self.i5] + 1
        elif tf == "H1":
            b, end = self.mkt["h1"], self.mkt["h1_idx"][self.i5] + 1
        elif tf == "H4":
            b, end = self.mkt["h4"], self.mkt["h4_idx"][self.i5] + 1
        elif tf == "D1":
            b, end = self.mkt["d1"], self.mkt["d1_idx"][self.i5] + 1
        else:
            return None
        s = max(0, end - int(count))
        res = {k: v[s:end] for k, v in b.items() if isinstance(v, list)}
        self._cache[key] = res
        return res


def _prepare_with_d1(csv_path):
    bt.DATA_CSV = csv_path
    mkt = r1.augment_market(bt.prepare_market())
    d1 = rb._resample(mkt["h4"], 86400)
    d1_idx = []
    kd = 0
    nd = len(d1["time"])
    for t in mkt["m5"]["time"]:
        while kd + 1 < nd and d1["time"][kd + 1] <= t:
            kd += 1
        d1_idx.append(kd)
    mkt["d1"] = d1
    mkt["d1_idx"] = d1_idx
    return mkt


def _run_track_b_scalper(mkt, start_i5):
    """Run actual production agent_scalper.evaluate_scalper_signal across non-weekend M5 bars."""
    import advanced_desk_engine as ade
    orig_estop = ade.is_emergency_stop_active
    ade.is_emergency_stop_active = lambda: False

    src = FastReplaySource(mkt)
    m5 = mkt["m5"]
    n5 = len(m5["close"])
    scans = []
    signals = []
    seen_keys = set()
    try:
        for i5 in range(start_i5, n5 - 10):
            sess = mkt["sessions"][i5]
            if sess in ("WEEKEND", "ROLLOVER"):
                continue
            kh4 = mkt["h4_idx"][i5]
            kh1 = mkt["h1_idx"][i5]
            k15 = mkt["m15_idx"][i5]
            if kh4 < 205 or kh1 < 55 or k15 < 30:
                continue
            src.set_i5(i5)
            tr1 = mkt["h1_trend"][kh1]
            tr4 = mkt["h4_trend"][kh4]
            atr1h = max(mkt["h1_atr"][kh1] or 15.0, 5.0)
            sig = scap.evaluate_scalper_signal(src, trend_1h=tr1, trend_4h=tr4, atr_1h=atr1h, ignore_time=True)
            ts = int(m5["time"][i5])
            app_side = sig.get("side") if sig else None
            scans.append({"i5": i5, "ts": ts, "sess": sess, "buy_app": app_side == "BUY", "sell_app": app_side == "SELL"})
            if sig and sig.get("approved"):
                k = sig.get("key")
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                signals.append({
                    "i5": i5,
                    "ts": ts,
                    "track": "TRACK_B_SCALPER_S1",
                    "side": sig["side"],
                    "strategy": "S1_M5_DISP_ACTIVE",
                    "entry": float(sig["entry"]),
                    "sl": float(sig["sl"]),
                    "tp_r": 1.5,
                    "limit_bars": 4 if str(sig.get("order_type", "LIMIT")).upper() == "LIMIT" else 0,
                    "sess": sess,
                    "regime": f"4H_{tr4}_1H_{tr1}",
                    "h4_tier": tr4,
                    "key": k,
                })
    finally:
        ade.is_emergency_stop_active = orig_estop
    return scans, signals


def _run_momentum_continuation(mkt, start_i5):
    """Execute independent Family B (MOMENTUM_CONTINUATION) across M15 closes via strategy_families."""
    msr._precompute_context(mkt)
    _, _, raw = msr._collect_signals_for_family("MOMENTUM_CONTINUATION", mkt, start_i5, len(mkt["m5"]["time"]) - 10)
    out = []
    for s in raw:
        out.append({
            "i5": s["i5"],
            "ts": s["ts"],
            "track": "CANDIDATE_MOMENTUM_CONT",
            "side": s["side"],
            "strategy": "MOMENTUM_CONTINUATION",
            "entry": float(s["entry"]),
            "sl": float(s["sl"]),
            "tp_r": float(s.get("tp_r", 1.6)),
            "limit_bars": int(s.get("limit_bars", 4)),
            "sess": s["sess"],
            "regime": s["regime"],
            "h4_tier": s.get("h4_pair", "UNKNOWN"),
            "key": f"MOM_{s['side']}_{s['ts']}",
        })
    return out


def _simulate_signals(mkt, raw_signals, t_start=0, t_end=10**12, spread_mult=1.0, slippage_usd=0.15, commission_usd=0.07):
    m5 = mkt["m5"]
    ordered = sorted([s for s in raw_signals if t_start <= s["ts"] <= t_end], key=lambda x: (x["i5"], 0 if x["track"] == "TRACK_A_COORDINATOR" else 1, x["side"]))
    trades = []
    busy_until = -1
    last_sig_i5 = -999
    unique_keys = set()
    unfilled = 0

    for s in ordered:
        i5 = s["i5"]
        if i5 <= busy_until or (i5 - last_sig_i5) < 3:
            continue
        unique_keys.add(s["key"])
        base_sp = 0.60 if s["sess"] == "ASIAN" else 0.30
        sp = round(base_sp * spread_mult, 3)
        res = mcwf.simulate_trade_with_friction(
            m5,
            i5 + 1,
            s["side"],
            s["entry"],
            s["sl"],
            fixed_tp_r=float(s.get("tp_r", 1.5)),
            limit_bars=int(s.get("limit_bars", 4)),
            max_hold=144,
            spread_usd=sp,
            slippage_usd=slippage_usd,
            commission_usd=commission_usd,
        )
        if res is None:
            unfilled += 1
            continue
        res["ts"] = s["ts"]
        res["track"] = s["track"]
        res["strategy"] = s["strategy"]
        res["sess"] = s["sess"]
        res["regime"] = s["regime"]
        res["h4_tier"] = s["h4_tier"]
        res["side"] = s["side"]
        trades.append(res)
        last_sig_i5 = i5
        busy_until = res["exit_idx"]
    return trades, len(unique_keys), unfilled


def _pack(scans, trs, uniq, unf, raw_sigs, days, t_start, t_end):
    raw_w = [x for x in raw_sigs if t_start <= x["ts"] <= t_end]
    buys = sum(1 for x in raw_w if x["side"] == "BUY")
    sells = sum(1 for x in raw_w if x["side"] == "SELL")
    waits = max(0, len(scans) - buys - sells)
    st = mcwf.compute_detailed_stats(trs)
    return {
        "scans": len(scans),
        "buy_approved": buys,
        "sell_approved": sells,
        "wait_decisions": waits,
        "unique_signals": uniq,
        "filled_trades": st["n"],
        "unfilled": unf,
        "win_pct": st["win_pct"],
        "pf": st["pf"],
        "exp_r": st["exp_r"],
        "max_dd_r": st["max_dd_r"],
        "net_r": st["total_r"],
        "signals_per_day": round(uniq / max(days, 1.0), 2),
        "trades_per_day": round(st["n"] / max(days, 1.0), 2),
    }


def load_validated_cache(clean_cache=False):
    """Load Track A replay cache with strict SHA-256 dataset/code/config manifest validation."""
    if clean_cache:
        if os.path.exists(CACHE_JSON):
            os.remove(CACHE_JSON)
        import track_a_forensic_audit as tfa
        tfa.main()
    if not os.path.exists(CACHE_JSON):
        raise FileNotFoundError(
            f"Missing Track A clean replay cache: {CACHE_JSON}. "
            "Run `python research/full_production_bot_backtest.py --clean-cache` to regenerate."
        )
    with open(CACHE_JSON, "r", encoding="utf-8") as f:
        cache = json.load(f)
    rcg.validate_replay_cache(cache, invalidate_path=CACHE_JSON)
    return cache


def main(clean_cache=False):
    t_all = time.time()
    cache = load_validated_cache(clean_cache=clean_cache)

    # Normalize Track A tp_r cleanly
    def _prep_a(raw_list):
        out = []
        for s in raw_list:
            tp_r = 2.0
            if s.get("tp1") is not None and abs(s["entry"] - s["sl"]) > 0.1:
                tp_r = round(abs(s["tp1"] - s["entry"]) / abs(s["entry"] - s["sl"]), 2)
            out.append({**s, "tp_r": tp_r})
        return out

    sigs_a_40 = _prep_a(cache["recent_40d"]["approved_signals"])
    scans_a_40 = cache["recent_40d"]["scans"]
    meta_40 = cache["recent_40d"]["meta"]

    sigs_a_18 = _prep_a(cache["historical_18m"]["approved_signals"])
    scans_a_18 = cache["historical_18m"]["scans"]
    meta_18 = cache["historical_18m"]["meta"]

    mkt40 = _prepare_with_d1(os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv"))
    s40 = 500
    while s40 < len(mkt40["m5"]["time"]) - 10 and (mkt40["h4_idx"][s40] < 205 or mkt40["h1_idx"][s40] < 55 or mkt40["m15_idx"][s40] < 30):
        s40 += 1
    scans_b_40, sigs_b_40 = _run_track_b_scalper(mkt40, s40)
    sigs_m_40 = _run_momentum_continuation(mkt40, s40)

    mkt18 = _prepare_with_d1(os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv"))
    s18 = 500
    while s18 < len(mkt18["m5"]["time"]) - 10 and (mkt18["h4_idx"][s18] < 205 or mkt18["h1_idx"][s18] < 55 or mkt18["m15_idx"][s18] < 30):
        s18 += 1
    scans_b_18, sigs_b_18 = _run_track_b_scalper(mkt18, s18)
    sigs_m_18 = _run_momentum_continuation(mkt18, s18)

    windows_spec = [
        ("Last 7d", 7, mkt40, scans_a_40, scans_b_40, sigs_a_40, sigs_b_40, sigs_m_40, meta_40, s40),
        ("Last 14d", 14, mkt40, scans_a_40, scans_b_40, sigs_a_40, sigs_b_40, sigs_m_40, meta_40, s40),
        ("Last 30d", 30, mkt40, scans_a_40, scans_b_40, sigs_a_40, sigs_b_40, sigs_m_40, meta_40, s40),
        ("Last 90d", 90, mkt18, scans_a_18, scans_b_18, sigs_a_18, sigs_b_18, sigs_m_18, meta_18, s18),
        ("Last 6m (180d)", 180, mkt18, scans_a_18, scans_b_18, sigs_a_18, sigs_b_18, sigs_m_18, meta_18, s18),
        ("Last 12m (365d)", 365, mkt18, scans_a_18, scans_b_18, sigs_a_18, sigs_b_18, sigs_m_18, meta_18, s18),
        ("Full Historical (516.8d tested / 564.0d cal)", None, mkt18, scans_a_18, scans_b_18, sigs_a_18, sigs_b_18, sigs_m_18, meta_18, s18),
    ]

    all_windows = []
    full_prod_trades = []
    for label, d_spec, mkt, sa, sb, sig_a, sig_b, sig_m, dmeta, s_i5 in windows_spec:
        t_max = int(mkt["m5"]["time"][-10])
        t_min = int(mkt["m5"]["time"][s_i5])
        t_start = t_min if d_spec is None else max(t_min, t_max - int(d_spec * 86400))
        eff_days = max(1.0, (t_max - t_start) / 86400.0)

        sa_w = [x for x in sa if t_start <= x["ts"] <= t_max]
        sb_w = [x for x in sb if t_start <= x["ts"] <= t_max]

        ta, ua, unfa = _simulate_signals(mkt, sig_a, t_start, t_max)
        tb, ub, unfb = _simulate_signals(mkt, sig_b, t_start, t_max)
        tm, um, unfm = _simulate_signals(mkt, sig_m, t_start, t_max)
        tc, uc, unfc = _simulate_signals(mkt, sig_a + sig_b, t_start, t_max)
        tc_stress, ucs, unfcs = _simulate_signals(mkt, sig_a + sig_b, t_start, t_max, spread_mult=1.5, slippage_usd=0.22, commission_usd=0.10)
        t_front, uf, unff = _simulate_signals(mkt, sig_a + sig_b + sig_m, t_start, t_max)

        if d_spec is None:
            full_prod_trades = tc

        all_windows.append({
            "window": label,
            "dataset": dmeta["label"],
            "days": round(eff_days, 1),
            "track_a_coord": _pack(sa_w, ta, ua, unfa, sig_a, eff_days, t_start, t_max),
            "track_b_scalper": _pack(sb_w, tb, ub, unfb, sig_b, eff_days, t_start, t_max),
            "momentum_cont_research": _pack(sa_w, tm, um, unfm, sig_m, eff_days, t_start, t_max),
            "combined_prod": _pack(sb_w, tc, uc, unfc, sig_a + sig_b, eff_days, t_start, t_max),
            "combined_stress_1_5x": _pack(sb_w, tc_stress, ucs, unfcs, sig_a + sig_b, eff_days, t_start, t_max),
            "frontier_with_mom_cont": _pack(sb_w, t_front, uf, unff, sig_a + sig_b + sig_m, eff_days, t_start, t_max),
        })

    # Condition breakdown on Full Combined Production Portfolio
    cond_groups = defaultdict(list)
    for t in full_prod_trades:
        cond_groups[f"{t['track']} | {t['strategy']}"].append(t)
        cond_groups[f"Side | {t['side']}"].append(t)
        cond_groups[f"Session | {t['sess']}"].append(t)
    cond_rows = [{"bucket": k, **mcwf.compute_detailed_stats(grp)} for k, grp in sorted(cond_groups.items())]

    out_json = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datasets": {"recent_40d": meta_40, "historical_18m": meta_18},
        "elapsed_sec": round(time.time() - t_all, 1),
        "windows": all_windows,
        "full_condition_breakdown": cond_rows,
    }
    with open(REPORT_JSON, "w", encoding="utf-8") as f:
        json.dump(out_json, f, indent=2)

    md = [
        "# Complete Production Bot Backtest Report (Clean Non-Mocked Track A + Track B)",
        "",
        f"- **Generated (UTC):** `{out_json['generated_at_utc']}` | **Runtime:** `{out_json['elapsed_sec']}s`",
        f"- **`RECENT_40D` Dataset (`xauusd-m5-recent-40d.csv`):** `{meta_40['start_utc']}` -> `{meta_40['end_utc']}` (`{meta_40['calendar_days']}` calendar days; `{meta_40['tested_days']}` post-warmup days tested from `{meta_40['tested_start_utc']}`; `>72h` gaps: `{meta_40['gaps_over_72h']}`)",
        f"- **`HISTORICAL_18M` Dataset (`xauusd-m5-bid-2025-05-01-2026-11-16.csv`):** `{meta_18['start_utc']}` -> `{meta_18['end_utc']}` (`{meta_18['calendar_days']}` calendar days; `{meta_18['tested_days']}` post-warmup days tested from `{meta_18['tested_start_utc']}`; `>72h` gaps: `{meta_18['gaps_over_72h']}`)",
        "- **Modeled Friction & Execution Limitations:** Base = `$0.30` active / `$0.60` Asian spread + `$0.15` slip + `$0.07` comm; Stress 1.5x = `1.5x` spread + `$0.22` slip + `$0.10` comm; conservative SL-before-TP intrabar order. Shared exposure enforced (`MAX_OPEN_POSITIONS=1`, duplicate `<3`-bar prevention). Empty historical calendar (`events: []`) means historical news windows are **UNVERIFIED** (never represented as verified no-news).",
        "",
        "## 1. Combined Production Portfolio (`Track A Coordinator + Track B Scalper`, Shared Exposure)",
        "| Window | Days | BUY | SELL | WAIT | Unique | Filled | Win% | PF | Exp(R) | MaxDD | Net R | Sig/Day | Stress 1.5x Net R (PF) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for w in all_windows:
        c = w["combined_prod"]
        cs = w["combined_stress_1_5x"]
        md.append(
            f"| **{w['window']}** | {w['days']} | {c['buy_approved']} | {c['sell_approved']} | {c['wait_decisions']} | "
            f"{c['unique_signals']} | {c['filled_trades']} | {c['win_pct']}% | {c['pf']} | {c['exp_r']:+.3f}R | "
            f"{c['max_dd_r']}R | {c['net_r']:+.2f}R | {c['signals_per_day']} | {cs['net_r']:+.2f}R ({cs['pf']}) |"
        )

    md.extend([
        "",
        "## 2. Track-by-Track Breakdown (`Track A Coordinator` vs `Track B Scalper S1` vs `MOMENTUM_CONTINUATION [Borderline]`)",
        "| Window | Track | BUY | SELL | Unique | Filled | Win% | PF | Exp(R) | MaxDD | Net R |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for w in all_windows:
        for lbl, key in (
            ("Track A (Coordinator CLEAN)", "track_a_coord"),
            ("Track B (Scalper S1_M5_DISP_ACTIVE)", "track_b_scalper"),
            ("MOMENTUM_CONTINUATION (Research/Frontier)", "momentum_cont_research"),
            ("Combined Frontier (A+B+MOM_CONT)", "frontier_with_mom_cont"),
        ):
            t = w[key]
            md.append(
                f"| {w['window']} | {lbl} | {t['buy_approved']} | {t['sell_approved']} | {t['unique_signals']} | "
                f"{t['filled_trades']} | {t['win_pct']}% | {t['pf']} | {t['exp_r']:+.3f}R | {t['max_dd_r']}R | {t['net_r']:+.2f}R |"
            )

    w_full = all_windows[-1]
    md.extend([
        "",
        "## 3. Original Broken Harness vs Improved Clean Non-Mocked Replay Comparison (`Full 516.8d Tested`)",
        "| System Version | Track A Filled | Track B Filled | Combined Filled | Win% | PF | Exp(R) | MaxDD | Net R |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        "| **Prior Reported Baseline (Track A Broken `age_sec`/`swing_plan`)** | 0 | 626 | 626 | 47.0% | 1.21 | +0.114R | 22.84R | +71.45R |",
        f"| **Improved Clean Non-Mocked (`Track A + Track B`)** | {w_full['track_a_coord']['filled_trades']} | {w_full['track_b_scalper']['filled_trades']} | {w_full['combined_prod']['filled_trades']} | {w_full['combined_prod']['win_pct']}% | {w_full['combined_prod']['pf']} | {w_full['combined_prod']['exp_r']:+.3f}R | {w_full['combined_prod']['max_dd_r']}R | {w_full['combined_prod']['net_r']:+.2f}R |",
        "",
        "## 4. Full Period Breakdown by Track, Direction & Session (`Combined Production`)",
        "| Bucket | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for r in cond_rows:
        md.append(f"| `{r['bucket']}` | {r['n']} | {r['win_pct']}% | {r['pf']} | {r['exp_r']:+.3f}R | {r['max_dd_r']}R | {r['total_r']:+.2f}R |")

    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"Saved v2 Full Production Backtest Report -> {REPORT_MD} ({round(time.time()-t_all, 1)}s)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Complete Production Bot Multi-Window Backtest")
    p.add_argument("--clean-cache", action="store_true", help="Delete stale cache, regenerate clean Track A replay, and rerun")
    args = p.parse_args()
    main(clean_cache=args.clean_cache)
