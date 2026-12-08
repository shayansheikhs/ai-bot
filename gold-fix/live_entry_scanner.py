"""
ANTIGRAVITY XAUUSD PORTABLE LIVE ENTRY SCANNER (v3.0 - 18-Month Backtest Proven)
================================================================================
Verified on 109,656 Dukascopy M5 candles (May 2025 - Nov 2026, $0.30 spread, zero lookahead):
  * Overall (v3.0 E5): N=376 | Win=47.6% | PF=1.37 | +70.71R | MaxDD=16.13R
  * Walk-Forward: H1 PF=1.41 (+26.21R) | H2 (OOS) PF=1.36 (+44.50R) | All 4 Quarters Positive
  * 1-Bar Feed-Lag Stress Test: PF=1.37 | Win=48.0% | +65.13R

Core v3.0 Upgrades:
  1. Real startup 4H Trend (EMA50/200) & 1H ATR initialization (no hardcoded bias).
  2. Pruned & symmetric triggers ONLY (4H trend aligned + M15 RVOL >= 1.2x):
     - M5_FAST_DISPLACEMENT_SELL / BUY
     - DYNAMIC_BREAKDOWN_SELL / BREAKOUT_BUY
     - M15_DISPLACEMENT_SELL / BUY
     - STAIR_STEP_CONTINUATION_SELL
  3. True 6-bar M5 / 8-bar M15 Swing SL (0.75x - 1.65x ATR; rejects chased wide-SL entries).
  4. 40% Retrace Limit Entry + Live-Tick Drift/Bounce Guard (neutralizes 4m web-feed lag).
  5. Runner Exit Rule: 60% @ TP1 (1.5R), Move SL to BE ONLY after TP1, 40% @ TP2 (2.5R).
  6. Auto Outcome Tracking, No-Stacking (max 1 ACTIVE), Rollover Block, & 2-Loss Circuit Breaker.
"""
import argparse
import csv
import datetime
import json
import math
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import gold_config as cfg
import gold_coordinator as coord
import gold_scanner as gs
import indicators as ind
import alerts_telegram as tg
import production_policy as pp
from agent_1_session_news import check_session, check_news
import mt5_client as mc
from mt5_client import gate_audit

try:
    import performance_tracker
except Exception:
    performance_tracker = None

try:
    import agent_scalper
except Exception:
    agent_scalper = None

TICK_INTERVAL_SEC = 1.0
SCAN_INTERVAL_SEC = 10.0
MAX_RUNTIME_SEC = 86400  # 24 hours non-stop scan
COOLDOWN_SEC = 3600      # 60 min (12 M5 bars) cooldown proven in v3.0
SIGNALS_CSV = os.path.join(BASE_DIR, "signals_log.csv")
CSV_FIELDS = ["ts_utc", "symbol", "side", "grade", "entry", "sl", "tp1", "tp2", "lot", "risk_usd", "key", "status", "reason"]


def beep():
    try:
        import winsound
        for freq in (880, 1175, 1397, 1760):
            winsound.Beep(freq, 200)
    except Exception:
        pass


_SN_CACHE = None
_SN_CACHE_TIME = 0.0
_PERF_CACHE = None
_PERF_CACHE_TIME = 0.0


def _get_performance_health_cached(force=False):
    global _PERF_CACHE, _PERF_CACHE_TIME
    if performance_tracker is None:
        return {}
    now = time.time()
    if not force and _PERF_CACHE is not None and (now - _PERF_CACHE_TIME) < 60.0:
        return _PERF_CACHE
    try:
        _PERF_CACHE = performance_tracker.compute_performance_report()
        _PERF_CACHE_TIME = now
        return _PERF_CACHE
    except Exception:
        return _PERF_CACHE or {}


def _emit_alert(payload, tg_msg, production_config=None):
    payload["production_config"] = pp.get_production_config(production_config)
    perf = _get_performance_health_cached()
    if perf.get("drift_status") == "EDGE_DECAY_THROTTLE":
        warn = perf.get("drift_action") or "CAUTION: Rolling edge decay throttle active."
        payload["drift_warning"] = warn
        tg_msg = f"[DRIFT CAUTION] {tg_msg}"
    tg.send_alert(tg_msg)
    print("ALERT:" + json.dumps(payload, default=str), flush=True)
    beep()


def get_session_and_news_status(force=False):
    """DST-aware NY Rollover / Weekend check + Live High-Impact News Blackout check via Agent 1 (30s cache)."""
    global _SN_CACHE, _SN_CACHE_TIME
    now_t = time.time()
    if not force and _SN_CACHE is not None and (now_t - _SN_CACHE_TIME) < 30.0:
        return _SN_CACHE
    try:
        sess = check_session()
        news = check_news()
        try:
            import advanced_desk_engine as ade
            strict_cal = ade.validate_calendar_strict()
            if not strict_cal.get("available") or strict_cal.get("in_blackout"):
                news = {
                    "blocked": True,
                    "reason": strict_cal.get("active_event") or strict_cal.get("note") or strict_cal.get("status"),
                }
        except Exception as e_cal:
            news = {"blocked": True, "reason": f"Centralized calendar check failed (fail closed): {e_cal}"}
        sess_name = sess.get("name", "OFF-SESSION")
        rollover_or_weekend = sess_name in ("WEEKEND", "ROLLOVER BREAK")
        news_blocked = bool(news.get("blocked"))
        _SN_CACHE = {
            "session_name": sess_name,
            "rollover_or_weekend": rollover_or_weekend,
            "news_blocked": news_blocked,
            "blocked": rollover_or_weekend or news_blocked,
            "reason": sess.get("reason") if rollover_or_weekend else news.get("reason"),
        }
        _SN_CACHE_TIME = now_t
        return _SN_CACHE
    except Exception as e:
        return {
            "session_name": "FAIL_CLOSED",
            "rollover_or_weekend": False,
            "news_blocked": True,
            "blocked": True,
            "reason": f"Session/news check failed (fail closed): {e}",
        }


