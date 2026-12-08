#!/usr/bin/env python3
"""
Deep 40-Day & 20-Day Diagnostic (2026-10-22 to 2026-12-02):
1. Evaluates v3.0 (E5 Runner + 0.01-lot Fixed 1.5R) on fresh Dukascopy M5 data.
2. Logs per-trigger performance and exact candidate rejection counters.
3. Evaluates the 9-Agent Coordinator across the last 20 days to see why the web dashboard went quiet.
"""
import datetime
import os
import sys
from bisect import bisect_right
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import backtest_live_scanner as bt
import gold_config as cfg
import gold_coordinator as coord
import replay_backtest as rb

RECENT_CSV = os.path.join(HERE_DATA := os.path.join(ROOT, "data"), "xauusd-m5-recent-40d.csv")
REPORT_MD = os.path.join(HERE, "RECENT_40D_DIAGNOSTIC.md")


def prepare_recent():
    bt.DATA_CSV = RECENT_CSV
    return bt.prepare_market()


def run_with_rejections(mkt, start_ts, cfg_sim):
    """Run v3.0 strategy starting from start_ts, counting candidate triggers & rejection reasons."""
    m5 = mkt["m5"]
    m15 = mkt["m15"]
    n5 = len(m5["close"])
    trades = []
    rejects = Counter()
    busy_until = -1
    last_trigger_bar = defaultdict(lambda: -999)
    enabled = set(cfg_sim["triggers"])
    cooldown_bars = cfg_sim.get("cooldown_bars", 12)

    for i in range(500, n5 - 5):
        if m5["time"][i] < start_ts:
            continue
        sess = mkt["sessions"][i]
        if sess == "WEEKEND":
            continue

        k15 = mkt["m15_idx"][i]
        kh1 = mkt["h1_idx"][i]
        kh4 = mkt["h4_idx"][i]
        if k15 < 25 or kh1 < 55 or kh4 < 205:
            continue

        trend4h = mkt["h4_trend"][kh4]
        atr1h = mkt["h1_atr"][kh1] or 15.0
        rvol15 = mkt["m15_rvol"][k15] or 1.0

        o5, h5, l5, c5 = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
        rng5 = max(h5 - l5, 1e-6)
        body5 = abs(c5 - o5)
        eff5 = body5 / rng5
        prev_m5_low = min(m5["low"][i - 6:i])
        prev_m5_high = max(m5["high"][i - 6:i])
        true_swing_hi6 = max(m5["high"][i - 5:i + 1])
        true_swing_lo6 = min(m5["low"][i - 5:i + 1])

        cand = None
        if "M5_FAST_SELL" in enabled and c5 < o5 and body5 >= max(4.5, 0.28 * atr1h) and eff5 >= 0.55 and c5 < prev_m5_low:
            cand = ("M5_FAST_SELL", "SELL", h5, l5, c5, true_swing_hi6)
        elif "M5_FAST_BUY" in enabled and c5 > o5 and body5 >= max(5.5, 0.28 * atr1h) and eff5 >= 0.60 and c5 > prev_m5_high:
            cand = ("M5_FAST_BUY", "BUY", h5, l5, c5, true_swing_lo6)
        elif mkt["m15_just_closed"][i]:
            mo, mh, ml, mc = m15["open"][k15], m15["high"][k15], m15["low"][k15], m15["close"][k15]
            mrng = max(mh - ml, 1e-6)
            mbody = abs(mc - mo)
            meff = mbody / mrng
            mprev_lo = min(m15["low"][k15 - 8:k15])
            mprev_hi = max(m15["high"][k15 - 8:k15])
            c3_red = all(m15["close"][k15 - j] < m15["open"][k15 - j] for j in (0, 1, 2))
            c3_lh = m15["high"][k15] < m15["high"][k15 - 1] < m15["high"][k15 - 2]
            c3_drop = m15["open"][k15 - 2] - mc
            if "STAIR_STEP_SELL" in enabled and c3_red and c3_lh and c3_drop >= max(6.0, 0.4 * atr1h) and mc < mprev_lo:
                cand = ("STAIR_STEP_SELL", "SELL", mh, ml, mc, m15["high"][k15 - 1])
            elif "M15_DISP_SELL" in enabled and mc < mo and mbody >= max(0.60 * atr1h, 10.0) and meff >= 0.55 and mc < mprev_lo:
                cand = ("M15_DISP_SELL", "SELL", mh, ml, mc, mh)
            elif "M15_DISP_BUY" in enabled and mc > mo and mbody >= max(0.60 * atr1h, 10.0) and meff >= 0.55 and mc > mprev_hi:
                cand = ("M15_DISP_BUY", "BUY", mh, ml, mc, ml)

        if cand is None and "DYNAMIC_BREAK_SELL" in enabled:
            m15_lo8 = min(m15["low"][k15 - 7:k15 + 1])
            m15_hi3 = max(m15["high"][k15 - 2:k15 + 1])
            if m5["close"][i - 1] > m15_lo8 - 1.50 and c5 <= m15_lo8 - 1.50:
                cand = ("DYNAMIC_BREAK_SELL", "SELL", h5, l5, c5, m15_hi3)
        if cand is None and "DYNAMIC_BREAK_BUY" in enabled:
            m15_hi8 = max(m15["high"][k15 - 7:k15 + 1])
            m15_lo3 = min(m15["low"][k15 - 2:k15 + 1])
            if m5["close"][i - 1] < m15_hi8 + 1.50 and c5 >= m15_hi8 + 1.50:
                cand = ("DYNAMIC_BREAK_BUY", "BUY", h5, l5, c5, m15_lo3)

        if cand is None:
            continue

        trig, side, t_hi, t_lo, t_cl, sw_ext = cand
        if i <= busy_until:
            rejects["ACTIVE_TRADE_BUSY"] += 1
            continue
        if sess == "ROLLOVER":
            rejects["ROLLOVER"] += 1
            continue
        if i - last_trigger_bar[trig] < cooldown_bars:
            rejects["COOLDOWN"] += 1
            continue
        if trend4h == "NEUTRAL":
            rejects["4H_NEUTRAL"] += 1
            continue
        if (side == "BUY" and trend4h != "BULL") or (side == "SELL" and trend4h != "BEAR"):
            rejects["4H_OPPOSITE"] += 1
            continue
        if rvol15 < 1.2:
            rejects["RVOL<1.2"] += 1
            continue

        entry_px = (t_cl - 0.40 * (t_cl - t_lo)) if side == "BUY" else (t_cl + 0.40 * (t_hi - t_cl))
        raw_dist = ((entry_px - sw_ext) if side == "BUY" else (sw_ext - entry_px)) + 1.50
        if raw_dist > max(12.0, 1.65 * atr1h):
            rejects["SL>1.65xATR_CHASED"] += 1
            continue
        sl_dist = max(raw_dist, max(5.0, 0.75 * atr1h))
        sl_px = entry_px - sl_dist if side == "BUY" else entry_px + sl_dist

        sim_cfg = dict(cfg_sim, limit_bars=5)
        res = bt.simulate_trade(m5, i + 1, side, entry_px, sl_px, sim_cfg)
        if res is None:
            rejects["RETRACE_UNFILLED_OR_SL_PREFILL"] += 1
            continue

        last_trigger_bar[trig] = i
        busy_until = res["exit_idx"]
        res["trig"] = trig
        res["side"] = side
        trades.append(res)

    return trades, rejects


