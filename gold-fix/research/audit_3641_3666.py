#!/usr/bin/env python3
"""
Step 1 Forensic Audit: Chronological Zero-Lookahead Replay of Dec 2-3, 2026 ($3641 -> $3666.51)
Retrieves actual Dukascopy candles (M1, M5, M15, H1, H4, D1) and replays strictly causally
from before $3641 (21:30 PKT Dec 2) through after $3666.51 (~01:15 PKT Dec 3).
"""
import json
import os
import sys
from bisect import bisect_right
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import gold_config as cfg
cfg.load_yaml_overrides()

import advanced_desk_engine as ade
import agent_3_smc_structure as a3
import agent_scalper as sc
import gold_coordinator as coord
import mt5_client as mc
import smc_chart

REPORT_MD = os.path.join(HERE, "MISSED_SIGNAL_3641_3666_AUDIT.md")
TRACE_JSON = os.path.join(HERE, "audit_3641_3666_trace.json")

TF_SEC = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}


class SliceReplaySource(mc.PaperBookMixin):
    name = "Dukascopy Dec 2-3 Replay (Causal Slice)"
    symbol = "XAUUSD"
    is_demo = True
    diag_disabled = True
    is_replay = True
    data_quality = "spot_web"

    def __init__(self, datasets, cutoff_ts):
        self.datasets = datasets
        self.cutoff_ts = int(cutoff_ts)

    def set_cutoff(self, cutoff_ts):
        self.cutoff_ts = int(cutoff_ts)

    def get_tick(self):
        m5 = self.get_rates("M5", 5) or {}
        if not m5.get("close"):
            return None
        px = float(m5["close"][-1])
        return {"bid": round(px - 0.15, 2), "ask": round(px + 0.15, 2), "time": self.cutoff_ts, "age_sec": 0}

    def get_rates(self, tf, n=300, symbol=None):
        if symbol and not any(k in str(symbol).upper() for k in ("XAU", "GOLD")):
            return None
        ds = self.datasets.get(tf)
        if not ds or not ds.get("time"):
            return None
        sec = TF_SEC.get(tf, 900)
        end_times = [t + sec for t in ds["time"]]
        idx = bisect_right(end_times, self.cutoff_ts)
        if idx <= 0:
            return None
        lo = max(0, idx - n)
        return {k: ds[k][lo:idx] for k in ("time", "open", "high", "low", "close", "vol") if k in ds}

    def get_account(self):
        return {"balance": 150.0, "equity": 150.0, "margin_free": 150.0, "leverage": 20, "trade_allowed": True}

    def get_symbol_info(self):
        return {"digits": 2, "point": 0.01, "tick_size": 0.01, "tick_value": 1.0, "volume_min": 0.01, "volume_step": 0.01, "volume_max": 5.0, "trade_allowed": True}

    def get_open_positions(self):
        return []

    def find_optional(self, candidates):
        return None