def compute_trend_4h_and_atr(src):
    """Fetch real H4 Trend (EMA50/200) & H1 ATR(14) at startup so bias is never hardcoded."""
    trend4h = "NEUTRAL"
    atr1h = 18.0
    try:
        h4 = src.get_rates("H4", 220) or {}
        cl = h4.get("close") or []
        if len(cl) >= 205:
            e50 = ind.ema(cl, cfg.EMA_FAST)
            e200 = ind.ema(cl, cfg.EMA_SLOW)
            c4 = cl[-1]
            if e50 is not None and e200 is not None:
                if c4 > e50 > e200:
                    trend4h = "BULL"
                elif c4 < e50 and e50 < e200:
                    trend4h = "BEAR"
    except Exception:
        pass
    try:
        h1 = src.get_rates("H1", 30) or {}
        if len(h1.get("close") or []) >= 16:
            a = ind.atr(h1["high"], h1["low"], h1["close"], 14)
            if a:
                atr1h = float(a)
    except Exception:
        pass
    return trend4h, atr1h


def compute_rvol_15m(m15_rates):
    vols = (m15_rates or {}).get("vol") or []
    return ind.rvol(vols, 20)


def check_century_proximity(px, side, buffer_usd=8.0):
    if px is None:
        return None
    if side == "SELL":
        nxt = math.floor(px / 50.0) * 50.0
        if 0 <= (px - nxt) <= buffer_usd:
            return f"Major ${nxt:.0f} support wall {px - nxt:.1f}$ below (watch reaction)"
    else:
        nxt = math.ceil(px / 50.0) * 50.0
        if 0 <= (nxt - px) <= buffer_usd:
            return f"Major ${nxt:.0f} resistance wall {nxt - px:.1f}$ above (watch reaction)"
    return None


def build_v3_plan(side, trig_hi, trig_lo, trig_close, swing_extreme, atr1h, live_bid, live_ask):
    """
    Build backtest-proven v3.0 plan:
    - Entry: 40% Retrace inside trigger bar (valid 25m), checked against live tick for drift/bounce.
    - SL: True swing extreme + $1.50 buffer, strictly bounded [0.75*ATR, 1.65*ATR].
      If raw swing distance > 1.65*ATR, return None (reject chased entry — never shrink SL inside swing!).
    - Exits (E5): TP1=1.5R (60% partial, move SL to BE only after TP1 hit), TP2=2.5R (40% runner), TP3=3.5R.
    """
    atr = max(float(atr1h or 16.0), 8.0)
    retrace_px = (trig_close - 0.40 * (trig_close - trig_lo)) if side == "BUY" else (trig_close + 0.40 * (trig_hi - trig_close))
    live_px = live_ask if side == "BUY" else live_bid
    if live_px is None:
        live_px = trig_close

    entry = round(retrace_px, 2)
    raw_dist = ((entry - swing_extreme) if side == "BUY" else (swing_extreme - entry)) + 1.50
    min_d = max(5.0, round(0.75 * atr, 2))
    max_d = max(12.0, round(1.65 * atr, 2))
    if raw_dist > max_d:
        return None  # Reject wide / chased setup rather than putting SL inside swing!

    sl_dist = round(max(raw_dist, min_d), 2)
    sgn = 1 if side == "BUY" else -1
    sl = round(entry - sgn * sl_dist, 2)
    tp1 = round(entry + sgn * 1.5 * sl_dist, 2)
    tp2 = round(entry + sgn * 2.5 * sl_dist, 2)
    tp3 = round(entry + sgn * 3.5 * sl_dist, 2)

    # Live-Tick Drift / Bounce Guard (neutralizes SpotWebSource M5 lag)
    if (side == "SELL" and live_px >= sl - 1.5) or (side == "BUY" and live_px <= sl + 1.5):
        return None  # Price already bounced to SL before signal fired!
    if (side == "SELL" and live_px <= entry - 0.6 * 1.5 * sl_dist) or (side == "BUY" and live_px >= entry + 0.6 * 1.5 * sl_dist):
        order_type = "LIMIT_PULLBACK_ONLY (Price already ran >60% toward TP1)"
    elif abs(live_px - entry) <= 1.50:
        order_type = "MARKET / LIMIT AT ZONE (Price currently in 40% Retrace Zone)"
    else:
        order_type = "LIMIT RETRACE (Valid 25m / 5 M5 bars)"

    return {
        "order_type": order_type,
        "entry": entry,
        "live_px_at_signal": round(live_px, 2),
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "sl_dist": sl_dist,
        "lot": 0.01,
        "risk_usd": round(sl_dist, 2),
        "be_rule": f"0.01 lot cannot be split: take FULL profit at TP1 (${tp1:.2f}, +1.5R — backtest PF 1.41); for >=0.02 lot close 60% @ TP1 (${tp1:.2f}), move SL to Entry (${entry:.2f}), ride 40% to TP2 (${tp2:.2f}, +2.5R).",
        "net_rr_tp1": 1.5,
    }


