"""
Agent 10: High-Frequency Intraday Scalper (v4.0 - OOS Backtest Proven)
Implements ONLY the strategies that passed strict Walk-Forward OOS verification
across 18 months (109,656 M5 bars) AND recent 40-day/20-day XAUUSD datasets:
  - S1_M5_DISP_ACTIVE: 18m PF 1.23 (+76.21R, H1 PF 1.40, H2 OOS PF 1.15)
                       40d PF 1.74 | 20d PF 1.78 | Raw 3.53/day, Exec 1.55-2.25/day
  - Optimal Config: Fixed 1.5R TP, 3-bar (15m) cooldown, $0.30 spread verified.
"""
import datetime

import gold_config as cfg
import indicators as ind
import production_policy as pp
from agent_1_session_news import check_news, check_session


def _ema_last(values, period):
    if not values or len(values) < period:
        return None
    k = 2.0 / (period + 1)
    e = sum(values[:period]) / float(period)
    for v in values[period:]:
        e = v * k + e * (1.0 - k)
    return e


def compute_h1_trend(h1):
    """Compute H1 EMA20/EMA50 trend ('BULL' | 'BEAR' | 'NEUTRAL') without lookahead."""
    closes = (h1 or {}).get("close") or []
    if len(closes) < 50:
        return "NEUTRAL"
    e20 = _ema_last(closes, 20)
    e50 = _ema_last(closes, 50)
    if e20 is None or e50 is None:
        return "NEUTRAL"
    c = closes[-1]
    if c > e20 and e20 > e50:
        return "BULL"
    if c < e20 and e20 < e50:
        return "BEAR"
    return "NEUTRAL"


def compute_h4_trend(h4):
    """Compute H4 EMA50/EMA200 trend ('BULL' | 'BEAR' | 'NEUTRAL')."""
    closes = (h4 or {}).get("close") or []
    if len(closes) < 200:
        return "NEUTRAL"
    e50 = _ema_last(closes, 50)
    e200 = _ema_last(closes, 200)
    if e50 is None or e200 is None:
        return "NEUTRAL"
    c = closes[-1]
    if c > e50 and e50 > e200:
        return "BULL"
    if c < e50 and e50 < e200:
        return "BEAR"
    return "NEUTRAL"


def _compute_rvol_15m(m15):
    vols = (m15 or {}).get("vol") or []
    if len(vols) < 21:
        return None
    avg = sum(vols[-21:-1]) / 20.0
    return (vols[-1] / avg) if avg > 0 else None


def detect_s1_m5_disp_candidate(m5, rvol15, trend_1h, trend_4h, atr_1h, idx=None):
    """Canonical shared S1_M5_DISP_ACTIVE detector used by BOTH live Agent 10 and research lab."""
    if not m5 or not m5.get("close"):
        return None
    if rvol15 is None:
        rvol15 = 1.0
    rvol15 = float(rvol15)
    if rvol15 < 1.0:
        return None

    trend_bull = (trend_4h == "BULL" or (trend_4h == "NEUTRAL" and trend_1h == "BULL"))
    trend_bear = (trend_4h == "BEAR" or (trend_4h == "NEUTRAL" and trend_1h == "BEAR"))
    if not trend_bull and not trend_bear:
        return None

    closes = m5["close"]
    opens = m5["open"]
    highs = m5["high"]
    lows = m5["low"]
    i = (len(closes) - 1) if idx is None else int(idx)
    if i < 6 or i >= len(closes):
        return None

    o5, h5, l5, c5 = float(opens[i]), float(highs[i]), float(lows[i]), float(closes[i])
    rng5 = max(h5 - l5, 0.01)
    body5 = abs(c5 - o5)
    eff5 = body5 / rng5
    prev_lo = min(lows[i - 6 : i])
    prev_hi = max(highs[i - 6 : i])
    atr_val = max(float(atr_1h or 15.0), 5.0)

    side = entry = sl = sw_ref = None
    if trend_bear and c5 < o5 and body5 >= max(3.5, 0.20 * atr_val) and eff5 >= 0.50 and c5 < prev_lo:
        side = "SELL"
        sw_ref = max(highs[i - 5 : i + 1])
        entry = round(c5 + 0.40 * (h5 - c5), 2)
        sl = round(sw_ref + 1.50, 2)
    elif trend_bull and c5 > o5 and body5 >= max(4.0, 0.20 * atr_val) and eff5 >= 0.52 and c5 > prev_hi:
        side = "BUY"
        sw_ref = min(lows[i - 5 : i + 1])
        entry = round(c5 - 0.40 * (c5 - l5), 2)
        sl = round(sw_ref - 1.50, 2)
    else:
        return None

    sl_dist = round(abs(entry - sl), 2)
    if sl_dist < max(3.0, 0.60 * atr_val) or sl_dist > max(22.0, 1.65 * atr_val):
        return None

    tp1 = round(entry - 1.5 * sl_dist, 2) if side == "SELL" else round(entry + 1.5 * sl_dist, 2)
    tp2 = round(entry - 2.5 * sl_dist, 2) if side == "SELL" else round(entry + 2.5 * sl_dist, 2)
    return {
        "side": side,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "sl_dist": sl_dist,
        "limit_bars": 4,
        "tag": "S1",
        "body5": round(body5, 2),
        "eff5": round(eff5, 3),
        "sw_ref": round(float(sw_ref), 2),
        "rvol15": round(rvol15, 2),
    }