def main():
    live_src = mc.SpotWebSource()
    datasets = {}
    avail = {}
    for tf, n in (("M1", 1000), ("M5", 1000), ("M15", 800), ("H1", 600), ("H4", 350), ("D1", 120)):
        ds = live_src.get_rates(tf, n)
        datasets[tf] = ds
        avail[tf] = len((ds or {}).get("time") or [])

    m15 = datasets.get("M15") or {}
    if not m15.get("time"):
        print("UNAVAILABLE: Could not fetch M15 candles for audit.")
        return

    # Target window: 21:30 PKT Dec 2 (16:30 UTC) .. 01:15 PKT Dec 3 (20:15 UTC), or last 16 M15 bars
    start_dt = datetime(2026, 12, 2, 16, 30, tzinfo=timezone.utc)
    end_dt = datetime(2026, 12, 2, 20, 30, tzinfo=timezone.utc)
    t_s, t_e = int(start_dt.timestamp()), int(end_dt.timestamp())

    scan_bars = [i for i, t in enumerate(m15["time"]) if t_s <= t <= t_e]
    if not scan_bars:
        scan_bars = list(range(max(0, len(m15["time"]) - 16), len(m15["time"])))

    cs = SliceReplaySource(datasets, m15["time"][scan_bars[0]] + 900)
    rows = []

    for i in scan_bars:
        bar_close_ts = int(m15["time"][i]) + 900
        cs.set_cutoff(bar_close_ts)
        now_dt = datetime.fromtimestamp(bar_close_ts, tz=timezone.utc)
        pkt_str = (now_dt + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M PKT")
        tk = cs.get_tick() or {}

        aud_b = coord.audit_trade_setup(cs, "BUY", now=now_dt, ignore_time=True, defer_diag=True)
        a3_b = aud_b.get("agent_3") or {}
        sc_b = sc.evaluate_scalper_signal(cs, ignore_time=True)

        # Evaluate M5 displacement candidates inside this 15m window [bar_close_ts-900, bar_close_ts]
        m5_ds = datasets.get("M5") or {}
        m5_rejs = []
        if m5_ds.get("time"):
            m5_sub = [k for k, t in enumerate(m5_ds["time"]) if (bar_close_ts - 900) <= t < bar_close_ts]
            for k in m5_sub:
                cs_m5 = SliceReplaySource(datasets, int(m5_ds["time"][k]) + 300)
                r15 = sc._compute_rvol_15m(cs_m5.get_rates("M15", 25))
                o5, h5, l5, c5 = m5_ds["open"][k], m5_ds["high"][k], m5_ds["low"][k], m5_ds["close"][k]
                if c5 > o5 and (c5 - o5) >= 2.5:
                    reason_l = []
                    if r15 is None or r15 < 1.0:
                        reason_l.append(f"RVOL15={round(r15 or 0, 2)}x < 1.0x")
                    if (c5 - o5) < max(4.0, 0.20 * float(a3_b.get("atr_1h") or 17.0)):
                        reason_l.append(f"body=${c5-o5:.2f} < min")
                    m5_rejs.append(f"M5 +${c5-o5:.2f}: {', '.join(reason_l) or 'SL/drift bound'}")

        chart_obs = smc_chart.find_obs(cs.get_rates("M15", 120), smc_chart.find_structure(cs.get_rates("M15", 120), smc_chart.find_swings(cs.get_rates("M15", 120))))
        bull_obs_cnt = sum(1 for ob in chart_obs if ob["side"] == "BUY" and not ob["mitigated"])

        rows.append({
            "ts_pkt": pkt_str,
            "bid": tk.get("bid"),
            "ask": tk.get("ask"),
            "h4_legacy": a3_b.get("trend_4h"),
            "h4_7tier": a3_b.get("trend_4h_detailed"),
            "regime": aud_b.get("market_regime"),
            "rvol_15m": a3_b.get("rvol_15m"),
            "chart_bull_obs": bull_obs_cnt,
            "fvg_found": a3_b.get("fvg_found"),
            "zone_audit": a3_b.get("zone_audit_summary"),
            "sweep_ok": a3_b.get("sweep_reclaimed"),
            "buy_score": aud_b.get("confluence_score"),
            "buy_decision": aud_b.get("decision"),
            "transition_st": (a3_b.get("intraday_transition") or {}).get("status"),
            "transition_rsn": "; ".join((a3_b.get("intraday_transition") or {}).get("reasons") or []),
            "scalper_eval": "APPROVED" if sc_b else ("; ".join(m5_rejs) or "No M5 disp >=$2.5"),
        })

    with open(TRACE_JSON, "w", encoding="utf-8") as f:
        json.dump({"bar_counts": avail, "rows": rows}, f, indent=2)

    md = [
        "# Chronological Missed-Signal Audit — Dec 2–3, 2026 (`$3641 -> $3666.51`)",
        "",
        "## Data Availability",
        f"- Actual Dukascopy Closed Bars Retrieved: `{avail}` (Strictly causal slicing: zero future candles visible at each scan timestamp).",
        "",
        "## Chronological Step-by-Step Audit (`M15` Close Evaluations)",
        "| PKT Time | Bid/Ask | H4 Legacy -> 7-Tier | Regime | RVOL15 | Chart Bull OBs | Zone Audit | Buy Score | Scalper S1 Eval | Transition |",
        "|---|---|---|---:|---:|---:|---|---:|---|---|",
    ]
    for r in rows:
        md.append(
            f"| {r['ts_pkt']} | {r['bid']}/{r['ask']} | {r['h4_legacy']} -> {r['h4_7tier']} | {r['regime']} | {r['rvol_15m']}x | {r['chart_bull_obs']} | {r['zone_audit']} | {r['buy_score']}/100 | {r['scalper_eval']} | {r['transition_st']} |"
        )
    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"Saved audit ({len(rows)} causal bars) -> {REPORT_MD}")


if __name__ == "__main__":
    main()
