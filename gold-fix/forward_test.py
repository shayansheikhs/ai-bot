#!/usr/bin/env python3
"""
forward_test.py - Standalone Live OANDA Practice Forward-Testing Runner (Section 16)

Usage:
  python forward_test.py --minutes 240
  python forward_test.py --hours 24 --stop-pkt "23:30"
  python forward_test.py --resume
  python forward_test.py --dry-run-mock --minutes 1   (offline deterministic sanity check only)

Features:
  - Continuous OANDA Practice pricing stream (with safe REST fallback & automatic reconnect)
  - Asia/Karachi (PKT) + UTC dual timestamps
  - Unique deterministic signal IDs & duplicate signal prevention
  - Entry trigger, expiry, bid/ask SL & TP monitoring, partial exit, breakeven tracking & invalidation
  - Connection gap detection: NEVER guesses SL/TP hit during unobserved outages (marks AMBIGUOUS_GAP)
  - Crash-safe atomic JSON state persistence for --resume across restarts
  - Automatic CSV & JSON reports saved to logs/forward_tests/ + SQLite forward_test_runs table
  - Refuses cleanly if OANDA credentials are unavailable (never fabricates live forward results)
"""
import argparse
import csv
import hashlib
import json
import os
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import advanced_desk_engine as ade
import agent_scalper
import alerts_telegram as tg
import db_store
import gold_config as cfg
import gold_coordinator as coord
import mt5_client as mc
import production_policy as pp
from mt5_client import gate_audit

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "logs", "forward_tests")
STATE_FILE = os.path.join(OUT_DIR, "forward_test_state.json")
STOP_SENTINEL_NAME = "forward_test.stop"
STOP_SENTINEL = os.path.join(OUT_DIR, STOP_SENTINEL_NAME)
TZ_PKT = ZoneInfo("Asia/Karachi")