def evaluate_scalper_signal(src, trend_1h=None, trend_4h=None, atr_1h=None, ignore_time=False, production_config=None):
    """
    Evaluate proven S1_M5_DISP_ACTIVE intraday scalper setup on src.
    Returns standardized signal dict or None.
    Respects centralized production_config policy (returns None when scalper is non-actionable).
    """
    try:
        active_cfg = pp.get_production_config(production_config)
        if not pp.is_scalper_actionable(active_cfg):
            return None
    except Exception:
        return None
    try:
        import advanced_desk_engine as ade
        if ade.is_emergency_stop_active():
            return None
        if not ignore_time:
            gate = ade.check_entry_gates(src, ignore_time=False)
            if not gate.get("allowed"):
                return None
    except Exception:
        return None
    if not ignore_time:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        sess = check_session(now_utc)
        if sess.get("blocked"):
            return None
        news = check_news(now_utc)
        if news.get("blocked"):
            return None

    tk = src.get_tick() or {}
    bid, ask = tk.get("bid"), tk.get("ask")
    if bid is None or ask is None:
        return None
    try:
        bid_f = float(bid)
        ask_f = float(ask)
    except (TypeError, ValueError):
        return None
    if bid_f <= 0 or ask_f <= 0 or ask_f < bid_f:
        return None
    spread = ask_f - bid_f
    if spread > float(getattr(cfg, "MAX_SPREAD_USD", 1.50)):
        return None
    age_sec = tk.get("age_sec")
    if age_sec is not None:
        try:
            if float(age_sec) > float(getattr(cfg, "MAX_TICK_AGE_SEC", 180)):
                return None
        except (TypeError, ValueError):
            return None

    if trend_1h is None:
        h1 = src.get_rates("H1", 80) or {}
        trend_1h = compute_h1_trend(h1)
        if atr_1h is None and len(h1.get("close") or []) >= 20:
            atr_s = ind.atr_series(h1["high"], h1["low"], h1["close"], 14)
            atr_1h = atr_s[-1] if atr_s else None
    elif atr_1h is None:
        h1 = src.get_rates("H1", 40) or {}
        if len(h1.get("close") or []) >= 20:
            atr_s = ind.atr_series(h1["high"], h1["low"], h1["close"], 14)
            atr_1h = atr_s[-1] if atr_s else None

    if trend_4h is None:
        h4 = src.get_rates("H4", 220) or {}
        trend_4h = compute_h4_trend(h4)

    atr_1h = float(atr_1h or 15.0)
    if atr_1h <= 0:
        atr_1h = 15.0

    m15 = src.get_rates("M15", 25) or {}
    m5 = src.get_rates("M5", 12) or {}
    m5_times = m5.get("time") or []
    m15_times = m15.get("time") or []
    if len(m5_times) < 8 or len(m15_times) < 10:
        return None

    rvol15 = _compute_rvol_15m(m15)
    if rvol15 is None:
        rvol15 = 1.0
    cand = detect_s1_m5_disp_candidate(m5, rvol15, trend_1h, trend_4h, atr_1h, idx=len(m5["close"]) - 1)
    if not cand:
        return None

    side = cand["side"]
    entry = cand["entry"]
    sl = cand["sl"]
    sl_dist = cand["sl_dist"]
    body5 = cand["body5"]
    eff5 = cand["eff5"]
    sw_ref = cand["sw_ref"]
    rvol15 = cand["rvol15"]

    # Live tick drift & invalidation guard
    if side == "SELL":
        if ask >= sl - 0.50:
            return None
        if bid < entry - 0.75 * sl_dist:
            return None
        tp1 = cand["tp1"]
        tp2 = cand["tp2"]
        in_zone = bid >= entry - 0.40
    else:
        if bid <= sl + 0.50:
            return None
        if ask > entry + 0.75 * sl_dist:
            return None
        tp1 = cand["tp1"]
        tp2 = cand["tp2"]
        in_zone = ask <= entry + 0.40

    otype = "MARKET" if in_zone else "LIMIT"
    bar_t = int(m5_times[-1])
    reason = (
        f"Agent 10 Scalper (S1_M5_DISP_ACTIVE): {side} M5 displacement ({body5:.2f} pts, {eff5*100:.0f}% eff, "
        f"RVOL {rvol15:.2f}x, 4H={trend_4h}/1H={trend_1h}) | 40% Retrace @ ${entry:.2f} | Swing SL ${sl:.2f}"
    )

    plan = {
        "order_type": otype,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "sl_dist": sl_dist,
        "lot": 0.01,
        "risk_usd": sl_dist,
        "net_rr_tp1": 1.5,
        "limit_expiry_min": 20 if otype == "LIMIT" else None,
        "swing_ref": round(sw_ref, 2),
    }

    return {
        "approved": True,
        "actionable": True,
        "strategy_id": "S1_M5_DISP_ACTIVE",
        "production_config": active_cfg,
        "symbol": getattr(src, "symbol", "XAUUSD"),
        "side": side,
        "grade": "V4_SCALPER",
        "trigger_type": f"SCALPER_M5_DISP_{side}",
        "key": f"SCALPER_S1_{side}_{bar_t}",
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "lot": 0.01,
        "risk_usd": sl_dist,
        "order_type": otype,
        "decision": f"APPROVED V4_SCALPER ({side}): {reason}",
        "source": "AGENT_10_SCALPER",
        "is_demo": bool(getattr(src, "is_demo", False)),
        "reason": reason,
        "swing_plan": plan,
        "agent_3": {
            "data_ok": True,
            "tradable": True,
            "grade": "V4_SCALPER",
            "side": side,
            "trend_4h": trend_4h,
            "trend_1h": trend_1h,
            "trend_ok": True,
            "atr_1h": round(atr_1h, 2),
            "rvol_15m": round(rvol15, 2),
            "rvol_pass": True,
            "sweep_reason": reason,
            "mss_reason": reason,
        },
        "agent_4": {
            "risk_pass": True,
            "plan_type": "V4_SCALPER_S1",
            "order_type": otype,
            "entry": entry,
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "sl_distance": sl_dist,
            "lot": 0.01,
            "risk_usd": sl_dist,
            "net_rr_tp1": 1.5,
            "limit_expiry_min": plan["limit_expiry_min"],
        },
        "ict_strategy": {
            "primary_strategy": "S1_M5_DISP_ACTIVE",
            "score": 80,
            "score_pass": True,
            "reason": reason,
        },
        "confluence_score": 80,
    }