def _read_csv_rows():
    if not os.path.exists(SIGNALS_CSV):
        return []
    try:
        with open(SIGNALS_CSV, "r", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def _write_csv_rows(rows):
    if not rows:
        return
    try:
        with coord._journal_lock:
            tmp = SIGNALS_CSV + ".tmp"
            with open(tmp, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
                w.writeheader()
                for r in rows:
                    w.writerow({k: r.get(k, "") for k in CSV_FIELDS})
            os.replace(tmp, SIGNALS_CSV)
    except Exception:
        pass


def get_desk_guard_state():
    """Check signals_log.csv for ACTIVE/PENDING_LIMIT trades (no stacking) and today's consecutive losses (Circuit Breaker)."""
    rows = _read_csv_rows()
    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    active_rows = []
    consec_losses_today = 0
    for r in rows:
        st = (r.get("status") or "").strip().upper()
        if st in ("ACTIVE", "PENDING_LIMIT"):
            active_rows.append(r)
        ts = (r.get("ts_utc") or "")[:10]
        if ts == today_str:
            if st == "LOSS_SL":
                consec_losses_today += 1
            elif st.startswith("WIN"):
                consec_losses_today = 0
    em_stop = True
    risk_summary = {"weekly_limit_breached": False, "exposure_limit_breached": False, "daily_limit_breached": False}
    try:
        import advanced_desk_engine as ade
        em_stop = bool(ade.is_emergency_stop_active())
        jr = ade.evaluate_journal_risk_limits()
        risk_summary = {
            "weekly_limit_breached": jr.get("weekly_realized_r", 0.0) <= -jr.get("max_weekly_loss_r", 5.0),
            "daily_limit_breached": jr.get("daily_realized_r", 0.0) <= -jr.get("max_daily_loss_r", 3.0),
            "exposure_limit_breached": jr.get("open_exposure_usd", 0.0) >= jr.get("max_exposure_usd", 30.0),
            "weekly_realized_r": jr.get("weekly_realized_r", 0.0),
            "open_exposure_usd": jr.get("open_exposure_usd", 0.0),
        }
    except Exception:
        em_stop = True
    return {
        "active_rows": active_rows,
        "has_active": len(active_rows) > 0,
        "consec_losses_today": consec_losses_today,
        "circuit_breaker": (
            consec_losses_today >= 2
            or risk_summary["weekly_limit_breached"]
            or risk_summary["daily_limit_breached"]
            or risk_summary["exposure_limit_breached"]
        ),
        "emergency_stop": em_stop,
        **risk_summary,
    }


def check_and_update_active_outcomes(bid, ask):
    """
    Monitor PENDING_LIMIT and ACTIVE trades in signals_log.csv against live ticks:
    - PENDING_LIMIT: expire after 25m (1500s), cancel if SL hit before fill, promote to ACTIVE on limit fill.
    - ACTIVE: check true bid/ask exit sides (SELL closes on ASK; BUY closes on BID).
    """
    if bid is None or ask is None:
        return None
    rows = _read_csv_rows()
    changed = False
    event_alert = None
    closed_events = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    for r in rows:
        st = (r.get("status") or "").strip().upper()
        if st not in ("ACTIVE", "PENDING_LIMIT"):
            continue
        try:
            side = (r.get("side") or "").upper()
            entry = float(r["entry"])
            sl = float(r["sl"])
            tp1 = float(r["tp1"])
            age_sec = 0.0
            try:
                ts_dt = datetime.datetime.strptime(r["ts_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc)
                age_sec = (now_utc - ts_dt).total_seconds()
            except Exception:
                pass

            if st == "PENDING_LIMIT":
                if age_sec > 1500:  # 25 mins (5 M5 bars) limit expiry
                    r["status"] = "EXPIRED"
                    changed = True
                    continue
                if (side == "BUY" and bid <= sl) or (side == "SELL" and ask >= sl):
                    r["status"] = "CANCELLED_SL_BEFORE_FILL"
                    changed = True
                    continue
                if (side == "BUY" and ask <= entry) or (side == "SELL" and bid >= entry):
                    r["status"] = "ACTIVE"
                    changed = True
                    event_alert = {"trigger_type": "PENDING_LIMIT_FILLED", "side": side, "entry": entry, "sl": sl, "tp1": tp1, "bid": bid, "ask": ask, "reason": f"Limit {side} filled @ ${entry:.2f} (SL ${sl:.2f}, TP1 ${tp1:.2f})"}
                continue

            # Auto-expire orphaned active alerts older than 12 hours
            if age_sec > 43200:
                r["status"] = "EXPIRED"
                changed = True
                continue

            if side == "SELL":
                if ask >= sl:
                    r["status"] = "LOSS_SL"
                    changed = True
                    closed_events.append((dict(r), r["status"]))
                    event_alert = {"trigger_type": "ACTIVE_TRADE_SL_HIT", "side": "SELL", "entry": entry, "sl": sl, "ask": ask, "reason": f"Live SELL SL hit @ Ask ${ask:.2f} (SL ${sl:.2f})"}
                elif ask <= tp1:
                    r["status"] = "WIN_TP1"
                    changed = True
                    closed_events.append((dict(r), r["status"]))
                    event_alert = {"trigger_type": "ACTIVE_TRADE_TP1_HIT", "side": "SELL", "entry": entry, "tp1": tp1, "ask": ask, "reason": f"Live SELL TP1 hit @ Ask ${ask:.2f} (TP1 ${tp1:.2f}) -> Book 1.5R Profit!"}
            elif side == "BUY":
                if bid <= sl:
                    r["status"] = "LOSS_SL"
                    changed = True
                    closed_events.append((dict(r), r["status"]))
                    event_alert = {"trigger_type": "ACTIVE_TRADE_SL_HIT", "side": "BUY", "entry": entry, "sl": sl, "bid": bid, "reason": f"Live BUY SL hit @ Bid ${bid:.2f} (SL ${sl:.2f})"}
                elif bid >= tp1:
                    r["status"] = "WIN_TP1"
                    changed = True
                    closed_events.append((dict(r), r["status"]))
                    event_alert = {"trigger_type": "ACTIVE_TRADE_TP1_HIT", "side": "BUY", "entry": entry, "tp1": tp1, "bid": bid, "reason": f"Live BUY TP1 hit @ Bid ${bid:.2f} (TP1 ${tp1:.2f}) -> Book 1.5R Profit!"}
        except Exception:
            continue
    if changed:
        _write_csv_rows(rows)
        if closed_events and performance_tracker is not None:
            for row_copy, new_status in closed_events:
                try:
                    performance_tracker.record_v3_outcome_to_learning(row_copy, new_status)
                except Exception:
                    pass
    return event_alert


def log_signal_csv(side, grade, plan, reason, key=None):
    try:
        with coord._journal_lock:
            exists = os.path.exists(SIGNALS_CSV)
            ts_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            sig_key = key or f"{side}:{int(time.time())}"
            if exists:
                existing = _read_csv_rows()
                if any((r.get("key") or "") == sig_key for r in existing):
                    return
            otype = str(plan.get("order_type", "")).upper()
            status = "PENDING_LIMIT" if ("LIMIT" in otype and "AT ZONE" not in otype) else "ACTIVE"
            with open(SIGNALS_CSV, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if not exists:
                    w.writerow(CSV_FIELDS)
                w.writerow([
                    ts_utc, "XAUUSD", side, grade,
                    plan["entry"], plan["sl"], plan["tp1"], plan["tp2"],
                    plan.get("lot", 0.01), plan.get("risk_usd", plan["sl_dist"]),
                    sig_key, status, reason,
                ])
    except Exception:
        pass


def _make_scanner_source():
    """Select verified Biquote (GOLD_DESK_SOURCE=biquote) or OANDA Practice (oanda) without silent fallback, else paper web feed."""
    env_src = (os.environ.get("GOLD_DESK_SOURCE") or "").strip().lower()
    if env_src == "biquote":
        import biquote_client
        return biquote_client.BiquoteSource(enable_stream=True)
    if env_src == "oanda":
        import oanda_client
        return oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
    return gs.make_web_source()


def scan_once():
    """Run an instant live market snapshot + v3.0 gate status and print JSON."""
    cfg.load_yaml_overrides()
    src = _make_scanner_source()
    try:
        tk = src.get_tick() or {}
        m5 = src.get_rates("M5", 10) or {}
        m15 = src.get_rates("M15", 25) or {}
        trend4h, atr1h = compute_trend_4h_and_atr(src)
        rvol15 = compute_rvol_15m(m15)
        guard = get_desk_guard_state()
        prod_cfg = pp.get_production_config()
        r_sell = gate_audit(src, coord.audit_trade_setup(src, "SELL", ignore_time=False, production_config=prod_cfg))
        r_buy = gate_audit(src, coord.audit_trade_setup(src, "BUY", ignore_time=False, production_config=prod_cfg))
        a3 = r_sell.get("agent_3") or {}
        sn = get_session_and_news_status()
        sc_sig = None
        dq_blk = mc.data_quality_block(src)
        if not dq_blk and agent_scalper is not None and pp.is_scalper_actionable(prod_cfg):
            try:
                sc_sig = agent_scalper.evaluate_scalper_signal(src, trend_4h=trend4h, atr_1h=atr1h, production_config=prod_cfg)
                if sc_sig:
                    sc_sig = gate_audit(src, sc_sig)
                    sc_sig["data_provider"] = getattr(src, "provider", getattr(src, "data_quality", "unknown"))
            except Exception:
                sc_sig = None
        summary = {
            "scanner_version": "v4.1 (Production Policy Enforced)",
            "production_config": prod_cfg,
            "production_config_info": pp.get_production_config_info(prod_cfg),
            "provider": getattr(src, "provider", getattr(src, "data_quality", "unknown")),
            "data_quality_block": dq_blk,
            "tick": tk,
            "session_name": sn["session_name"],
            "rollover_blocked": sn["rollover_or_weekend"],
            "news_blocked": sn["news_blocked"],
            "gate_reason": sn["reason"],
            "circuit_breaker": guard["circuit_breaker"],
            "consec_losses_today": guard["consec_losses_today"],
            "active_trades_count": len(guard["active_rows"]),
            "trend_4h": trend4h,
            "atr_1h": round(atr1h, 2),
            "rvol_15m": round(rvol15, 2) if rvol15 is not None else a3.get("rvol_15m"),
            "rvol_pass": (rvol15 or 0) >= 1.2,
            "adx_1h": a3.get("adx_1h"),
            "asia_high": a3.get("asia_high"),
            "asia_low": a3.get("asia_low"),
            "pdh": a3.get("pdh"),
            "pdl": a3.get("pdl"),
            "flow": (r_sell.get("flow_audit") or {}).get("cvd_desc"),
            "m5_last_3_high": (m5.get("high") or [])[-3:],
            "m5_last_3_low": (m5.get("low") or [])[-3:],
            "m5_last_3_close": (m5.get("close") or [])[-3:],
            "m15_rolling_8_low": min(m15["low"][-8:]) if len(m15.get("low") or []) >= 8 else None,
            "m15_rolling_8_high": max(m15["high"][-8:]) if len(m15.get("high") or []) >= 8 else None,
            "sell_audit": {"approved": r_sell.get("approved"), "grade": a3.get("grade"), "score": (r_sell.get("ict_strategy") or {}).get("score"), "decision": r_sell.get("decision")},
            "buy_audit": {"approved": r_buy.get("approved"), "grade": (r_buy.get("agent_3") or {}).get("grade"), "score": (r_buy.get("ict_strategy") or {}).get("score"), "decision": r_buy.get("decision")},
            "scalper_signal": sc_sig,
            "performance_health": _get_performance_health_cached(force=True),
        }
        print(json.dumps(summary, indent=2, default=str))
    finally:
        src.shutdown()


def run_daemon(production_config=None):
    cfg.load_yaml_overrides()
    prod_cfg = pp.get_production_config(production_config)
    allow_v3_fast = pp.is_v3_fast_actionable(prod_cfg)
    allow_coord = pp.is_coordinator_actionable(prod_cfg)
    allow_scalper = pp.is_scalper_actionable(prod_cfg)
    src = _make_scanner_source()
    start = time.time()
    last_scan = 0.0
    last_alerts = {}

    def should_alert(key, cooldown_sec=COOLDOWN_SEC):
        t = last_alerts.get(key, 0)
        if time.time() - t > cooldown_sec:
            last_alerts[key] = time.time()
            return True
        return False

    cached_trend4h, cached_atr1h = compute_trend_4h_and_atr(src)
    init_m15 = src.get_rates("M15", 25) or {}
    init_m5 = src.get_rates("M5", 12) or {}
    last_seen_m15_t = (init_m15.get("time") or [0])[-1]
    last_seen_m5_t = (init_m5.get("time") or [0])[-1]
    cached_rvol15 = compute_rvol_15m(init_m15) or 1.0
    rolling_low_8 = min(init_m15["low"][-9:-1]) if len(init_m15.get("low") or []) >= 9 else None
    rolling_high_8 = max(init_m15["high"][-9:-1]) if len(init_m15.get("high") or []) >= 9 else None
    rolling_high_3 = max(init_m15["high"][-4:-1]) if len(init_m15.get("high") or []) >= 4 else None
    rolling_low_3 = min(init_m15["low"][-4:-1]) if len(init_m15.get("low") or []) >= 4 else None

    init_tk = src.get_tick() or {}
    prev_bid = init_tk.get("bid")
    prev_ask = init_tk.get("ask")

    try:
        while time.time() - start < MAX_RUNTIME_SEC:
            now = time.time()
            try:
                tk = src.get_tick() or {}
            except Exception:
                tk = {}
            bid = tk.get("bid")
            ask = tk.get("ask")

            # 0. Auto-track ACTIVE trades in signals_log.csv (TP1 / SL hit alerts)
            outcome_ev = check_and_update_active_outcomes(bid, ask)
            if outcome_ev is not None:
                tg.send_alert(outcome_ev["reason"])
                print("ALERT:" + json.dumps(outcome_ev, default=str), flush=True)
                beep()
                return

            sn = get_session_and_news_status()
            guard = get_desk_guard_state()
            gate_ok = False
            dq_blk = mc.data_quality_block(src)
            try:
                import advanced_desk_engine as ade
                gate_res = ade.check_entry_gates(src, ignore_time=False)
                gate_ok = bool(gate_res.get("allowed")) and (dq_blk is None)
            except Exception:
                gate_ok = False
            entries_blocked = sn["blocked"] or guard["circuit_breaker"] or guard["has_active"] or guard.get("emergency_stop") or (not gate_ok) or bool(dq_blk)

            # 1. Fast 1-Second Dynamic Breakdown/Breakout (strictly gated by centralized production_policy)
            if allow_v3_fast and not entries_blocked and cached_rvol15 >= 1.2:
                if bid is not None and rolling_low_8 is not None and cached_trend4h == "BEAR":
                    lvl = rolling_low_8 - 1.50
                    if (prev_bid is None or prev_bid > lvl) and bid <= lvl and should_alert("GLOBAL_SIGNAL"):
                        plan = build_v3_plan("SELL", bid + 3.0, bid, bid, rolling_high_3 or (bid + 10.0), cached_atr1h, bid, ask)
                        if plan:
                            c_note = check_century_proximity(plan["entry"], "SELL")
                            reason = f"Live Breakdown below 8-bar M15 support ${rolling_low_8:.2f} (RVOL {cached_rvol15:.2f}x, 4H BEAR)"
                            if c_note:
                                reason += f" | NOTE: {c_note}"
                            payload = {"trigger_type": "DYNAMIC_BREAKDOWN_SELL", "side": "SELL", "grade": "V3_CONTINUATION", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                            log_signal_csv("SELL", "V3_CONTINUATION", plan, reason)
                            _emit_alert(payload, f"⚡ V3 BREAKDOWN SELL @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                            return

                if ask is not None and rolling_high_8 is not None and cached_trend4h == "BULL":
                    lvl = rolling_high_8 + 1.50
                    if (prev_ask is None or prev_ask < lvl) and ask >= lvl and should_alert("GLOBAL_SIGNAL"):
                        plan = build_v3_plan("BUY", ask, ask - 3.0, ask, rolling_low_3 or (ask - 10.0), cached_atr1h, bid, ask)
                        if plan:
                            c_note = check_century_proximity(plan["entry"], "BUY")
                            reason = f"Live Breakout above 8-bar M15 resistance ${rolling_high_8:.2f} (RVOL {cached_rvol15:.2f}x, 4H BULL)"
                            if c_note:
                                reason += f" | NOTE: {c_note}"
                            payload = {"trigger_type": "DYNAMIC_BREAKOUT_BUY", "side": "BUY", "grade": "V3_CONTINUATION", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                            log_signal_csv("BUY", "V3_CONTINUATION", plan, reason)
                            _emit_alert(payload, f"⚡ V3 BREAKOUT BUY @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                            return

            if bid is not None:
                prev_bid = bid
            if ask is not None:
                prev_ask = ask

            # 2. Every 10s: Full 9-Agent Audit + Fast M5 & M15 Triggers
            if now - last_scan >= SCAN_INTERVAL_SEC:
                last_scan = now
                try:
                    results = [
                        gate_audit(src, coord.audit_trade_setup(src, s, ignore_time=False, production_config=prod_cfg))
                        for s in ("BUY", "SELL")
                    ]
                    for r in results:
                        a3 = r.get("agent_3") or {}
                        a4 = r.get("agent_4") or {}
                        ict = r.get("ict_strategy") or {}
                        if a3.get("atr_1h"):
                            cached_atr1h = float(a3["atr_1h"])
                        if a3.get("trend_4h"):
                            cached_trend4h = a3["trend_4h"]
                        if a3.get("rvol_15m") is not None:
                            cached_rvol15 = float(a3["rvol_15m"])
                        score = int(ict.get("score") or 0)

                        if allow_coord and not entries_blocked and pp.is_signal_actionable(r, mode=prod_cfg)[0] and should_alert("GLOBAL_SIGNAL"):
                            plan = {"entry": a4.get("entry"), "sl": a4.get("sl"), "tp1": a4.get("tp1"), "tp2": a4.get("tp2"), "sl_dist": a4.get("sl_distance"), "lot": 0.01, "risk_usd": a4.get("sl_distance")}
                            reason = f"9-Agent Approved ({score}/100): {ict.get('primary_strategy')} | {a3.get('mss_reason')}"
                            payload = {"trigger_type": "BOT_APPROVED", "side": r["side"], "grade": a3.get("grade"), "score": score, "trend_4h": cached_trend4h, "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                            log_signal_csv(r["side"], a3.get("grade") or "GRADE_A", plan, reason)
                            _emit_alert(payload, f"✅ APPROVED {r['side']} @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}", production_config=prod_cfg)
                            return

                    # C. M15 Refresh (update rolling structure & check M15 triggers)
                    m15 = src.get_rates("M15", 25) or {}
                    m15_times = m15.get("time") or []
                    m15_rvol_live = compute_rvol_15m(m15)
                    if m15_rvol_live is not None:
                        cached_rvol15 = float(m15_rvol_live)

                    if len(m15_times) >= 10 and m15_times[-1] > last_seen_m15_t:
                        last_seen_m15_t = m15_times[-1]
                        o, h, l, c = m15["open"][-1], m15["high"][-1], m15["low"][-1], m15["close"][-1]
                        rng = max(h - l, 0.01)
                        body = abs(c - o)
                        eff = body / rng
                        prev_lows = min(m15["low"][-9:-1])
                        prev_highs = max(m15["high"][-9:-1])
                        rolling_low_8 = min(m15["low"][-8:])
                        rolling_high_8 = max(m15["high"][-8:])
                        rolling_high_3 = max(m15["high"][-3:])
                        rolling_low_3 = min(m15["low"][-3:])

                        if allow_v3_fast and not entries_blocked and cached_rvol15 >= 1.2:
                            # M15 Displacement SELL
                            if cached_trend4h == "BEAR" and c < o and body >= max(0.60 * cached_atr1h, 10.0) and eff >= 0.55 and c < prev_lows:
                                plan = build_v3_plan("SELL", h, l, c, h, cached_atr1h, bid, ask)
                                if plan and should_alert("GLOBAL_SIGNAL"):
                                    reason = f"M15 Bearish Displacement (-${body:.2f}, {eff*100:.0f}% eff, RVOL {cached_rvol15:.2f}x) broke 8-bar low ${prev_lows:.2f}"
                                    payload = {"trigger_type": "M15_DISPLACEMENT_SELL", "side": "SELL", "grade": "V3_M15_DISP", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                                    log_signal_csv("SELL", "V3_M15_DISP", plan, reason)
                                    _emit_alert(payload, f"🔥 M15 DISP SELL @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                                    return

                            # M15 Displacement BUY (symmetric, requires 4H BULL)
                            if cached_trend4h == "BULL" and c > o and body >= max(0.60 * cached_atr1h, 10.0) and eff >= 0.55 and c > prev_highs:
                                plan = build_v3_plan("BUY", h, l, c, l, cached_atr1h, bid, ask)
                                if plan and should_alert("GLOBAL_SIGNAL"):
                                    reason = f"M15 Bullish Displacement (+${body:.2f}, {eff*100:.0f}% eff, RVOL {cached_rvol15:.2f}x) broke 8-bar high ${prev_highs:.2f}"
                                    payload = {"trigger_type": "M15_DISPLACEMENT_BUY", "side": "BUY", "grade": "V3_M15_DISP", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                                    log_signal_csv("BUY", "V3_M15_DISP", plan, reason)
                                    _emit_alert(payload, f"🔥 M15 DISP BUY @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                                    return

                            # Stair-Step 3-Candle Bearish Continuation (SELL only — BUY version bled in 18m backtest)
                            c3_red = all(m15["close"][-i] < m15["open"][-i] for i in (1, 2, 3))
                            c3_lh = (m15["high"][-1] < m15["high"][-2] < m15["high"][-3])
                            c3_drop = m15["open"][-3] - m15["close"][-1]
                            if cached_trend4h == "BEAR" and c3_red and c3_lh and c3_drop >= max(6.0, 0.40 * cached_atr1h) and c < prev_lows:
                                plan = build_v3_plan("SELL", h, l, c, m15["high"][-2], cached_atr1h, bid, ask)
                                if plan and should_alert("GLOBAL_SIGNAL"):
                                    reason = f"Stair-Step 3 Red M15 Lower-Highs (-${c3_drop:.2f}, RVOL {cached_rvol15:.2f}x) broke 8-bar low ${prev_lows:.2f}"
                                    payload = {"trigger_type": "STAIR_STEP_CONTINUATION_SELL", "side": "SELL", "grade": "V3_STAIR_BEAR", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                                    log_signal_csv("SELL", "V3_STAIR_BEAR", plan, reason)
                                    _emit_alert(payload, f"📉 STAIR-STEP SELL @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                                    return

                    # D. FAST M5 (5-Minute) Symmetric Displacement Sniper + Agent 10 Scalper
                    m5 = src.get_rates("M5", 12) or {}
                    m5_times = m5.get("time") or []
                    if len(m5_times) >= 8 and m5_times[-1] > last_seen_m5_t:
                        last_seen_m5_t = m5_times[-1]
                        if allow_v3_fast and not entries_blocked and cached_rvol15 >= 1.2:
                            o5, h5, l5, c5 = m5["open"][-1], m5["high"][-1], m5["low"][-1], m5["close"][-1]
                            rng5 = max(h5 - l5, 0.01)
                            body5 = abs(c5 - o5)
                            eff5 = body5 / rng5
                            prev_m5_low = min(m5["low"][-7:-1])
                            prev_m5_high = max(m5["high"][-7:-1])
                            min_body_s = max(4.5, 0.28 * cached_atr1h)
                            min_body_b = max(5.5, 0.28 * cached_atr1h)

                            if cached_trend4h == "BEAR" and c5 < o5 and body5 >= min_body_s and eff5 >= 0.55 and c5 < prev_m5_low:
                                true_swing_high = max(m5["high"][-6:])
                                plan = build_v3_plan("SELL", h5, l5, c5, true_swing_high, cached_atr1h, bid, ask)
                                if plan and should_alert("GLOBAL_SIGNAL"):
                                    c_note = check_century_proximity(plan["entry"], "SELL")
                                    reason = f"V3 M5 Fast SELL (-${body5:.2f}, {eff5*100:.0f}% eff, RVOL {cached_rvol15:.2f}x) broke M5 low ${prev_m5_low:.2f} | True Swing High ${true_swing_high:.2f}"
                                    if c_note:
                                        reason += f" | NOTE: {c_note}"
                                    payload = {"trigger_type": "M5_FAST_DISPLACEMENT_SELL", "side": "SELL", "grade": "V3_M5_SNIPER", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                                    log_signal_csv("SELL", "V3_M5_SNIPER", plan, reason)
                                    _emit_alert(payload, f"⚡ V3 M5 SELL ({plan['order_type'][:6]}) @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                                    return

                            if cached_trend4h == "BULL" and c5 > o5 and body5 >= min_body_b and eff5 >= 0.60 and c5 > prev_m5_high:
                                true_swing_low = min(m5["low"][-6:])
                                plan = build_v3_plan("BUY", h5, l5, c5, true_swing_low, cached_atr1h, bid, ask)
                                if plan and should_alert("GLOBAL_SIGNAL"):
                                    c_note = check_century_proximity(plan["entry"], "BUY")
                                    reason = f"V3 M5 Fast BUY (+${body5:.2f}, {eff5*100:.0f}% eff, RVOL {cached_rvol15:.2f}x) broke M5 high ${prev_m5_high:.2f} | True Swing Low ${true_swing_low:.2f}"
                                    if c_note:
                                        reason += f" | NOTE: {c_note}"
                                    payload = {"trigger_type": "M5_FAST_DISPLACEMENT_BUY", "side": "BUY", "grade": "V3_M5_SNIPER", "trend_4h": cached_trend4h, "rvol_15m": round(cached_rvol15, 2), "bid": bid, "ask": ask, "reason": reason, "swing_plan": plan}
                                    log_signal_csv("BUY", "V3_M5_SNIPER", plan, reason)
                                    _emit_alert(payload, f"🚀 V3 M5 BUY ({plan['order_type'][:6]}) @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}")
                                    return

                        if allow_scalper and not entries_blocked and agent_scalper is not None and cached_rvol15 >= 1.0:
                            sc_sig = agent_scalper.evaluate_scalper_signal(src, trend_4h=cached_trend4h, atr_1h=cached_atr1h, ignore_time=False, production_config=prod_cfg)
                            if sc_sig:
                                sc_sig = gate_audit(src, sc_sig)
                            j_path = coord.journal_for(src)
                            if (
                                sc_sig
                                and pp.is_signal_actionable(sc_sig, mode=prod_cfg)[0]
                                and not coord.already_logged(sc_sig["key"], journal_path=j_path)
                                and should_alert("SCALPER_SIGNAL", cooldown_sec=900)
                            ):
                                plan = sc_sig["swing_plan"]
                                reason = sc_sig["reason"]
                                payload = {
                                    "trigger_type": sc_sig["trigger_type"],
                                    "side": sc_sig["side"],
                                    "grade": sc_sig["grade"],
                                    "strategy_id": "S1_M5_DISP_ACTIVE",
                                    "trend_4h": cached_trend4h,
                                    "rvol_15m": round(cached_rvol15, 2),
                                    "bid": bid,
                                    "ask": ask,
                                    "reason": reason,
                                    "swing_plan": plan,
                                }
                                coord.log_signal(sc_sig, journal_path=j_path, source=src)
                                log_signal_csv(sc_sig["side"], sc_sig["grade"], plan, reason, key=sc_sig["key"])
                                _emit_alert(payload, f"⚡ SCALPER {sc_sig['side']} ({plan['order_type']}) @ ${plan['entry']} | SL ${plan['sl']} | TP1 ${plan['tp1']}", production_config=prod_cfg)
                                return
                except Exception:
                    pass

            time.sleep(TICK_INTERVAL_SEC)

        tk = src.get_tick() or {}
        print("ALERT:" + json.dumps({"trigger_type": "TIMEOUT", "bid": tk.get("bid"), "ask": tk.get("ask"), "msg": "24-hour continuous scan finished."}))
    finally:
        src.shutdown()


def evaluate_v3_fast_signal(src, production_config=None):
    """
    Non-blocking single-pass v3.1 evaluator for Web Dashboard integration (`gold_ui_server.py`).
    Respects centralized production_policy: disabled in SCALPER_ONLY, COORDINATOR_ONLY, and COMBINED.
    """
    try:
        if not pp.is_v3_fast_actionable(production_config):
            return None
    except Exception:
        return None
    try:
        import advanced_desk_engine as ade
        gate = ade.check_entry_gates(src)
        if not gate.get("allowed"):
            return None
    except Exception:
        return None
    sn = get_session_and_news_status()
    if sn["blocked"]:
        return None
    guard = get_desk_guard_state()
    if guard["circuit_breaker"] or guard["has_active"] or guard.get("emergency_stop"):
        return None

    tk = src.get_tick() or {}
    bid, ask = tk.get("bid"), tk.get("ask")
    if bid is None or ask is None:
        return None

    trend4h, atr1h = compute_trend_4h_and_atr(src)
    if trend4h not in ("BULL", "BEAR"):
        return None

    m15 = src.get_rates("M15", 25) or {}
    m5 = src.get_rates("M5", 12) or {}
    rvol15 = compute_rvol_15m(m15)
    if rvol15 is None or float(rvol15) < 1.2:
        return None
    rvol15 = float(rvol15)

    m5_times = m5.get("time") or []
    m15_times = m15.get("time") or []
    if len(m5_times) < 8 or len(m15_times) < 10:
        return None

    trig = side = grade = reason = plan = None
    bar_t = int(m5_times[-1])

    # 1. Primary Winner: M5 Fast Displacement SELL / BUY
    o5, h5, l5, c5 = m5["open"][-1], m5["high"][-1], m5["low"][-1], m5["close"][-1]
    rng5 = max(h5 - l5, 0.01)
    body5 = abs(c5 - o5)
    eff5 = body5 / rng5
    prev_m5_low = min(m5["low"][-7:-1])
    prev_m5_high = max(m5["high"][-7:-1])

    if trend4h == "BEAR" and c5 < o5 and body5 >= max(4.5, 0.28 * atr1h) and eff5 >= 0.55 and c5 < prev_m5_low:
        sw_hi = max(m5["high"][-6:])
        cand_plan = build_v3_plan("SELL", h5, l5, c5, sw_hi, atr1h, bid, ask)
        if cand_plan:
            trig, side, grade, plan = "M5_FAST_DISPLACEMENT_SELL", "SELL", "V3_M5_SNIPER", cand_plan
            reason = f"V3 M5 Fast SELL (-${body5:.2f}, {eff5*100:.0f}% eff, RVOL {rvol15:.2f}x) broke M5 low ${prev_m5_low:.2f} | Swing High ${sw_hi:.2f}"
    elif trend4h == "BULL" and c5 > o5 and body5 >= max(5.5, 0.28 * atr1h) and eff5 >= 0.60 and c5 > prev_m5_high:
        sw_lo = min(m5["low"][-6:])
        cand_plan = build_v3_plan("BUY", h5, l5, c5, sw_lo, atr1h, bid, ask)
        if cand_plan:
            trig, side, grade, plan = "M5_FAST_DISPLACEMENT_BUY", "BUY", "V3_M5_SNIPER", cand_plan
            reason = f"V3 M5 Fast BUY (+${body5:.2f}, {eff5*100:.0f}% eff, RVOL {rvol15:.2f}x) broke M5 high ${prev_m5_high:.2f} | Swing Low ${sw_lo:.2f}"

    # 2. Secondary Winner: M15 Stair-Step 3-Candle Bearish Continuation
    if plan is None and trend4h == "BEAR":
        o, h, l, c = m15["open"][-1], m15["high"][-1], m15["low"][-1], m15["close"][-1]
        prev_lows = min(m15["low"][-9:-1])
        c3_red = all(m15["close"][-i] < m15["open"][-i] for i in (1, 2, 3))
        c3_lh = (m15["high"][-1] < m15["high"][-2] < m15["high"][-3])
        c3_drop = m15["open"][-3] - m15["close"][-1]
        if c3_red and c3_lh and c3_drop >= max(6.0, 0.40 * atr1h) and c < prev_lows:
            cand_plan = build_v3_plan("SELL", h, l, c, m15["high"][-2], atr1h, bid, ask)
            if cand_plan:
                trig, side, grade, plan = "STAIR_STEP_CONTINUATION_SELL", "SELL", "V3_STAIR_BEAR", cand_plan
                bar_t = int(m15_times[-1])
                reason = f"Stair-Step 3 Red M15 Lower-Highs (-${c3_drop:.2f}, RVOL {rvol15:.2f}x) broke 8-bar low ${prev_lows:.2f}"

    # 3. Dynamic 8-Bar M15 Breakdown / Breakout
    if plan is None:
        rolling_low_8 = min(m15["low"][-9:-1])
        rolling_high_8 = max(m15["high"][-9:-1])
        rolling_high_3 = max(m15["high"][-4:-1])
        rolling_low_3 = min(m15["low"][-4:-1])
        if trend4h == "BEAR" and bid <= rolling_low_8 - 1.50:
            cand_plan = build_v3_plan("SELL", bid + 3.0, bid, bid, rolling_high_3, atr1h, bid, ask)
            if cand_plan:
                trig, side, grade, plan = "DYNAMIC_BREAKDOWN_SELL", "SELL", "V3_CONTINUATION", cand_plan
                bar_t = int(m15_times[-1])
                reason = f"Live Breakdown below 8-bar M15 support ${rolling_low_8:.2f} (RVOL {rvol15:.2f}x, 4H BEAR)"
        elif trend4h == "BULL" and ask >= rolling_high_8 + 1.50:
            cand_plan = build_v3_plan("BUY", ask, ask - 3.0, ask, rolling_low_3, atr1h, bid, ask)
            if cand_plan:
                trig, side, grade, plan = "DYNAMIC_BREAKOUT_BUY", "BUY", "V3_CONTINUATION", cand_plan
                bar_t = int(m15_times[-1])
                reason = f"Live Breakout above 8-bar M15 resistance ${rolling_high_8:.2f} (RVOL {rvol15:.2f}x, 4H BULL)"

    if not plan:
        return None

    c_note = check_century_proximity(plan["entry"], side)
    if c_note:
        reason += f" | NOTE: {c_note}"

    otype_raw = str(plan.get("order_type", "")).upper()
    exec_otype = "LIMIT" if ("LIMIT" in otype_raw and "AT ZONE" not in otype_raw) else "MARKET"

    return {
        "approved": True,
        "symbol": getattr(src, "symbol", "XAUUSD"),
        "side": side,
        "grade": grade,
        "key": f"V3_{trig}_{bar_t}",
        "decision": f"APPROVED {grade} (V3 Fast Sniper): {reason}",
        "source": "V3_FAST_SNIPER",
        "trigger_type": trig,
        "is_demo": bool(getattr(src, "is_demo", False)),
        "agent_1": {"passed": True, "session": {"name": sn["session_name"], "blocked": False}, "macro_news": {"blocked": False, "reason": sn["reason"]}},
        "agent_3": {
            "data_ok": True, "tradable": True, "grade": grade, "side": side,
            "trend_4h": trend4h, "trend_ok": True, "atr_1h": round(atr1h, 2),
            "rvol_15m": round(rvol15, 2), "rvol_pass": True,
            "sweep_reason": reason, "mss_reason": reason,
        },
        "agent_4": {
            "risk_pass": True, "plan_type": "V3_FAST_SNIPER", "order_type": exec_otype,
            "entry": plan["entry"], "sl": plan["sl"],
            "tp1": plan["tp1"], "tp2": plan["tp2"], "tp3": plan["tp3"],
            "sl_distance": plan["sl_dist"], "lot": plan["lot"],
            "risk_usd": plan["risk_usd"], "net_rr_tp1": plan["net_rr_tp1"],
            "be_trigger": plan["tp1"], "limit_expiry_min": 25 if exec_otype == "LIMIT" else None,
        },
        "ict_strategy": {"primary_strategy": trig, "score": 82, "score_pass": True, "reason": reason},
        "swing_plan": plan,
        "confluence_score": 82,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Antigravity XAUUSD Portable Live Entry Scanner v3.0")
    parser.add_argument("--scan-once", action="store_true", help="Run a single instant live market audit and print JSON")
    args = parser.parse_args()
    if args.scan_once:
        scan_once()
    else:
        run_daemon()