def audit_9agent_20d(start_ts_20d):
    cfg.load_yaml_overrides()
    cfg.SIGNAL_DIAG_ENABLED = False
    cfg.USE_DB_STORE = False

    src = rb.ReplaySource(RECENT_CSV)
    # Use clean local calendar covering historical range to avoid missing/future issues
    import tempfile, json
    cal_file = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump({"last_verified": "2026-12-01", "events": []}, cal_file)
    cal_file.close()

    m15 = src.sets["M15"]
    m5 = src.sets["M5"]
    block_counts = Counter()
    approved_trades = []
    busy_ts = 0
    steps = 0

    for idx in range(len(m15["time"])):
        end_t = m15["end"][idx]
        if end_t < start_ts_20d:
            continue
        if end_t <= busy_ts:
            continue
        src.cursor = end_t
        steps += 1
        now_dt = datetime.datetime.fromtimestamp(end_t, tz=datetime.timezone.utc)
        for side in ("BUY", "SELL"):
            r = coord.audit_trade_setup(src, side, now=now_dt, ignore_time=False, calendar_path=cal_file.name)
            if r.get("approved"):
                a4 = r["agent_4"]
                i0 = bisect_right(m5["time"], end_t)
                sim_res = rb.simulate(m5, i0, side, a4["entry"], a4["sl"], a4["tp1"], a4["tp2"], a4["lot"])
                if sim_res:
                    approved_trades.append(sim_res)
                    busy_ts = sim_res["exit_ts"]
                    break
            else:
                dec = r.get("decision") or ""
                # Bucket main reasons
                if "Weekend" in dec or "weekend" in dec:
                    block_counts["Weekend Closed"] += 1
                else:
                    parts = dec.replace("BLOCKED: ", "").replace("WAIT: ", "").split("; ")
                    for p in parts:
                        if "Killzone ke bahar" in p:
                            block_counts["Outside ICT Killzone (config.yaml require_killzone=true)"] += 1
                        elif "4H trend" in p:
                            block_counts["4H Trend Alignment Mismatch"] += 1
                        elif "liquidity sweep+reclaim nahi" in p:
                            block_counts["No 16-bar M15 Liquidity Sweep+Reclaim"] += 1
                        elif "Confluence Score" in p:
                            block_counts["ICT Confluence Score < 70"] += 1
                        elif "VWAP alignment failed" in p:
                            block_counts["VWAP Hard Gate Alignment Failed"] += 1
                        elif "RVOL kam" in p:
                            block_counts["Low RVOL (< 1.2x)"] += 1
                        elif "Rollover" in p:
                            block_counts["Daily Rollover Window"] += 1
                        elif "CHoCH / MSS abhi nahi" in p:
                            block_counts["Sweep Found But No MSS/CHoCH Yet"] += 1
                        elif "bohot door nikal" in p or "Chasing" in p:
                            block_counts["Chasing Distance Block (>1.75x ATR)"] += 1
                        elif "Risk skip" in p or "Balance" in p or "Risk" in p:
                            block_counts["Risk/Balance Cap ($150 account vs SL)"] += 1
                        elif p.strip():
                            block_counts[p[:45]] += 1
    os.unlink(cal_file.name)
    return steps, approved_trades, block_counts