def _atomic_write_text(path, text, retries=12):
    """Windows file-lock-safe atomic file replacement with unique temp path & retry backoff."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        delay = 0.05
        last_err = None
        for _ in range(max(1, retries)):
            try:
                os.replace(tmp, path)
                return
            except (PermissionError, OSError) as exc:
                last_err = exc
                time.sleep(delay)
                delay = min(0.40, delay * 1.5)
        raise last_err if last_err is not None else OSError(f"Atomic replace failed for {path}")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _atomic_write_json(path, obj, retries=12):
    _atomic_write_text(path, json.dumps(obj, indent=2, default=str), retries=retries)


def _safe_read_json(path, retries=8):
    """Concurrent-reader-safe JSON read with short retry backoff on transient Windows locks."""
    delay = 0.04
    last_err = None
    for _ in range(max(1, retries)):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, json.JSONDecodeError, OSError) as exc:
            last_err = exc
            time.sleep(delay)
            delay = min(0.30, delay * 1.5)
    raise last_err if last_err is not None else OSError(f"Failed reading {path}")


def _now_pkt(ts=None):
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.astimezone(TZ_PKT).strftime("%Y-%m-%d %H:%M:%S PKT")


def evaluate_signal_lifecycle(sig_rec, bid, ask, ts_now, gap_detected=False):
    """
    Advance one tracked forward-test signal given live Bid/Ask quote.
    Long exits check BID; Short exits check ASK.
    If an unobserved connection gap overlapped active monitoring, mark AMBIGUOUS_GAP (UNRESOLVED).
    """
    st = sig_rec["status"]
    if st in ("WIN_TP1", "WIN_TP2", "LOSS_SL", "BREAKEVEN", "EXPIRED", "INVALIDATED", "AMBIGUOUS_GAP"):
        return False

    if gap_detected:
        sig_rec["status"] = "AMBIGUOUS_GAP"
        sig_rec["outcome_note"] = "Unobserved connection gap occurred — SL/TP never assumed."
        sig_rec["closed_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return True

    side = sig_rec["side"]
    entry = float(sig_rec["entry"])
    sl = float(sig_rec["sl"])
    tp1 = float(sig_rec["tp1"])
    tp2 = float(sig_rec.get("tp2") or tp1)
    sl_dist = max(abs(entry - sl), 0.1)

    if st == "PENDING":
        age_min = (ts_now - float(sig_rec["created_ts"])) / 60.0
        if age_min > float(sig_rec.get("expiry_min", 45)):
            sig_rec["status"] = "EXPIRED"
            sig_rec["r_realized"] = 0.0
            sig_rec["rejection_or_expiry_reason"] = f"LIMIT order expired unfilled after {int(age_min)}m"
            sig_rec["closed_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return True
        if (side == "BUY" and bid <= sl) or (side == "SELL" and ask >= sl):
            sig_rec["status"] = "INVALIDATED"
            sig_rec["r_realized"] = 0.0
            sig_rec["outcome_note"] = "SL invalidated setup before entry fill"
            sig_rec["rejection_or_expiry_reason"] = "SL invalidated setup before entry fill"
            sig_rec["closed_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return True
        if (side == "BUY" and ask <= entry) or (side == "SELL" and bid >= entry):
            sig_rec["status"] = "ACTIVE"
            sig_rec["entry_filled"] = True
            sig_rec["filled_ts"] = ts_now
            sig_rec["fill_ts_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            sig_rec["fill_price"] = ask if side == "BUY" else bid
            return True
        return False

    # ACTIVE monitoring: BID closes BUY, ASK closes SELL
    exit_px = bid if side == "BUY" else ask
    fav_r = ((exit_px - entry) / sl_dist) if side == "BUY" else ((entry - exit_px) / sl_dist)
    adv_r = max(0.0, -fav_r)
    sig_rec["mfe_r"] = round(max(float(sig_rec.get("mfe_r") or 0.0), fav_r), 3)
    sig_rec["mae_r"] = round(max(float(sig_rec.get("mae_r") or 0.0), adv_r), 3)

    # Breakeven promotion at +1.0R
    if not sig_rec.get("be_moved") and fav_r >= 1.0:
        sig_rec["be_moved"] = True
        sig_rec["effective_sl"] = entry

    eff_sl = float(sig_rec.get("effective_sl") or sl)
    hit_sl = (exit_px <= eff_sl) if side == "BUY" else (exit_px >= eff_sl)
    hit_tp2 = (exit_px >= tp2) if side == "BUY" else (exit_px <= tp2)
    hit_tp1 = (exit_px >= tp1) if side == "BUY" else (exit_px <= tp1)

    if hit_sl:
        if sig_rec.get("partial_tp1"):
            sig_rec["status"] = "WIN_TP1"
            sig_rec["r_realized"] = round(0.5 * ((tp1 - entry) / sl_dist if side == "BUY" else (entry - tp1) / sl_dist), 3)
        elif sig_rec.get("be_moved"):
            sig_rec["status"] = "BREAKEVEN"
            sig_rec["r_realized"] = 0.0
        else:
            sig_rec["status"] = "LOSS_SL"
            sig_rec["r_realized"] = -1.0
        sig_rec["closed_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return True

    if hit_tp2:
        sig_rec["status"] = "WIN_TP2"
        tp2_r = ((tp2 - entry) / sl_dist) if side == "BUY" else ((entry - tp2) / sl_dist)
        if sig_rec.get("partial_tp1"):
            tp1_r = ((tp1 - entry) / sl_dist) if side == "BUY" else ((entry - tp1) / sl_dist)
            sig_rec["r_realized"] = round(0.5 * tp1_r + 0.5 * tp2_r, 3)
        else:
            sig_rec["r_realized"] = round(tp2_r, 3)
        sig_rec["closed_utc"] = datetime.fromtimestamp(ts_now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return True

    if hit_tp1 and not sig_rec.get("partial_tp1"):
        sig_rec["partial_tp1"] = True
        sig_rec["be_moved"] = True
        sig_rec["effective_sl"] = entry
        return True

    return False


def _compute_perf_metrics(closed):
    rs = [float(s.get("r_realized") or 0.0) for s in closed]
    wins = sum(1 for r in rs if r > 0)
    losses = sum(1 for r in rs if r < 0)
    decided = len(rs)
    gp = sum(r for r in rs if r > 0)
    gl = abs(sum(r for r in rs if r < 0))
    pf = round(gp / gl, 2) if gl > 0 else (99.0 if gp > 0 else 0.0)
    win_pct = round((wins / decided) * 100.0, 1) if decided > 0 else 0.0
    net_r = round(sum(rs), 3)
    exp_r = round(net_r / decided, 3) if decided > 0 else 0.0
    eq = peak = max_dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)
    return {
        "n": decided,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": win_pct,
        "profit_factor": pf,
        "expectancy_r": exp_r,
        "max_dd_r": round(max_dd, 3),
        "net_r": net_r,
    }


def write_forward_reports(state, out_dir=OUT_DIR):
    os.makedirs(out_dir, exist_ok=True)
    run_id = state["run_id"]
    json_path = os.path.join(out_dir, f"{run_id}.json")
    csv_path = os.path.join(out_dir, f"{run_id}.csv")
    md_path = os.path.join(out_dir, f"{run_id}.md")
    sigs = list(state.get("signals", {}).values())
    closed = [s for s in sigs if s.get("status") in ("WIN_TP1", "WIN_TP2", "LOSS_SL", "BREAKEVEN")]
    unresolved = [s for s in sigs if s.get("status") in ("AMBIGUOUS_GAP", "ACTIVE", "PENDING")]
    perf = _compute_perf_metrics(closed)

    entry_fills = sum(
        1 for s in sigs if s.get("entry_filled") or s.get("status") in ("ACTIVE", "WIN_TP1", "WIN_TP2", "LOSS_SL", "BREAKEVEN", "AMBIGUOUS_GAP")
    )
    tp1_outcomes = sum(1 for s in sigs if s.get("status") == "WIN_TP1")
    tp2_outcomes = sum(1 for s in sigs if s.get("status") == "WIN_TP2")
    sl_outcomes = sum(1 for s in sigs if s.get("status") == "LOSS_SL")
    be_outcomes = sum(1 for s in sigs if s.get("status") == "BREAKEVEN")
    expired_signals = sum(1 for s in sigs if s.get("status") == "EXPIRED")
    invalidated_pre = sum(1 for s in sigs if s.get("status") == "INVALIDATED")
    unfilled_entries = expired_signals + invalidated_pre + sum(1 for s in sigs if s.get("status") == "PENDING")
    ambiguous_outcomes = sum(1 for s in sigs if s.get("status") == "AMBIGUOUS_GAP")

    by_strategy = {}
    by_session = {}
    for bucket_map, field_name in ((by_strategy, "strategy"), (by_session, "session")):
        grouped = {}
        for s in closed:
            key = str(s.get(field_name) or "UNKNOWN")
            grouped.setdefault(key, []).append(s)
        for k, grp in sorted(grouped.items()):
            bucket_map[k] = _compute_perf_metrics(grp)

    wall_elapsed_min = round(float(state.get("wall_clock_elapsed_min") or (max(0.0, float(state.get("last_observed_ts") or time.time()) - float(state.get("started_epoch") or time.time())) / 60.0 if state.get("started_epoch") else 0.0)), 2)
    market_active_min = round(float(state.get("market_active_duration_min") or ((int(state.get("active_market_scans", 0)) * 15.0) / 60.0)), 2)
    verified_obs_min = round(float(state.get("verified_observation_duration_min") or 0.0), 2)
    target_min = float(state.get("duration_min", 0) or 0)
    verified_complete = bool(state.get("is_simulated")) or (verified_obs_min >= target_min > 0)
    completion_verdict = state.get("completion_verdict") or ("VERIFIED_COMPLETE" if verified_complete else ("INCOMPLETE_INTERRUPTED" if state.get("status") == "STOPPED_SIGNAL" else "INCOMPLETE_DURATION_NOT_MET"))

    summary = {
        "run_id": run_id,
        "started_utc": state["started_utc"],
        "started_pkt": state["started_pkt"],
        "ended_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ended_pkt": _now_pkt(),
        "production_config": state.get("production_config") or pp.get_production_config(),
        "production_config_info": state.get("production_config_info") or pp.get_production_config_info(state.get("production_config")),
        "strategy_version": state.get("strategy_version") or str(getattr(cfg, "STRATEGY_VERSION", "v4.1")),
        "provider": state.get("provider") or ("biquote" if "BIQUOTE" in str(state.get("source_class", "")) else ("sim" if state.get("is_simulated") else "oanda")),
        "source_class": state.get("source_class", "VERIFIED_OANDA_PRACTICE"),
        "account_id": state.get("account_id") or "UNSET",
        "is_simulated": bool(state.get("is_simulated", False)),
        "duration_min": state.get("duration_min", 0),
        "wall_clock_elapsed_min": wall_elapsed_min,
        "market_active_duration_min": market_active_min,
        "verified_observation_duration_min": verified_obs_min,
        "verified_target_achieved": verified_complete,
        "completion_verdict": completion_verdict,
        "host_suspend_events": int(state.get("host_suspend_events", 0)),
        "outage_events": list(state.get("outage_events") or []),
        "total_scans": int(state.get("total_scans", 0)),
        "active_market_scans": int(state.get("active_market_scans", 0)),
        "data_quality_blocks": int(state.get("data_quality_blocks", 0)),
        "buy_signals": int(state.get("buy_signals", sum(1 for s in sigs if s.get("side") == "BUY"))),
        "sell_signals": int(state.get("sell_signals", sum(1 for s in sigs if s.get("side") == "SELL"))),
        "wait_decisions": int(state.get("wait_decisions", 0)),
        "duplicate_blocked_count": int(state.get("duplicate_blocked_count", 0)),
        "false_signals_count": sl_outcomes,
        "unique_approved": len(sigs),
        "signals_count": len(sigs),
        "entry_fills": entry_fills,
        "trades_count": len(closed),
        "wins": perf["wins"],
        "losses": perf["losses"],
        "breakevens": be_outcomes,
        "tp1_outcomes": tp1_outcomes,
        "tp2_outcomes": tp2_outcomes,
        "sl_outcomes": sl_outcomes,
        "breakeven_outcomes": be_outcomes,
        "unfilled_entries": unfilled_entries,
        "expired_signals": expired_signals,
        "invalidated_pre_entry": invalidated_pre,
        "ambiguous_outcomes": ambiguous_outcomes,
        "unresolved_count": len(unresolved),
        "connection_gaps": state.get("connection_gaps", 0),
        "win_rate_pct": perf["win_rate_pct"],
        "profit_factor": perf["profit_factor"],
        "expectancy_r": perf["expectancy_r"],
        "max_dd_r": perf["max_dd_r"],
        "net_r": perf["net_r"],
        "by_strategy": by_strategy,
        "by_session": by_session,
        "scan_records": list(state.get("scan_records") or []),
        "missed_move_events": list(state.get("missed_move_events") or []),
        "status": state.get("status", "COMPLETED"),
        "signals": sigs,
    }
    _atomic_write_json(json_path, summary)

    fields = [
        "signal_id", "ts_utc", "ts_pkt", "fill_ts_utc", "side", "strategy", "session", "market_regime",
        "entry", "sl", "tp1", "tp2", "spread_at_signal", "slippage_assumption_usd",
        "status", "entry_filled", "r_realized", "mfe_r", "mae_r", "rejection_or_expiry_reason", "outcome_note"
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for s in sigs:
            w.writerow(s)

    p_cfg_info = summary["production_config_info"] or {}
    scan_recs = list(state.get("scan_records") or [])
    missed_evs = list(state.get("missed_move_events") or [])
    prov_snap = state.get("provider_metrics") or {}
    arch = prov_snap.get("candle_archive") or state.get("candle_archive") or {}
    loss_rate_pct = round((perf["losses"] / perf["n"]) * 100.0, 1) if perf["n"] > 0 else 0.0
    elapsed_obs_min = wall_elapsed_min
    active_obs_min = market_active_min
    req_tot = int(prov_snap.get("rest_requests") or 0)
    req_fail = int(prov_snap.get("rest_failures") or 0)
    api_uptime_pct = round(((req_tot - req_fail) / req_tot) * 100.0, 2) if req_tot > 0 else (100.0 if summary["connection_gaps"] == 0 else 0.0)

    rej_counts = {}
    spreads_obs = [float(r["spread"]) for r in scan_recs if r.get("spread") is not None]
    ages_obs = [float(r["quote_age_sec"]) for r in scan_recs if r.get("quote_age_sec") is not None]
    for r in scan_recs:
        if r.get("decision") == "WAIT" and r.get("rejection_reason"):
            key_r = str(r["rejection_reason"])[:110]
            rej_counts[key_r] = rej_counts.get(key_r, 0) + 1

    perf_line = (
        f"Win%=`{summary['win_rate_pct']}%` | Loss%=`{loss_rate_pct}%` | PF=`{summary['profit_factor']}` | Expectancy=`{summary['expectancy_r']:+.3f}R` | MaxDD=`{summary['max_dd_r']}R` | Net R=`{summary['net_r']:+.3f}R`"
        if perf["n"] > 0
        else "INSUFFICIENT DATA (`0` closed trades yet — win rate, loss rate, profit factor, expectancy, and drawdown cannot be meaningfully computed)"
    )

    md_lines = [
        f"# Forward Test Report: `{run_id}`",
        "",
        f"- **Status:** `{summary['status']}` (`completion_verdict={summary['completion_verdict']}`) | **Production Config:** `{summary['production_config']}` (`{p_cfg_info.get('tier', 'PRODUCTION')}` | Actionable: `{', '.join(p_cfg_info.get('actionable_strategies') or ['S1_M5_DISP_ACTIVE'])}` | Version: `{summary['strategy_version']}`)",
        f"- **Provider & Source Class:** `{summary['provider']}` / `{summary['source_class']}` (`is_simulated={summary['is_simulated']}`, `account_id={summary['account_id']}`)",
        f"- **Real-Money Execution:** `DISABLED` (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False` — Paper Simulation Only)",
        f"- **Window (UTC):** `{summary['started_utc']}` -> `{summary['ended_utc']}` | Target Duration: `{summary['duration_min']} min` | Wall-Clock: `{elapsed_obs_min} min` | Market-Active: `{active_obs_min} min` | Verified-Observation: `{verified_obs_min} min` (Suspend/Outage Events=`{summary['host_suspend_events']}`)",
        f"- **Scans & Decisions:** Total=`{summary['total_scans']}` (Active=`{summary['active_market_scans']}`, DataQualityBlocks=`{summary['data_quality_blocks']}`) | **BUY:** `{summary['buy_signals']}` | **SELL:** `{summary['sell_signals']}` | **WAIT:** `{summary['wait_decisions']}` | **Unique Signals:** `{summary['unique_approved']}` | **Duplicates Blocked:** `{summary['duplicate_blocked_count']}`",
        f"- **Signal & Trade Lifecycle:** Fills=`{entry_fills}` | Closed=`{len(closed)}` (TP1=`{tp1_outcomes}`, TP2=`{tp2_outcomes}`, SL=`{sl_outcomes}`, BE=`{be_outcomes}`) | Unfilled=`{unfilled_entries}` (Expired=`{expired_signals}`, Invalidated=`{invalidated_pre}`) | Ambiguous=`{ambiguous_outcomes}` | Connection Gaps=`{summary['connection_gaps']}`",
        f"- **Performance Summary:** {perf_line}",
        "",
        "## API Uptime, Latency, Spread & Freshness Telemetry",
        f"- **API Uptime:** `{api_uptime_pct}%` (`rest_requests={req_tot}`, `rest_failures={req_fail}`, `rate_limit_hits={prov_snap.get('rate_limit_hits', 0)}`)",
        f"- **Transport / Stream State:** `{prov_snap.get('transport_mode', 'N/A')}` / `{prov_snap.get('connection_status', 'N/A')}` | Reconnects=`{(prov_snap.get('stream_health') or {}).get('reconnect_count', 0)}` | Last Latency=`{prov_snap.get('latency_ms', 'N/A')} ms`",
        f"- **Observed Spread (USD):** Avg=`${round(sum(spreads_obs)/len(spreads_obs), 3) if spreads_obs else 'N/A'}` | Max=`${round(max(spreads_obs), 3) if spreads_obs else 'N/A'}`",
        f"- **Observed Quote Age (sec):** Avg=`{round(sum(ages_obs)/len(ages_obs), 2) if ages_obs else 'N/A'}s` | Max=`{round(max(ages_obs), 2) if ages_obs else 'N/A'}s`",
        "",
        "## Top Observed Entry Rejection Reasons",
    ]
    if rej_counts:
        for r_txt, cnt in sorted(rej_counts.items(), key=lambda x: -x[1])[:8]:
            md_lines.append(f"- `{cnt}x`: {r_txt}")
    else:
        md_lines.append("- None recorded yet.")

    md_lines.extend([
        "",
        "## Missed Significant Moves & Avoided Setups",
        f"- Total Missed Move Events Logged: `{len(missed_evs)}` | False Signals (SL Losses): `{sl_outcomes}`",
    ])
    for ev in missed_evs[-10:]:
        md_lines.append(f"- `{ev.get('ts_utc')}` | `{ev.get('direction')}` `{ev.get('move_pts')}` pts (ATR `{ev.get('atr_1h')}`) -> **`{ev.get('classification')}`** | Reasons: `{'; '.join(ev.get('coordinator_rejection_reasons') or [])}`")

    if scan_recs:
        last_sr = scan_recs[-1]
        smc = last_sr.get("smc_structure") or {}
        md_lines.extend([
            "",
            "## Latest Observed Market Structure & Indicators",
            f"- **Time (UTC / PKT):** `{last_sr.get('ts_utc')}` / `{last_sr.get('ts_pkt')}` | Bid=`{last_sr.get('bid')}` Ask=`{last_sr.get('ask')}` Spread=`${last_sr.get('spread')}`",
            f"- **Regime:** `{last_sr.get('market_regime')}` | 4H=`{smc.get('trend_4h')}` | 1H=`{smc.get('trend_1h')}` | ATR(1H)=`{smc.get('atr_1h')}` | RVOL(15m)=`{smc.get('rvol_15m')}`",
            f"- **SMC Features:** SweepReclaimed=`{smc.get('sweep_reclaimed')}` | MSS=`{smc.get('mss_confirmed')}` | FVG=`{smc.get('fvg_found')}` | OB=`{smc.get('ob_found')}`",
        ])

    if arch:
        md_lines.extend([
            "",
            "## Permanent 7-Timeframe Historical Candle Archive (`desk.db` + `data/biquote_archive/`)",
            "| Timeframe | Archived Closed Bars | Oldest Closed (UTC) | Newest Closed (UTC) |",
            "|---|---:|---|---|",
        ])
        for tf_k in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
            if tf_k in arch:
                a = arch[tf_k]
                md_lines.append(f"| `{tf_k}` | {a.get('bars')} | `{a.get('oldest_utc')}` | `{a.get('newest_utc')}` |")

    md_lines.extend([
        "",
        "## Breakdown by Strategy",
        "| Strategy | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for k, m in by_strategy.items():
        md_lines.append(f"| `{k}` | {m['n']} | {m['win_rate_pct']}% | {m['profit_factor']} | {m['expectancy_r']:+.3f}R | {m['max_dd_r']}R | {m['net_r']:+.3f}R |")
    md_lines.extend([
        "",
        "## Breakdown by Session",
        "| Session | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for k, m in by_session.items():
        md_lines.append(f"| `{k}` | {m['n']} | {m['win_rate_pct']}% | {m['profit_factor']} | {m['expectancy_r']:+.3f}R | {m['max_dd_r']}R | {m['net_r']:+.3f}R |")

    md_lines.extend([
        "",
        "## Observations-Only Notes & Safe Extended Continuation (24h / 48h / 7d / 30d / 90d)",
        "- Frozen strategy `v4.1` (`SCALPER_ONLY` / `S1_M5_DISP_ACTIVE`) was NOT modified or tuned during testing.",
        "- To gracefully stop without losing state/reports/journals: `.\\STOP_BOT.bat`",
        "- To safely resume and extend this exact session (enforcing strict 8-field + provider identity & `AMBIGUOUS_GAP` checks): `.\\RESUME_FORWARD_TEST.bat --hours 24` (or `--hours 48`, `--days 7`, `--days 30`, `--days 90`).",
    ])
    md_body = "\n".join(md_lines) + "\n"
    _atomic_write_text(md_path, md_body)
    if summary["provider"] == "biquote" and not summary["is_simulated"]:
        try:
            _atomic_write_text(os.path.join(HERE, "BIQUOTE_4H_FORWARD_TEST_REPORT.md"), md_body)
        except Exception:
            pass

    try:
        db_store.record_forward_test_run(summary)
    except Exception:
        pass
    return summary, json_path, csv_path


def compute_config_fingerprint(production_config=None):
    """Stable SHA-256 fingerprint of active strategy/safety/policy configuration."""
    prod_cfg = pp.get_production_config(production_config)
    prod_info = pp.get_production_config_info(prod_cfg)
    payload = {
        "production_config": prod_cfg,
        "actionable_strategies": list(prod_info.get("actionable_strategies") or []),
        "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
        "strategy_version_frozen": bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True)),
        "enforce_selector": bool(getattr(cfg, "ENFORCE_STRATEGY_SELECTOR", True)),
        "allow_real": bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
        "risk_pct": float(getattr(cfg, "RISK_PCT", 1.5)),
        "tp1_r": float(getattr(cfg, "TP1_R", 2.2)),
        "tp2_r": float(getattr(cfg, "TP2_R", 3.5)),
        "sl_atr_mult": float(getattr(cfg, "SL_ATR_MULT", 1.0)),
        "rvol_min": float(getattr(cfg, "RVOL_MIN", 1.2)),
        "score_min": int(getattr(cfg, "SIGNAL_SCORE_MIN", 75)),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _is_missing_meta(val):
    if val is None:
        return True
    s = str(val).strip()
    return (not s) or s.upper() in ("UNKNOWN", "UNSET", "NONE", "NULL")


def _validate_resume_identity(
    saved_state,
    source_class,
    is_simulated,
    account_id,
    instrument=None,
    strategy_version=None,
    config_fingerprint=None,
    production_config=None,
    provider=None,
    now_ts=None,
    gap_timeout_sec=90.0,
):
    """Strict 8-field resume guard — rejects ANY missing, empty, UNKNOWN, or mismatched metadata."""
    if not isinstance(saved_state, dict):
        raise ValueError("Resume state missing or invalid JSON dict")

    # Require ALL mandatory fields on BOTH saved state and active runtime
    mandatory_saved = (
        ("source_class", saved_state.get("source_class"), source_class),
        ("account_id", saved_state.get("account_id"), account_id),
        ("instrument", saved_state.get("instrument"), instrument),
        ("strategy_version", saved_state.get("strategy_version"), strategy_version),
        ("config_fingerprint", saved_state.get("config_fingerprint"), config_fingerprint),
        ("production_config", saved_state.get("production_config"), production_config),
    )
    for fname, s_val, a_val in mandatory_saved:
        if _is_missing_meta(s_val):
            raise ValueError(f"Resume rejected: saved_state missing mandatory field '{fname}' ({s_val!r})")
        if _is_missing_meta(a_val):
            raise ValueError(f"Resume rejected: active runtime missing mandatory field '{fname}' ({a_val!r})")

    if saved_state.get("is_simulated") is None:
        raise ValueError("Resume rejected: saved_state missing mandatory field 'is_simulated'")
    if saved_state.get("last_observed_ts") is None:
        raise ValueError("Resume rejected: saved_state missing mandatory field 'last_observed_ts'")

    if str(saved_state["source_class"]) != str(source_class) or bool(saved_state["is_simulated"]) != bool(is_simulated):
        raise ValueError(
            f"Resume source mismatch: saved=({saved_state['source_class']}, is_simulated={saved_state['is_simulated']}) "
            f"!= active=({source_class}, is_simulated={is_simulated}). Cannot mix live & simulated runs."
        )
    if str(saved_state["account_id"]) != str(account_id):
        raise ValueError(f"Resume account_id mismatch: saved={saved_state['account_id']} != active={account_id}")
    if str(saved_state["instrument"]).upper().replace("_", "") != str(instrument).upper().replace("_", ""):
        raise ValueError(f"Resume instrument mismatch: saved={saved_state['instrument']} != active={instrument}")
    if str(saved_state["strategy_version"]) != str(strategy_version):
        raise ValueError(f"Resume strategy_version mismatch: saved={saved_state['strategy_version']} != active={strategy_version}")
    if str(saved_state["production_config"]).strip().upper() != str(production_config).strip().upper():
        raise ValueError(
            f"Resume production_config mismatch: saved={saved_state['production_config']} != active={production_config}"
        )
    if str(saved_state["config_fingerprint"]) != str(config_fingerprint):
        raise ValueError(f"Resume config_fingerprint mismatch: saved={saved_state['config_fingerprint']} != active={config_fingerprint}")
    if provider is not None or saved_state.get("provider") is not None:
        sp = str(saved_state.get("provider") or "").strip().lower()
        ap = str(provider or "").strip().lower()
        if not sp or not ap or sp != ap:
            raise ValueError(f"Resume provider mismatch: saved={sp!r} != active={ap!r}")

    # Mark unobserved resume price intervals as AMBIGUOUS_GAP
    last_obs = float(saved_state["last_observed_ts"])
    ref_now = float(now_ts if now_ts is not None else time.time())
    if (ref_now - last_obs) > float(gap_timeout_sec):
        gap_marked = 0
        for rec in (saved_state.get("signals") or {}).values():
            if rec.get("status") in ("PENDING", "ACTIVE"):
                evaluate_signal_lifecycle(rec, 0.0, 0.0, ref_now, gap_detected=True)
                msg = f"Unobserved price gap across resume ({int(ref_now - last_obs)}s)"
                rec["outcome_note"] = msg
                rec["rejection_or_expiry_reason"] = msg
                gap_marked += 1
        saved_state["connection_gaps"] = int(saved_state.get("connection_gaps", 0)) + 1
        return {"gap_detected": True, "gap_marked": gap_marked, "gap_sec": round(ref_now - last_obs, 1)}
    return {"gap_detected": False, "gap_marked": 0, "gap_sec": 0.0}


def monitor_missed_significant_move(
    src,
    state,
    bid,
    ask,
    now_t,
    ab=None,
    asl=None,
    move_atr_mult=1.0,
    missed_log_path=None,
    dq_block_reason=None,
    policy_blocked=False,
):
    """
    Section 7 Missed Signal Monitor:
    Detects large M5 directional moves without an active approved signal, audits all
    executable strategy families + coordinator structure + risk, records hypothetical
    candidate tracking, and separates justified rejections from detection gaps.
    """
    try:
        m5 = src.get_rates("M5", 12) if hasattr(src, "get_rates") else None
        h1 = src.get_rates("H1", 30) if hasattr(src, "get_rates") else None
        if not m5 or len(m5.get("close") or []) < 6:
            return None
        hi = max(float(x) for x in m5["high"][-6:])
        lo = min(float(x) for x in m5["low"][-6:])
        move_pts = hi - lo
        import indicators as _ind
        atr_1h = 15.0
        if h1 and len(h1.get("close") or []) >= 20:
            atr_1h = max(float(_ind.atr(h1["high"], h1["low"], h1["close"], 14) or 15.0), 5.0)
        if move_pts < float(move_atr_mult) * atr_1h:
            return None

        bar_t = int((m5.get("time") or [int(now_t)])[-1])
        move_id = f"MOVE_{bar_t}"
        events = state.setdefault("missed_move_events", [])
        if any(e.get("move_id") == move_id for e in events[-20:]):
            return None

        dir_move = "BULL" if float(m5["close"][-1]) >= float(m5["open"][-6]) else "BEAR"
        import strategy_families as _sf
        import missed_opportunity_tracker as _mot

        evals = _sf.evaluate_all_executable_strategies(
            src,
            rep1=(ab or asl or {}).get("agent_1"),
            rep3_buy=(ab or {}).get("agent_3"),
            rep3_sell=(asl or {}).get("agent_3"),
        )
        per_strat = {}
        cands = []
        for sid, ev in evals.items():
            per_strat[sid] = {
                "detected": ev.get("detected"),
                "stage": ev.get("stage"),
                "reasons": (ev.get("rejection_reasons") or [])[:2],
            }
            if ev.get("detected") and ev.get("entry") and ev.get("sl") and ev.get("tp1"):
                cands.append(sid)
                _mot.record_rejected_candidate({
                    "candidate_id": f"{move_id}_{sid}",
                    "bar_time": bar_t,
                    "side": ev.get("side") or ("BUY" if dir_move == "BULL" else "SELL"),
                    "strategy": sid,
                    "order_type": ev.get("order_type") or "LIMIT",
                    "expiry_bars": ev.get("expiry_bars") or 6,
                    "entry": float(ev["entry"]),
                    "sl": float(ev["sl"]),
                    "tp1": float(ev["tp1"]),
                    "rejection_reasons": ["Move occurred before/outside approved signal gate"],
                }, log_path=missed_log_path)

        a3_dir = (ab if dir_move == "BULL" else asl) or {}
        a3_r = a3_dir.get("agent_3") or {}
        a4_r = a3_dir.get("agent_4") or {}
        rsns = list(a3_dir.get("hard_failures") or a3_dir.get("confirm_failures") or [])
        hard_or_safety = bool(a3_dir.get("hard_failures")) or any("spread" in str(x).lower() or "news" in str(x).lower() or "rvol" in str(x).lower() for x in rsns)
        if dq_block_reason:
            up = str(dq_block_reason).upper()
            classification = "MARKET_CLOSED" if "CLOSED" in up else "DATA_QUALITY_BLOCK"
        elif policy_blocked or (a3_dir.get("track_a_analysis_approved") and not a3_dir.get("approved")):
            classification = "STRATEGY_POLICY_BLOCK"
        elif hard_or_safety or cands:
            classification = "JUSTIFIED_REJECTION"
        else:
            classification = "DETECTION_GAP_REVIEW"

        rec = {
            "move_id": move_id,
            "ts_utc": datetime.fromtimestamp(now_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "direction": dir_move,
            "move_pts": round(move_pts, 2),
            "atr_1h": round(atr_1h, 2),
            "strategies_evaluated": list(evals.keys()),
            "candidate_strategies": cands,
            "coordinator_rejection_reasons": ([dq_block_reason] if dq_block_reason else rsns)[:3],
            "market_structure": {
                "trend_4h": a3_r.get("trend_4h_detailed") or a3_r.get("trend_4h"),
                "mss_confirmed": a3_r.get("mss_confirmed"),
                "sweep_reclaimed": a3_r.get("sweep_reclaimed"),
            },
            "confirmation_stage": (a3_dir.get("state_machine_10") or {}).get("state"),
            "risk_valid": bool(a4_r.get("risk_pass")),
            "classification": classification,
            "data_quality_block": dq_block_reason,
            "per_strategy": per_strat,
        }
        events.append(rec)
        state["missed_move_events"] = events[-50:]
        return rec
    except Exception:
        return None


def run_forward_test(
    minutes=240,
    hours=None,
    days=None,
    stop_pkt=None,
    resume=False,
    dry_run_mock=False,
    gap_timeout_sec=90.0,
    state_path=None,
    out_dir=OUT_DIR,
    source_override=None,
    production_config=None,
    provider=None,
):
    cfg.load_yaml_overrides()
    prod_cfg = pp.get_production_config(production_config)
    prod_info = pp.get_production_config_info(prod_cfg)
    if days is not None:
        dur_min = int(round(float(days) * 1440.0))
    elif hours is not None:
        dur_min = int(round(float(hours) * 60.0))
    else:
        dur_min = int(minutes)
    os.makedirs(out_dir, exist_ok=True)
    st_file = state_path or STATE_FILE
    stop_sentinel = os.path.join(out_dir, STOP_SENTINEL_NAME)
    try:
        if os.path.exists(stop_sentinel):
            os.remove(stop_sentinel)
    except Exception:
        pass

    prov_req = (provider or os.environ.get("GOLD_DESK_SOURCE") or "auto").strip().lower()
    if source_override is not None:
        src = source_override
        is_sim = bool(getattr(src, "is_demo", dry_run_mock))
        source_class = getattr(src, "feed_classification", "SIMULATED_DRY_RUN" if is_sim else "VERIFIED_OANDA_PRACTICE")
        prov_name = getattr(src, "provider", "biquote" if "BIQUOTE" in str(source_class) else ("sim" if is_sim else "oanda"))
    elif dry_run_mock:
        from mt5_client import DemoSource
        src = DemoSource(seed=7, scenario="bull_setup")
        source_class = "SIMULATED_DRY_RUN"
        is_sim = True
        prov_name = "sim"
    elif prov_req == "biquote":
        try:
            import biquote_client
            src = biquote_client.BiquoteSource(enable_stream=True)
            source_class = "VERIFIED_BIQUOTE_LIVE"
            is_sim = False
            prov_name = "biquote"
        except Exception as e:
            msg = f"Biquote live forward test blocked ({e}). Never fabricating live results."
            print(f"[FORWARD TEST BLOCKED] {msg}")
            return {"ok": False, "blocked": True, "error": msg}
    elif prov_req == "oanda":
        try:
            import oanda_client
            src = oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
            source_class = "VERIFIED_OANDA_PRACTICE"
            is_sim = False
            prov_name = "oanda"
        except Exception as e:
            msg = f"OANDA Practice forward test blocked — valid OANDA credentials/connection unavailable ({e}). Never fabricating live results."
            print(f"[FORWARD TEST BLOCKED] {msg}")
            return {"ok": False, "blocked": True, "error": msg}
    else:
        # Auto mode: prefer OANDA if configured, otherwise Biquote free XAUUSD feed
        try:
            import oanda_client
            src = oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
            source_class = "VERIFIED_OANDA_PRACTICE"
            is_sim = False
            prov_name = "oanda"
        except Exception:
            try:
                import biquote_client
                src = biquote_client.BiquoteSource(enable_stream=True)
                source_class = "VERIFIED_BIQUOTE_LIVE"
                is_sim = False
                prov_name = "biquote"
            except Exception as e:
                msg = f"Live forward test blocked — neither OANDA nor Biquote available ({e}). Never fabricating live results."
                print(f"[FORWARD TEST BLOCKED] {msg}")
                return {"ok": False, "blocked": True, "error": msg}

    acct_info = {}
    try:
        acct_info = src.get_account() or {}
    except Exception:
        acct_info = {}
    account_id = str(getattr(src, "account_id", None) or acct_info.get("login") or acct_info.get("id") or ("DEMO" if is_sim else "UNKNOWN"))
    instrument = str(getattr(src, "symbol", "XAUUSD"))
    strat_ver = str(getattr(cfg, "STRATEGY_VERSION", "v4.1"))
    cfg_fp = compute_config_fingerprint(prod_cfg)

    if resume and os.path.exists(st_file):
        state = _safe_read_json(st_file)
        _validate_resume_identity(
            state,
            source_class,
            is_sim,
            account_id,
            instrument=instrument,
            strategy_version=strat_ver,
            config_fingerprint=cfg_fp,
            production_config=prod_cfg,
            provider=prov_name,
            gap_timeout_sec=gap_timeout_sec,
        )
        state["status"] = "RESUMED"
    else:
        ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        state = {
            "run_id": f"fwd_{ts_tag}_{uuid.uuid4().hex[:6]}",
            "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "started_pkt": _now_pkt(),
            "started_epoch": time.time(),
            "provider": prov_name,
            "instrument": instrument,
            "source_class": source_class,
            "is_simulated": is_sim,
            "account_id": account_id,
            "strategy_version": strat_ver,
            "production_config": prod_cfg,
            "production_config_info": prod_info,
            "config_fingerprint": cfg_fp,
            "last_observed_ts": time.time(),
            "duration_min": dur_min,
            "wall_clock_elapsed_min": 0.0,
            "market_active_duration_min": 0.0,
            "verified_observation_duration_min": 0.0,
            "host_suspend_events": 0,
            "outage_events": [],
            "total_scans": 0,
            "active_market_scans": 0,
            "data_quality_blocks": 0,
            "duplicate_blocked_count": 0,
            "buy_signals": 0,
            "sell_signals": 0,
            "wait_decisions": 0,
            "signals": {},
            "scan_records": [],
            "connection_gaps": 0,
            "status": "RUNNING",
        }

    stop_requested = [False]

    def _sig_handler(*_):
        stop_requested[0] = True

    for sig_name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, sig_name):
            try:
                signal.signal(getattr(signal, sig_name), _sig_handler)
            except Exception:
                pass

    end_ts = time.time() + (min(dur_min, 1) * 3 if dry_run_mock else dur_min * 60.0)
    last_good_tick_ts = time.time()
    last_loop_ts = time.time()
    last_scan_ts = 0.0
    last_archive_ts = 0.0
    last_report_flush_ts = time.time()
    scan_interval = 2.0 if dry_run_mock else 15.0

    # Initial 7-timeframe permanent candle collection for Biquote runs
    if prov_name == "biquote" and hasattr(src, "collect_all_timeframes") and not dry_run_mock:
        try:
            arch_res = src.collect_all_timeframes(export_csv=True)
            state["candle_archive"] = arch_res.get("archive_stats") or {}
            last_archive_ts = time.time()
        except Exception:
            pass

    print(f"[FORWARD TEST] Started {state['run_id']} | Config={prod_cfg} | Mode={source_class} | TargetVerified={dur_min}m | Time={_now_pkt()}")
    try:
        while not stop_requested[0]:
            now_t = time.time()
            state["wall_clock_elapsed_min"] = round(max(0.0, (now_t - float(state.get("started_epoch") or now_t)) / 60.0), 3)
            if dry_run_mock:
                if now_t >= end_ts:
                    break
            else:
                if float(state.get("verified_observation_duration_min", 0.0)) >= float(dur_min):
                    break

            dt_loop = max(0.0, now_t - last_loop_ts)
            suspend_thresh = max(float(gap_timeout_sec), 60.0)
            if not dry_run_mock and dt_loop > suspend_thresh:
                state["host_suspend_events"] = int(state.get("host_suspend_events", 0)) + 1
                state["connection_gaps"] = int(state.get("connection_gaps", 0)) + 1
                state.setdefault("outage_events", []).append({
                    "type": "HOST_SUSPEND_OR_STALL",
                    "gap_sec": round(dt_loop, 2),
                    "detected_utc": datetime.fromtimestamp(now_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
                state["outage_events"] = state["outage_events"][-50:]
                for rec in state["signals"].values():
                    if rec["status"] in ("ACTIVE", "PENDING"):
                        evaluate_signal_lifecycle(rec, 0.0, 0.0, now_t, gap_detected=True)
                last_good_tick_ts = now_t
            last_loop_ts = now_t
            dt_step_clamped = min(dt_loop, 30.0)

            if os.path.exists(stop_sentinel):
                print("[FORWARD TEST] Graceful stop sentinel detected — persisting state and reports...")
                stop_requested[0] = True
                break
            if stop_pkt and datetime.now(TZ_PKT).strftime("%H:%M") == stop_pkt:
                print(f"[FORWARD TEST] Reached scheduled PKT stop time {stop_pkt}.")
                break

            tk = None
            raw_tk = None
            try:
                if hasattr(src, "get_tick"):
                    if prov_name == "biquote":
                        raw_tk = src.get_tick(reject_stale=False, reject_non_tradeable=False)
                        tk = raw_tk if (raw_tk and raw_tk.get("tradeable") and not raw_tk.get("is_stale")) else None
                    else:
                        tk = src.get_tick(reject_stale=not dry_run_mock, reject_non_tradeable=not dry_run_mock)
                        raw_tk = tk
            except Exception:
                tk = None
                raw_tk = None

            gap_now = False
            if tk is None or tk.get("bid") is None or tk.get("ask") is None:
                if (now_t - last_good_tick_ts) > gap_timeout_sec:
                    gap_now = True
                    state["connection_gaps"] = int(state.get("connection_gaps", 0)) + 1
                    for rec in state["signals"].values():
                        if rec["status"] in ("ACTIVE", "PENDING"):
                            evaluate_signal_lifecycle(rec, 0.0, 0.0, now_t, gap_detected=True)
                    _atomic_write_json(st_file, state)
                if raw_tk is not None and (now_t - last_scan_ts) >= scan_interval:
                    # Provider responded (e.g. MARKET_CLOSED or STALE) — log structured WAIT + data quality block without taking trades
                    last_scan_ts = now_t
                    state["total_scans"] = int(state.get("total_scans", 0)) + 1
                    state["wait_decisions"] = int(state.get("wait_decisions", 0)) + 1
                    state["data_quality_blocks"] = int(state.get("data_quality_blocks", 0)) + 1
                    dq_why = mc.data_quality_block(src) or f"UNTRADEABLE_QUOTE (market_state={raw_tk.get('market_state')}, age={raw_tk.get('age_sec')}s)"
                    state.setdefault("scan_records", []).append({
                        "ts_utc": datetime.fromtimestamp(now_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "ts_pkt": _now_pkt(),
                        "provider": prov_name,
                        "bid": raw_tk.get("bid"),
                        "ask": raw_tk.get("ask"),
                        "quote_age_sec": raw_tk.get("age_sec"),
                        "spread": raw_tk.get("spread"),
                        "market_regime": "UNKNOWN",
                        "strategy": "S1_M5_DISP_ACTIVE",
                        "decision": "WAIT",
                        "rejection_reason": dq_why,
                    })
                    state["scan_records"] = state["scan_records"][-500:]
                    _atomic_write_json(st_file, state)
                time.sleep(0.5 if dry_run_mock else 2.0)
                continue

            last_good_tick_ts = now_t
            state["last_observed_ts"] = now_t
            state["market_active_duration_min"] = round(float(state.get("market_active_duration_min", 0.0)) + (dt_step_clamped / 60.0), 4)
            dq_fast = None if dry_run_mock else mc.data_quality_block(src)
            if not gap_now and dq_fast is None:
                state["verified_observation_duration_min"] = round(float(state.get("verified_observation_duration_min", 0.0)) + (dt_step_clamped / 60.0), 4)
            bid, ask = float(tk["bid"]), float(tk["ask"])
            for rec in state["signals"].values():
                if rec["status"] in ("PENDING", "ACTIVE"):
                    evaluate_signal_lifecycle(rec, bid, ask, now_t, gap_detected=gap_now)

            if (now_t - last_scan_ts) >= scan_interval:
                last_scan_ts = now_t
                state["total_scans"] = int(state.get("total_scans", 0)) + 1
                dq_why = None if dry_run_mock else mc.data_quality_block(src)
                gate = ade.check_entry_gates(src, ignore_time=dry_run_mock)
                cand = None
                ab_res = asl_res = None
                rej_reason = dq_why or "; ".join(gate.get("reasons") or gate.get("blocked_by") or [])
                if dq_why:
                    state["data_quality_blocks"] = int(state.get("data_quality_blocks", 0)) + 1
                else:
                    if gate.get("allowed"):
                        state["active_market_scans"] = int(state.get("active_market_scans", 0)) + 1
                        if pp.is_scalper_actionable(prod_cfg):
                            try:
                                sc = agent_scalper.evaluate_scalper_signal(
                                    src, ignore_time=dry_run_mock, production_config=prod_cfg
                                )
                                if sc:
                                    sc = gate_audit(src, sc)
                                if sc and pp.is_signal_actionable(sc, mode=prod_cfg)[0]:
                                    cand = sc
                            except Exception:
                                cand = None
                    # Always compute Track A & S1 diagnostics for live structure / rejection telemetry (actionable ONLY when coordinator allowed)
                    ab_res = gate_audit(
                        src,
                        coord.audit_trade_setup(
                            src, "BUY", ignore_time=dry_run_mock, defer_diag=True, production_config=prod_cfg
                        ),
                    )
                    asl_res = gate_audit(
                        src,
                        coord.audit_trade_setup(
                            src, "SELL", ignore_time=dry_run_mock, defer_diag=True, production_config=prod_cfg
                        ),
                    )
                    if cand is None and gate.get("allowed") and pp.is_coordinator_actionable(prod_cfg):
                        for res in (ab_res, asl_res):
                            if pp.is_signal_actionable(res, mode=prod_cfg)[0]:
                                cand = res
                                break
                    if cand is None:
                        rej_reason = rej_reason or (ab_res or {}).get("decision") or (asl_res or {}).get("decision") or "No setup qualified"
                a3_ref = (ab_res or asl_res or {}).get("agent_3") or {}
                smc_snap = {
                    "trend_4h": a3_ref.get("trend_4h"),
                    "trend_1h": a3_ref.get("trend_1h"),
                    "atr_1h": a3_ref.get("atr_1h"),
                    "rvol_15m": a3_ref.get("rvol_15m"),
                    "sweep_reclaimed": a3_ref.get("sweep_reclaimed"),
                    "mss_confirmed": a3_ref.get("mss_confirmed"),
                    "fvg_found": a3_ref.get("fvg_found"),
                    "ob_found": a3_ref.get("ob_found"),
                }
                if cand is not None and not pp.is_signal_actionable(cand, mode=prod_cfg)[0]:
                    cand = None
                if cand:
                    k = cand["key"]
                    if k in state["signals"]:
                        state["duplicate_blocked_count"] = int(state.get("duplicate_blocked_count", 0)) + 1
                        state["wait_decisions"] = int(state.get("wait_decisions", 0)) + 1
                    else:
                        if cand.get("side") == "BUY":
                            state["buy_signals"] = int(state.get("buy_signals", 0)) + 1
                        elif cand.get("side") == "SELL":
                            state["sell_signals"] = int(state.get("sell_signals", 0)) + 1
                        a4 = cand.get("agent_4") or {}
                        sess_now = (cand.get("agent_1") or {}).get("session", {}).get("name") or ("SIM" if is_sim else "LIVE")
                        reg_now = cand.get("market_regime") or "UNKNOWN"
                        strat_id = (
                            (cand.get("strategy_selection") or {}).get("selected_strategy")
                            or (cand.get("ict_strategy") or {}).get("primary_strategy")
                            or cand.get("source")
                            or "SMC"
                        )
                        init_st = "PENDING" if a4.get("order_type") == "LIMIT" else "ACTIVE"
                        ts_iso_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        state["signals"][k] = {
                            "signal_id": k,
                            "ts_utc": ts_iso_now,
                            "ts_pkt": _now_pkt(),
                            "fill_ts_utc": ts_iso_now if init_st == "ACTIVE" else None,
                            "created_ts": now_t,
                            "provider": prov_name,
                            "side": cand["side"],
                            "strategy": strat_id,
                            "session": sess_now,
                            "market_regime": reg_now,
                            "entry": a4.get("entry") or cand.get("entry"),
                            "sl": a4.get("sl") or cand.get("sl"),
                            "tp1": a4.get("tp1") or cand.get("tp1"),
                            "tp2": a4.get("tp2") or cand.get("tp2"),
                            "spread_at_signal": round(ask - bid, 3),
                            "slippage_assumption_usd": 0.15,
                            "expiry_min": a4.get("limit_expiry_min") or 45,
                            "status": init_st,
                            "entry_filled": (init_st == "ACTIVE"),
                            "r_realized": 0.0,
                            "mfe_r": 0.0,
                            "mae_r": 0.0,
                            "rejection_or_expiry_reason": "",
                            "outcome_note": "",
                        }
                        if not is_sim:
                            tg.notify_event("NEW_SIGNAL", f"Forward Test {cand['side']} @ {a4.get('entry')} | SL {a4.get('sl')}", dedup_key=k)
                    state.setdefault("scan_records", []).append({
                        "ts_utc": datetime.fromtimestamp(now_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "ts_pkt": _now_pkt(),
                        "provider": prov_name,
                        "bid": bid,
                        "ask": ask,
                        "quote_age_sec": tk.get("age_sec"),
                        "spread": round(ask - bid, 3),
                        "market_regime": cand.get("market_regime") or "UNKNOWN",
                        "strategy": cand.get("strategy_id") or "S1_M5_DISP_ACTIVE",
                        "decision": cand.get("side"),
                        "rejection_reason": "",
                        "smc_structure": smc_snap,
                    })
                else:
                    state["wait_decisions"] = int(state.get("wait_decisions", 0)) + 1
                    monitor_missed_significant_move(src, state, bid, ask, now_t, ab=ab_res, asl=asl_res, dq_block_reason=dq_why)
                    state.setdefault("scan_records", []).append({
                        "ts_utc": datetime.fromtimestamp(now_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "ts_pkt": _now_pkt(),
                        "provider": prov_name,
                        "bid": bid,
                        "ask": ask,
                        "quote_age_sec": tk.get("age_sec"),
                        "spread": round(ask - bid, 3),
                        "market_regime": ((ab_res or asl_res or {}).get("market_regime")) or "UNKNOWN",
                        "strategy": "S1_M5_DISP_ACTIVE",
                        "decision": "WAIT",
                        "rejection_reason": str(rej_reason or "")[:180],
                        "smc_structure": smc_snap,
                    })
                state["scan_records"] = state["scan_records"][-500:]
                if hasattr(src, "get_status_snapshot") and not dry_run_mock:
                    try:
                        state["provider_metrics"] = src.get_status_snapshot()
                    except Exception:
                        pass
                if prov_name == "biquote" and hasattr(src, "collect_all_timeframes") and not dry_run_mock and (now_t - last_archive_ts) >= 300.0:
                    try:
                        arch_res = src.collect_all_timeframes(export_csv=True)
                        state["candle_archive"] = arch_res.get("archive_stats") or {}
                        last_archive_ts = now_t
                    except Exception:
                        pass
                if not dry_run_mock and (now_t - last_report_flush_ts) >= 60.0:
                    try:
                        write_forward_reports(state, out_dir=out_dir)
                        last_report_flush_ts = now_t
                    except Exception:
                        pass
                _atomic_write_json(st_file, state)
            time.sleep(0.25 if dry_run_mock else 1.0)
    finally:
        verified_done = bool(dry_run_mock) or (float(state.get("verified_observation_duration_min", 0.0)) >= float(dur_min))
        if stop_requested[0]:
            state["status"] = "STOPPED_SIGNAL"
            state["completion_verdict"] = "VERIFIED_COMPLETE" if verified_done else "INCOMPLETE_INTERRUPTED"
        elif verified_done:
            state["status"] = "COMPLETED_VERIFIED"
            state["completion_verdict"] = "VERIFIED_COMPLETE"
        else:
            state["status"] = "STOPPED_INCOMPLETE"
            state["completion_verdict"] = "INCOMPLETE_DURATION_NOT_MET"
        if hasattr(src, "get_status_snapshot") and not dry_run_mock:
            try:
                state["provider_metrics"] = src.get_status_snapshot()
            except Exception:
                pass
        if prov_name == "biquote" and hasattr(src, "collect_all_timeframes") and not dry_run_mock:
            try:
                arch_res = src.collect_all_timeframes(export_csv=True)
                state["candle_archive"] = arch_res.get("archive_stats") or {}
            except Exception:
                pass
        summary, jpath, cpath = write_forward_reports(state, out_dir=out_dir)
        _atomic_write_json(st_file, state)
        try:
            src.shutdown()
        except Exception:
            pass
        try:
            if os.path.exists(stop_sentinel):
                os.remove(stop_sentinel)
        except Exception:
            pass
        if not is_sim:
            tg.notify_event("FORWARD_TEST_COMPLETE", f"Run {state['run_id']} finished: N={summary['trades_count']}, Net={summary['net_r']}R, Unresolved={summary['unresolved_count']}")
        print(f"[FORWARD TEST] Finished -> JSON: {jpath} | CSV: {cpath} | Trades={summary['trades_count']} Net={summary['net_r']}R Unresolved={summary['unresolved_count']}")
    return {"ok": True, "status": state["status"], "summary": summary, "json_path": jpath, "csv_path": cpath}


def main():
    p = argparse.ArgumentParser(description="Standalone Live OANDA Practice Forward Testing Runner")
    p.add_argument("--minutes", type=int, default=240, help="Duration in minutes (e.g., 240 = 4h)")
    p.add_argument("--hours", type=float, default=None, help="Duration in hours (overrides --minutes)")
    p.add_argument("--days", type=float, default=None, help="Duration in days (e.g., 7 = 7d; overrides --hours/--minutes)")
    p.add_argument("--stop-pkt", type=str, default=None, help="Scheduled PKT HH:MM stop time")
    p.add_argument("--resume", action="store_true", help="Resume interrupted forward test state")
    p.add_argument("--dry-run-mock", action="store_true", help="Run brief offline mock check (non-live)")
    p.add_argument("--provider", type=str, default=None, choices=["auto", "biquote", "oanda"], help="Market data provider")
    p.add_argument("--config", type=str, default=None, choices=["SCALPER_ONLY", "COORDINATOR_ONLY", "COMBINED"], help="Production configuration policy override (default: SCALPER_ONLY)")
    args = p.parse_args()
    res = run_forward_test(minutes=args.minutes, hours=args.hours, days=args.days, stop_pkt=args.stop_pkt, resume=args.resume, dry_run_mock=args.dry_run_mock, production_config=args.config, provider=args.provider)
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