if __name__ == "__main__":
    mkt = prepare_recent()
    ts_40d = int(datetime.datetime(2026, 10, 22, 0, 0, tzinfo=datetime.timezone.utc).timestamp())
    ts_20d = int(datetime.datetime(2026, 11, 12, 0, 0, tzinfo=datetime.timezone.utc).timestamp())

    V3_TRIGS = ["M5_FAST_SELL", "M5_FAST_BUY", "DYNAMIC_BREAK_SELL", "DYNAMIC_BREAK_BUY", "M15_DISP_SELL", "M15_DISP_BUY", "STAIR_STEP_SELL"]

    lines = ["# 📊 Fresh 40-Day & 20-Day Diagnostic Report (`2026-10-22` to `2026-12-02`)\n"]
    for label, ts_start, weeks in [("Last 40 Days (Oct 22 - Dec 2)", ts_40d, 40.0 / 7.0), ("Last 20 Days (Nov 12 - Dec 2)", ts_20d, 20.0 / 7.0)]:
        lines.append(f"## {label}")
        for mode_name, extra in [
            ("v3.0 E5 Runner (60%@1.5R BE, 40%@2.5R)", {"fixed_tp_r": None, "tp1_r": 1.5, "tp2_r": 2.5, "partial_tp1": 0.6, "move_be_on_tp1": True, "be_r": None}),
            ("v3.0 Fixed 1.5R (for 0.01 lot)", {"fixed_tp_r": 1.5, "be_r": None}),
        ]:
            cfg_s = dict({"triggers": V3_TRIGS, "cooldown_bars": 12}, **extra)
            tr, rej = run_with_rejections(mkt, ts_start, cfg_s)
            m = bt.calc_metrics(tr)
            spw = round(m["n"] / weeks, 1)
            msg = f"- **{mode_name}:** `N={m['n']}` (`{spw}/week`) | `Win={m['win_pct']}%` | `PF={m['pf']}` | `TotalR={m['total_r']:+.2f}R` | `MaxDD={m['max_dd_r']:.2f}R`"
            print(msg)
            lines.append(msg)
            by_t = defaultdict(list)
            for t in tr:
                by_t[t["trig"]].append(t)
            for k, arr in sorted(by_t.items()):
                tm = bt.calc_metrics(arr)
                tmsg = f"  - `{k}`: `N={tm['n']}`, `Win={tm['win_pct']}%`, `PF={tm['pf']}`, `TotR={tm['total_r']:+.2f}R`"
                print(tmsg)
                lines.append(tmsg)
            if "Runner" in mode_name:
                lines.append("  - **Rejection Reasons:** " + ", ".join(f"`{k}: {v}`" for k, v in rej.most_common()))
                print("  Rejections:", rej.most_common())

    steps, app_tr, blk = audit_9agent_20d(ts_20d)
    lines.append(f"\n## 9-Agent Web Dashboard Audit — Last 20 Days ({steps} M15 Scans = {steps*2} Side Evaluations)")
    if app_tr:
        wins = sum(1 for x in app_tr if x["R"] > 0)
        tot_r = sum(x["R"] for x in app_tr)
        gp = sum(x["R"] for x in app_tr if x["R"] > 0)
        gl = -sum(x["R"] for x in app_tr if x["R"] < 0)
        pf = round(gp / gl, 2) if gl > 0 else 99.0
        summary_9a = f"- **9-Agent Approved:** `N={len(app_tr)}` | `Win={100*wins/len(app_tr):.1f}%` | `PF={pf}` | `TotalR={tot_r:+.2f}R`"
    else:
        summary_9a = "- **9-Agent Approved:** `N=0` (**ZERO trades approved in 20 days!**)"
    print(summary_9a)
    lines.append(summary_9a)
    lines.append("- **Top Blocking Reasons Across 20 Days:**")
    for k, v in blk.most_common(10):
        bmsg = f"  - `{k}`: **{v}** times"
        print(bmsg)
        lines.append(bmsg)

    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Saved report to {REPORT_MD}")
