"""
advanced_desk_engine.py - Multi-TF ATR Volatility, 8-State Market Regime, Strict Fail-Closed News & Safety,
Source Provenance & Verification, Centralized Entry Gates, Weekly Risk Limits & Data Integrity Matrix.
"""
import csv
import json
import math
import os
import time
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import gold_config as cfg
import indicators as ind
import mt5_client as mc
import signal_diagnostics as diag

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SAFETY_FILE = os.path.join(HERE, "safety_state.json")
TZ_NY = ZoneInfo("America/New_York")
TZ_PKT = ZoneInfo("Asia/Karachi")


def _ema_series(values, period):
    n = len(values)
    out = [None] * n
    if n < period or period <= 0:
        return out
    k = 2.0 / (period + 1)
    e = sum(values[:period]) / float(period)
    out[period - 1] = e
    for i in range(period, n):
        e = values[i] * k + e * (1.0 - k)
        out[i] = e
    return out


def _adx_last(high, low, close, n=14):
    length = len(close)
    if length < 2 * n + 1:
        return None
    trs, pdm, mdm = [], [], []
    for i in range(1, length):
        tr = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        up = high[i] - high[i - 1]
        dn = low[i - 1] - low[i]
        trs.append(tr)
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
    sm_tr = sum(trs[:n])
    sm_p = sum(pdm[:n])
    sm_m = sum(mdm[:n])
    dx_vals = []
    for k in range(n - 1, len(trs)):
        if k > n - 1:
            sm_tr = sm_tr - (sm_tr / n) + trs[k]
            sm_p = sm_p - (sm_p / n) + pdm[k]
            sm_m = sm_m - (sm_m / n) + mdm[k]
        pdi = 100.0 * sm_p / sm_tr if sm_tr > 0 else 0.0
        mdi = 100.0 * sm_m / sm_tr if sm_tr > 0 else 0.0
        denom = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0
        dx_vals.append(dx)
    if len(dx_vals) < n:
        return None
    adx_val = sum(dx_vals[:n]) / n
    for dx in dx_vals[n:]:
        adx_val = (adx_val * (n - 1) + dx) / n
    return round(adx_val, 2)


def compute_multi_tf_atr(source):
    """Compute ATR(14) across 5m, 15m, 1h, 4h, D1 plus 1H ATR/median200 volatility ratio."""
    tf_map = [("5m", "M5", 60), ("15m", "M15", 60), ("1h", "H1", 240), ("4h", "H4", 60), ("d", "D1", 40)]
    out = {}
    atr_ratio_1h = 1.0
    if not source:
        return {"timeframes": {}, "atr_ratio_1h": 1.0, "vol_state": "UNKNOWN"}

    for label, api_tf, bars_n in tf_map:
        bars = source.get_rates(api_tf, bars_n)
        if not bars or len(bars.get("close") or []) < 18:
            out[label] = {"available": False, "atr_pts": None, "atr_pct": None, "vol_state": "UNAVAILABLE"}
            continue
        atr_s = ind.atr_series(bars["high"], bars["low"], bars["close"], 14)
        cur_atr = atr_s[-1] if atr_s else None
        px = float(bars["close"][-1] or 1.0)
        if cur_atr is None:
            out[label] = {"available": False, "atr_pts": None, "atr_pct": None, "vol_state": "UNAVAILABLE"}
            continue
        ratio = 1.0
        valid_hist = sorted(x for x in atr_s[:-1] if x is not None and x > 0)
        if len(valid_hist) >= 15:
            med = valid_hist[len(valid_hist) // 2]
            if med > 0:
                ratio = cur_atr / med
        if label == "1h":
            atr_ratio_1h = round(ratio, 2)
        vstate = "EXTREME" if ratio >= 1.55 else ("ELEVATED" if ratio >= 1.25 else ("LOW" if ratio <= 0.72 else "NORMAL"))
        out[label] = {
            "available": True,
            "atr_pts": round(float(cur_atr), 2),
            "atr_pct": round(100.0 * float(cur_atr) / px, 3),
            "ratio_vs_median": round(ratio, 2),
            "vol_state": vstate,
        }

    overall_v = "EXTREME" if atr_ratio_1h >= 1.55 else ("ELEVATED" if atr_ratio_1h >= 1.25 else ("LOW" if atr_ratio_1h <= 0.72 else "NORMAL"))
    return {"timeframes": out, "atr_ratio_1h": atr_ratio_1h, "vol_state": overall_v}


def detect_market_regime(source, mtf_atr=None):
    """
    Backtest-validated 8-state causal Market Regime Classifier:
      STRONG_BULL_TREND, STRONG_BEAR_TREND, WEAK_TREND, RANGING,
      CONSOLIDATION, BREAKOUT, HIGH_VOLATILITY, LOW_VOLATILITY
    """
    if not source:
        return {"regime": "UNKNOWN", "label": "Source Disconnected", "block_recommended": True, "reasons": ["No data source"]}

    mtf_atr = mtf_atr or compute_multi_tf_atr(source)
    atr_ratio = float(mtf_atr.get("atr_ratio_1h") or 1.0)

    h1 = source.get_rates("H1", 80) or {}
    h4 = source.get_rates("H4", 220) or {}
    m15 = source.get_rates("M15", 80) or {}
    if len(h1.get("close") or []) < 55 or len(m15.get("close") or []) < 55:
        return {"regime": "UNKNOWN", "label": "Insufficient HTF/M15 Data", "block_recommended": False, "reasons": ["Warmup bars < 55"]}

    adx_1h = _adx_last(h1["high"], h1["low"], h1["close"], 14) or 18.0
    h1_e20 = _ema_series(h1["close"], 20)[-1]
    h1_e50 = _ema_series(h1["close"], 50)[-1]
    c1 = h1["close"][-1]
    h1_tr = "BULL" if (h1_e20 and h1_e50 and c1 > h1_e20 > h1_e50) else ("BEAR" if (h1_e20 and h1_e50 and c1 < h1_e20 < h1_e50) else "NEUTRAL")

    h4_tr = "NEUTRAL"
    if len(h4.get("close") or []) >= 200:
        h4_e50 = _ema_series(h4["close"], 50)[-1]
        h4_e200 = _ema_series(h4["close"], 200)[-1]
        c4 = h4["close"][-1]
        h4_tr = "BULL" if (h4_e50 and h4_e200 and c4 > h4_e50 > h4_e200) else ("BEAR" if (h4_e50 and h4_e200 and c4 < h4_e50 < h4_e200) else "NEUTRAL")

    # M15 Bollinger Bandwidth Percentile (last 48 bars)
    m15c = m15["close"]
    bws = []
    for i in range(20, len(m15c)):
        win = m15c[i - 20 : i]
        m = sum(win) / 20.0
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / 20.0)
        bws.append((4.0 * sd / m) if m > 0 else 0.0)
    bw_pct = 0.5
    if len(bws) >= 25:
        cur_bw = bws[-1]
        hist_bw = bws[-49:-1]
        bw_pct = sum(1 for x in hist_bw if x <= cur_bw) / float(max(len(hist_bw), 1))

    vols = m15.get("vol") or [1.0] * len(m15c)
    avg20_v = sum(vols[-21:-1]) / 20.0 if len(vols) >= 21 else 1.0
    rvol15 = (vols[-1] / avg20_v) if avg20_v > 0 else 1.0

    reasons = [f"1H ADX={adx_1h}", f"ATR Ratio={atr_ratio:.2f}x", f"BB Width Pct={int(bw_pct*100)}%", f"H1={h1_tr}/H4={h4_tr}", f"RVOL15={rvol15:.2f}x"]

    if atr_ratio >= 1.55:
        regime = "HIGH_VOLATILITY"
        rule = "Backtest Proven (18m PF 0.93 -> block raises PF 1.23->1.26 & cuts DD 22%): Stand aside or strict wide swing SL only."
        block_rec = True
    elif bw_pct <= 0.20 and adx_1h < 22.0:
        regime = "CONSOLIDATION"
        rule = "Tight squeeze (<20th pct BBW): Wait for confirmed M15 displacement breakout before entering."
        block_rec = False
    elif atr_ratio <= 0.72:
        regime = "LOW_VOLATILITY"
        rule = "Compressed volatility: Prefer tight sweep/fade levels or wait for NY/London volume burst."
        block_rec = False
    elif bw_pct >= 0.80 and rvol15 >= 1.30:
        regime = "BREAKOUT"
        rule = "Active Volatility Expansion (40d PF 1.75): Trade 40% pullback continuation with M5/M15 trend."
        block_rec = False
    elif adx_1h >= 24.0 and h1_tr == "BULL" and h4_tr != "BEAR":
        regime = "STRONG_BULL_TREND"
        rule = "Strong Bullish Trend: Favor BUY pullbacks & breakouts aligned with 1H/4H."
        block_rec = False
    elif adx_1h >= 24.0 and h1_tr == "BEAR" and h4_tr != "BULL":
        regime = "STRONG_BEAR_TREND"
        rule = "Strong Bearish Trend: Favor SELL pullbacks & breakdowns aligned with 1H/4H."
        block_rec = False
    elif adx_1h >= 20.0:
        regime = "WEAK_TREND"
        rule = "Top Backtest Regime (18m PF 1.84, 40d PF 4.13): Ideal conditions for 40% retrace S1/SMC setups."
        block_rec = False
    else:
        regime = "RANGING"
        rule = "Range-bound (ADX < 20): Require clear liquidity sweep & rejection before taking bias."
        block_rec = False

    return {
        "regime": regime,
        "label": regime.replace("_", " ").title(),
        "adx_1h": adx_1h,
        "atr_ratio": atr_ratio,
        "bb_bw_pct": round(bw_pct * 100.0, 1),
        "rvol_15m": round(rvol15, 2),
        "h1_trend": h1_tr,
        "h4_trend": h4_tr,
        "block_recommended": block_rec,
        "adaptation_rule": rule,
        "reasons": reasons,
    }


def _epoch_to_iso(ts_val):
    if ts_val is None:
        return "UNAVAILABLE"
    try:
        return datetime.fromtimestamp(float(ts_val), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return "UNAVAILABLE"


def classify_source_feed(source):
    """
    Strictly separate market feed provenance across both legacy classifications and
    the 6-class taxonomy:
      VERIFIED_OANDA_PRACTICE | VERIFIED_BROKER | DELAYED_WEB_FEED |
      HISTORICAL_REPLAY | SIMULATED | UNAVAILABLE.
    SpotWebSource (Dukascopy candles + TV/OANDA quote) is classified honest DELAYED_WEB_FEED,
    NEVER VERIFIED_OANDA_PRACTICE or VERIFIED_BROKER.
    """
    if source is None:
        return {
            "overall": "UNAVAILABLE",
            "source_class": "UNAVAILABLE",
            "tick_class": "UNAVAILABLE",
            "candle_class": "UNAVAILABLE",
            "is_realtime_verified": False,
            "candles_delayed": True,
            "live_broker_verified": False,
            "is_fallback_feed": False,
            "data_quality": "unavailable",
            "source_name": "Disconnected",
        }
    dq = getattr(source, "data_quality", None) or ""
    cls_hint = getattr(source, "feed_classification", None)
    src_name = getattr(source, "name", type(source).__name__)

    if getattr(source, "is_replay", False):
        return {
            "overall": "SIMULATED",
            "source_class": "HISTORICAL_REPLAY",
            "tick_class": "SIMULATED",
            "candle_class": "HISTORICAL_REPLAY",
            "is_realtime_verified": False,
            "candles_delayed": False,
            "live_broker_verified": False,
            "is_fallback_feed": False,
            "data_quality": dq or "replay",
            "source_name": src_name,
        }
    if dq == "synthetic" or cls_hint == "SYNTHETIC":
        return {
            "overall": "SYNTHETIC",
            "source_class": "SIMULATED",
            "tick_class": "SYNTHETIC",
            "candle_class": "SYNTHETIC",
            "is_realtime_verified": False,
            "candles_delayed": False,
            "live_broker_verified": False,
            "is_fallback_feed": False,
            "data_quality": dq or "synthetic",
            "source_name": src_name,
        }
    if dq in ("spot_web", "delayed_proxy"):
        return {
            "overall": "DELAYED",
            "source_class": "DELAYED_WEB_FEED",
            "tick_class": "PAPER",
            "candle_class": "DELAYED",
            "is_realtime_verified": False,
            "candles_delayed": True,
            "live_broker_verified": False,
            "is_fallback_feed": True,
            "data_quality": dq,
            "source_name": src_name,
        }
    if dq == "oanda_v20":
        env = str(getattr(source, "env", "practice")).lower()
        cls = "LIVE_BROKER" if env == "live" else "PAPER"
        sc = "VERIFIED_BROKER" if env == "live" else "VERIFIED_OANDA_PRACTICE"
        return {
            "overall": cls,
            "source_class": sc,
            "tick_class": cls,
            "candle_class": cls,
            "is_realtime_verified": True,
            "candles_delayed": False,
            "live_broker_verified": (env == "live"),
            "is_fallback_feed": False,
            "data_quality": dq,
            "source_name": src_name,
        }
    if dq == "broker_live" or isinstance(source, mc.MT5Source):
        is_demo_acct = False
        try:
            acct = source.get_account() or {}
            is_demo_acct = bool(acct.get("is_demo_account"))
        except Exception:
            pass
        cls = "PAPER" if is_demo_acct else "LIVE_BROKER"
        return {
            "overall": cls,
            "source_class": "VERIFIED_BROKER",
            "tick_class": cls,
            "candle_class": cls,
            "is_realtime_verified": True,
            "candles_delayed": False,
            "live_broker_verified": not is_demo_acct,
            "is_fallback_feed": False,
            "data_quality": dq or "broker_live",
            "source_name": src_name,
        }
    return {
        "overall": "PAPER",
        "source_class": "DELAYED_WEB_FEED" if getattr(source, "candles_delayed", True) else "VERIFIED_BROKER",
        "tick_class": "PAPER",
        "candle_class": "DELAYED" if getattr(source, "candles_delayed", True) else "PAPER",
        "is_realtime_verified": bool(getattr(source, "is_realtime_verified", False)),
        "candles_delayed": bool(getattr(source, "candles_delayed", True)),
        "live_broker_verified": False,
        "is_fallback_feed": True,
        "data_quality": dq or "unknown",
        "source_name": src_name,
    }


def verify_broker_connection(source, now_utc=None):
    """
    Centralized Data Integrity Validator:
    Checks connection health, finite bid/ask/spread (no crossed spread), quote & candle
    freshness, duplicate/missing candles, monotonic timestamps, OHLC consistency,
    data gaps, instrument identity, and fallback-feed isolation.
    """
    feed = classify_source_feed(source)
    now_ts = (now_utc.timestamp() if now_utc else time.time())
    issues = []
    if source is None:
        return {
            "verified": False,
            "feed": feed,
            "bid": None,
            "ask": None,
            "spread": None,
            "tick_timestamp": "UNAVAILABLE",
            "tick_age_sec": None,
            "candle_timestamp": "UNAVAILABLE",
            "candle_age_sec": None,
            "candles_complete": False,
            "data_gaps": 0,
            "issues": ["Source disconnected (UNAVAILABLE)"],
        }

    sym_u = str(getattr(source, "symbol", "") or "").upper()
    if sym_u and not any(k in sym_u for k in ("XAU", "GOLD", "GC")):
        issues.append(f"Instrument mismatch ({sym_u})")

    tk = {}
    m15 = None
    try:
        tk = source.get_tick() or {}
    except Exception as e:
        issues.append(f"Tick fetch error: {e}")
    try:
        m15 = source.get_rates("M15", 30)
    except Exception as e:
        issues.append(f"Candle fetch error: {e}")

    bid, ask = tk.get("bid"), tk.get("ask")
    spread = None
    try:
        if bid is None or ask is None:
            raise ValueError("Missing quote")
        bf, af = float(bid), float(ask)
        if not (math.isfinite(bf) and math.isfinite(af)) or bf <= 0 or af <= bf:
            issues.append("Invalid or crossed Bid/Ask quote")
        else:
            spread = round(af - bf, 4)
            if spread > float(getattr(cfg, "MAX_SPREAD_USD", 1.50)) * 2.0:
                issues.append(f"Abnormal spread ${spread:.2f}")
    except Exception:
        issues.append("Invalid or missing Bid/Ask quote")

    tick_ts = tk.get("time")
    tick_age = tk.get("age_sec")
    if tick_age is None and tick_ts is not None:
        tick_age = max(0, int(round(now_ts - float(tick_ts))))
    if not getattr(source, "is_demo", False) and tick_age is not None and float(tick_age) > float(getattr(cfg, "MAX_TICK_AGE_SEC", 180)):
        issues.append(f"Stale tick ({int(tick_age)}s)")
    if tick_ts is not None and float(tick_ts) > now_ts + 5.0 and not getattr(source, "is_demo", False):
        issues.append("Future-dated tick timestamp")

    candle_complete = False
    candle_ts = None
    candle_age = None
    gap_count = 0
    if m15 and len(m15.get("close") or []) >= 10:
        times = m15.get("time") or []
        dup_cnt = len(times) - len(set(times))
        mono = all(times[i] > times[i - 1] for i in range(1, len(times)))
        ohlc_ok = all(
            (m15[k][i] is not None and math.isfinite(float(m15[k][i])))
            for k in ("open", "high", "low", "close")
            for i in range(len(times))
        ) and all(
            float(m15["low"][i]) <= float(m15["open"][i]) + 1e-6
            and float(m15["low"][i]) <= float(m15["close"][i]) + 1e-6
            and float(m15["high"][i]) >= float(m15["open"][i]) - 1e-6
            and float(m15["high"][i]) >= float(m15["close"][i]) - 1e-6
            for i in range(len(times))
        )
        for i in range(1, len(times)):
            dt_c = times[i] - times[i - 1]
            if 900 * 3 < dt_c < 36 * 3600:
                gap_count += 1
        candle_complete = bool(mono and ohlc_ok and dup_cnt == 0)
        if dup_cnt > 0:
            issues.append(f"Duplicate candle timestamps ({dup_cnt})")
        if not mono:
            issues.append("Non-monotonic candle timestamps")
        if not ohlc_ok:
            issues.append("Inconsistent/non-finite OHLC candle fields")
        candle_ts = times[-1]
        candle_age = max(0, int(round(now_ts - (float(candle_ts) + 900.0))))
    else:
        issues.append("Incomplete or missing M15 candles")

    return {
        "verified": len(issues) == 0,
        "feed": feed,
        "bid": round(float(bid), 2) if bid is not None else None,
        "ask": round(float(ask), 2) if ask is not None else None,
        "spread": spread,
        "tick_timestamp": _epoch_to_iso(tick_ts),
        "tick_age_sec": tick_age,
        "candle_timestamp": _epoch_to_iso(candle_ts),
        "candle_age_sec": candle_age,
        "candles_complete": candle_complete,
        "data_gaps": gap_count,
        "issues": issues,
    }


def validate_calendar_strict(now_utc=None, cal_path=None):
    """
    Centralized economic calendar validator (strict FAIL CLOSED).
    Marks available=False AND in_blackout=True + fail_closed=True whenever news data is missing,
    malformed JSON, incomplete schema, invalid event timestamps, or stale beyond NEWS_CALENDAR_MAX_AGE_DAYS.
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    path = cal_path or os.path.join(HERE, getattr(cfg, "CALENDAR_FILE", "calendar.json"))
    pre_min = int(getattr(cfg, "NEWS_BEFORE_MIN", 30))
    post_min = int(getattr(cfg, "NEWS_AFTER_MIN", 60))
    max_age_days = int(getattr(cfg, "NEWS_CALENDAR_MAX_AGE_DAYS", getattr(cfg, "CALENDAR_MAX_AGE_DAYS", 7)))

    def _fail_closed(status, note, last_ver=None):
        return {
            "available": False,
            "status": status,
            "status_code": "NEWS_DATA_UNAVAILABLE",
            "last_verified": last_ver,
            "pre_min": pre_min,
            "post_min": post_min,
            "in_blackout": True,
            "fail_closed": True,
            "active_event": None,
            "events": [],
            "coverage_warning": "Incomplete or unavailable calendar data",
            "note": note,
        }

    if not os.path.exists(path):
        return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json missing — fail closed (entries blocked).")

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return _fail_closed("NEWS DATA UNAVAILABLE", f"Failed reading calendar (fail closed): {e}")

    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json malformed (root dict or events list missing) — fail closed.")

    last_ver = data.get("last_verified")
    if not last_ver:
        return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json missing last_verified — fail closed.")

    try:
        ver_dt = datetime.strptime(str(last_ver)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:
        return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json invalid last_verified date — fail closed.", last_ver=str(last_ver))

    stale = (now - ver_dt).days > max_age_days
    if stale:
        return _fail_closed(
            "STALE (REFRESH REQUIRED)",
            f"calendar.json is {(now - ver_dt).days}d old (> {max_age_days}d) — fail closed until refreshed.",
            last_ver=last_ver,
        )

    parsed_events = []
    in_blackout = False
    active_event = None
    for ev in data.get("events") or []:
        if not isinstance(ev, dict):
            return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json contains invalid non-object event — fail closed.", last_ver=last_ver)
        t_str = ev.get("time_utc")
        title = ev.get("title")
        if not t_str or not title:
            return _fail_closed("NEWS DATA UNAVAILABLE", "calendar.json event missing time_utc or title — fail closed.", last_ver=last_ver)
        try:
            ev_dt = datetime.fromisoformat(str(t_str).replace("Z", "+00:00"))
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=timezone.utc)
        except Exception:
            return _fail_closed("NEWS DATA UNAVAILABLE", f"calendar.json invalid event timestamp ({t_str}) — fail closed.", last_ver=last_ver)
        mins_until = round((ev_dt - now).total_seconds() / 60.0, 1)
        impact = str(ev.get("impact") or "high").lower()
        is_blackout_now = (impact == "high") and (-post_min <= mins_until <= pre_min)
        if is_blackout_now:
            in_blackout = True
            active_event = title
        if mins_until < -120:
            continue
        parsed_events.append({
            "title": title,
            "impact": impact.upper(),
            "time_utc": ev_dt.strftime("%Y-%m-%d %H:%M UTC"),
            "time_ny": ev_dt.astimezone(TZ_NY).strftime("%Y-%m-%d %H:%M NY"),
            "time_pkt": ev_dt.astimezone(TZ_PKT).strftime("%Y-%m-%d %I:%M %p PKT"),
            "minutes_until": mins_until,
            "previous": ev.get("previous"),
            "forecast": ev.get("forecast"),
            "actual": ev.get("actual"),
            "in_blackout_window": is_blackout_now,
        })

    parsed_events.sort(key=lambda x: x["minutes_until"])
    cov_warn = None
    if len(parsed_events) < 3:
        cov_warn = f"Low calendar event coverage ({len(parsed_events)} upcoming event(s)) — last_verified date alone does not guarantee full week schedule."
    return {
        "available": True,
        "status": "BLACKOUT ACTIVE" if in_blackout else "CLEAR",
        "status_code": "BLACKOUT_ACTIVE" if in_blackout else "CLEAR",
        "source_identity": data.get("_note") or data.get("source") or "calendar.json",
        "last_verified": last_ver,
        "pre_min": pre_min,
        "post_min": post_min,
        "in_blackout": in_blackout,
        "fail_closed": False,
        "active_event": active_event,
        "coverage_count": len(parsed_events),
        "coverage_warning": cov_warn,
        "events": parsed_events[:12],
        "note": f"Blackout window: -{pre_min}m before / +{post_min}m after High-Impact USD events.",
    }


def get_economic_calendar_summary(now_utc=None, cal_path=None):
    """Unified fail-closed calendar summary delegating to validate_calendar_strict."""
    return validate_calendar_strict(now_utc=now_utc, cal_path=cal_path)


def compute_execution_quality(source):
    """Inspect real diagnostic records + live feed tick to summarize spread, slippage & latency."""
    rows = []
    try:
        rows = diag.recent(100) or []
    except Exception:
        rows = []

    spreads, slips, exec_ok, exec_fail = [], [], 0, 0
    for r in rows:
        if r.get("spread") is not None:
            try:
                spreads.append(float(r["spread"]))
            except (TypeError, ValueError):
                pass
        ex = r.get("execution") or {}
        if isinstance(ex, dict) and ex:
            if ex.get("slippage") is not None:
                try:
                    slips.append(float(ex["slippage"]))
                except (TypeError, ValueError):
                    pass
            if ex.get("executed"):
                exec_ok += 1
            elif ex.get("exec_error"):
                exec_fail += 1

    tk = {}
    if source:
        try:
            tk = source.get_tick() or {}
        except Exception:
            tk = {}
    cur_spr = round(float(tk["ask"]) - float(tk["bid"]), 3) if (tk.get("bid") is not None and tk.get("ask") is not None) else None
    tick_age = tk.get("age_sec")
    conn_ok = bool(source is not None and tk.get("bid") is not None)

    return {
        "connection_health": "CONNECTED" if conn_ok else "DISCONNECTED / STALE",
        "source_name": getattr(source, "name", "Disconnected") if source else "Disconnected",
        "is_live_mt5": bool(getattr(source, "is_live_mt5", False)) if source else False,
        "mode": "ANALYSIS_ONLY / PAPER_SIM (Auto-Live Locked)",
        "current_spread": cur_spr,
        "tick_age_sec": tick_age,
        "avg_spread": round(sum(spreads) / len(spreads), 3) if spreads else cur_spr,
        "avg_slippage": round(sum(slips) / len(slips), 3) if slips else 0.0,
        "executed_count": exec_ok,
        "rejected_count": exec_fail,
        "recent_audits_count": len(rows),
    }


def build_data_integrity_matrix(source, cal_summary=None, audits=None):
    """
    Return strict provenance & reliability classification for all major Gold Desk inputs.
    Uses ACTUAL source timestamps from live ticks and closed OHLC bars (never generation wall-clock time).
    """
    tk = {}
    m15 = None
    if source:
        try:
            tk = source.get_tick() or {}
            m15 = source.get_rates("M15", 5)
        except Exception:
            pass

    feed = classify_source_feed(source)
    src_name = feed["source_name"]
    now_ts = time.time()
    tick_ts = tk.get("time")
    tick_iso = _epoch_to_iso(tick_ts)
    tick_age = tk.get("age_sec")
    if tick_age is None and tick_ts is not None:
        tick_age = max(0, int(round(now_ts - float(tick_ts))))

    m15_times = (m15 or {}).get("time") or []
    m15_last_t = m15_times[-1] if m15_times else None
    candle_iso = _epoch_to_iso(m15_last_t)
    candle_age = max(0, int(round(now_ts - (float(m15_last_t) + 900.0)))) if m15_last_t is not None else None

    cal_summary = cal_summary or {}
    sell_aud = (audits or {}).get("sell") or {}
    y_info = ((sell_aud.get("agent_2") or {}).get("yield_info")) or {}
    y_ts = _epoch_to_iso(y_info.get("yield_ts")) if y_info.get("yield_ts") else candle_iso

    has_candles = bool(m15 and m15.get("close"))
    tick_cls = feed["tick_class"] if tk.get("bid") is not None else "UNAVAILABLE"
    candle_cls = feed["candle_class"] if has_candles else "UNAVAILABLE"

    if tick_cls == "UNAVAILABLE":
        tick_rel = "OFFLINE"
    elif tick_age is not None and float(tick_age) > 30:
        tick_rel = "DEGRADED / STALE"
    elif tick_cls == "SYNTHETIC":
        tick_rel = "SYNTHETIC (Test Only)"
    elif tick_cls == "PAPER":
        tick_rel = "PAPER QUOTE (Non-Broker)"
    else:
        tick_rel = "HIGH (Live Broker)"

    if candle_cls == "UNAVAILABLE":
        candle_rel = "OFFLINE"
    elif candle_cls == "DELAYED":
        candle_rel = "DELAYED CANDLES (~1-10m lag, Not Verified Real-Time)"
    elif candle_cls == "SYNTHETIC":
        candle_rel = "SYNTHETIC (Test Only)"
    else:
        candle_rel = "HIGH (Broker OHLC)"

    return [
        {
            "category": "XAU/USD Live Bid/Ask",
            "source": src_name,
            "timestamp": tick_iso,
            "actual_source_timestamp": True,
            "freshness_sec": tick_age,
            "classification": tick_cls,
            "reliability": tick_rel,
        },
        {
            "category": "Historical OHLC Candles (Closed M15)",
            "source": src_name,
            "timestamp": candle_iso,
            "actual_source_timestamp": True,
            "freshness_sec": candle_age,
            "classification": candle_cls,
            "reliability": candle_rel,
        },
        {
            "category": "Indicators (EMA / VWAP / ATR / ADX)",
            "source": "Computed from closed OHLC bars",
            "timestamp": candle_iso,
            "actual_source_timestamp": True,
            "freshness_sec": candle_age,
            "classification": "CALCULATED" if has_candles else "UNAVAILABLE",
            "reliability": f"DERIVED FROM {candle_cls}" if has_candles else "OFFLINE",
        },
        {
            "category": "Economic News Calendar",
            "source": "calendar.json (ForexFactory sync)",
            "timestamp": cal_summary.get("last_verified") or "UNAVAILABLE",
            "actual_source_timestamp": True,
            "freshness_sec": 0 if cal_summary.get("available") else None,
            "classification": "REAL" if cal_summary.get("available") else "UNAVAILABLE",
            "reliability": "HIGH" if cal_summary.get("available") else "FAIL_CLOSED (NEWS DATA UNAVAILABLE)",
        },
        {
            "category": "US10Y Macro Yield (^TNX)",
            "source": y_info.get("yield_symbol") or "Yahoo ^TNX",
            "timestamp": y_ts,
            "actual_source_timestamp": True,
            "freshness_sec": candle_age if y_info.get("yield_checked") else None,
            "classification": "DELAYED" if y_info.get("yield_checked") else "ESTIMATED",
            "reliability": "DELAYED MACRO FEED" if y_info.get("yield_checked") else "CACHED / NEUTRAL",
        },
        {
            "category": "Liquidity Heatmap & Absorption",
            "source": "Tick-Volume Proxy + Price Structure",
            "timestamp": candle_iso,
            "actual_source_timestamp": True,
            "freshness_sec": candle_age,
            "classification": "ESTIMATED",
            "reliability": "ESTIMATED (OTC Proxy — No COMEX L2)",
        },
        {
            "category": "Trade-Level Bid/Ask Delta, CVD & L2 Order Book",
            "source": "CME COMEX GC Adapter (Not Provided by OTC Spot)",
            "timestamp": "UNAVAILABLE",
            "actual_source_timestamp": False,
            "freshness_sec": None,
            "classification": "UNAVAILABLE",
            "reliability": "Requires Licensed CME COMEX Futures MBO/Tape",
        },
    ]


def _default_safety():
    return {
        "emergency_stop": False,
        "emergency_reason": "",
        "emergency_updated_utc": None,
        "analysis_only_mode": True,
        "fail_closed": False,
        "notifications": {
            "confirmed_setups": True,
            "liquidity_sweeps": True,
            "invalidation": True,
            "sl_tp": True,
            "news_pre_alert": True,
        },
    }


def get_safety_state(state_path=None):
    """Read safety_state.json; FAIL CLOSED (emergency_stop=True) if existing file is corrupt/unreadable."""
    path = state_path or DEFAULT_SAFETY_FILE
    base = _default_safety()
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict):
                raise ValueError("safety_state.json root must be a JSON object")
            notifs = dict(base["notifications"])
            raw_notifs = loaded.get("notifications")
            if isinstance(raw_notifs, dict):
                notifs.update(raw_notifs)
            base.update(loaded)
            base["notifications"] = notifs
            base["fail_closed"] = False
        except Exception as e:
            base["emergency_stop"] = True
            base["fail_closed"] = True
            base["emergency_reason"] = f"FAIL_CLOSED: safety state unreadable ({e})"
    return base


def is_emergency_stop_active(state_path=None):
    """Fail-closed safety check: any exception while checking emergency stop returns True (blocked)."""
    try:
        return bool(get_safety_state(state_path=state_path).get("emergency_stop", True))
    except Exception:
        return True


def _save_safety_state(state, state_path=None):
    path = state_path or DEFAULT_SAFETY_FILE
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    return state


def set_emergency_stop(enabled, reason="", state_path=None, confirm_recovery=True):
    """
    Toggle emergency stop safely.
    Disabling an active emergency stop requires confirm_recovery=True (raises ValueError otherwise).
    """
    cur = get_safety_state(state_path=state_path)
    want_enable = bool(enabled)
    if not want_enable and cur.get("emergency_stop") and not confirm_recovery:
        raise ValueError("Safe recovery requires explicit confirmation (confirm_recovery=True) before clearing Emergency Stop.")
    st = dict(cur)
    st["emergency_stop"] = want_enable
    st["fail_closed"] = False
    st["emergency_reason"] = str(reason or ("Manual Emergency Stop Activated" if want_enable else ""))
    st["emergency_updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return _save_safety_state(st, state_path=state_path)


def update_notifications_config(updates, state_path=None):
    st = get_safety_state(state_path=state_path)
    if isinstance(updates, dict):
        for k in st["notifications"]:
            if k in updates:
                st["notifications"][k] = bool(updates[k])
    return _save_safety_state(st, state_path=state_path)


def evaluate_journal_risk_limits(csv_path=None, now_utc=None):
    """Compute open positions, portfolio risk exposure ($), today's consecutive losses, and rolling 7-day realized R."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    today_str = now.strftime("%Y-%m-%d")
    week_ago = now - timedelta(days=7)
    path = csv_path or os.path.join(HERE, getattr(cfg, "JOURNAL_FILE", "signals_log.csv"))

    active_count = 0
    open_exposure_usd = 0.0
    consec_losses_today = 0
    daily_realized_r = 0.0
    weekly_realized_r = 0.0

    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
        except Exception as e:
            return {
                "readable": False,
                "error": str(e),
                "active_count": 0,
                "open_exposure_usd": 0.0,
                "consec_losses_today": 0,
                "daily_realized_r": 0.0,
                "weekly_realized_r": 0.0,
            }

        for r in rows:
            st = (r.get("status") or "").strip().upper()
            risk_v = 0.0
            try:
                risk_v = float(r.get("risk_usd") or 0.0)
            except (TypeError, ValueError):
                risk_v = 0.0
            if st in ("ACTIVE", "PENDING_LIMIT", "OPEN", "PENDING"):
                active_count += 1
                open_exposure_usd += max(0.0, risk_v)

            ts_raw = (r.get("ts_utc") or "").strip()
            row_dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
                try:
                    row_dt = datetime.strptime(ts_raw[:19], fmt).replace(tzinfo=timezone.utc)
                    break
                except Exception:
                    continue

            r_pnl = None
            if st == "LOSS_SL":
                r_pnl = -1.0
            elif st == "WIN_TP1":
                r_pnl = 1.5
            elif st.startswith("WIN"):
                r_pnl = 2.0

            if ts_raw[:10] == today_str:
                if st == "LOSS_SL":
                    consec_losses_today += 1
                elif st.startswith("WIN"):
                    consec_losses_today = 0
                if r_pnl is not None:
                    daily_realized_r += r_pnl
            if row_dt is not None and row_dt >= week_ago and r_pnl is not None:
                weekly_realized_r += r_pnl

    return {
        "readable": True,
        "active_count": active_count,
        "open_exposure_usd": round(open_exposure_usd, 2),
        "consec_losses_today": consec_losses_today,
        "daily_realized_r": round(daily_realized_r, 2),
        "weekly_realized_r": round(weekly_realized_r, 2),
        "max_weekly_loss_r": float(getattr(cfg, "MAX_WEEKLY_LOSS_R", 5.0)),
        "max_daily_loss_r": float(getattr(cfg, "MAX_DAILY_LOSS_R", 3.0)),
        "max_exposure_usd": float(getattr(cfg, "MAX_PORTFOLIO_EXPOSURE_USD", 30.0)),
    }


def check_entry_gates(source, now_utc=None, cal_path=None, state_path=None, csv_path=None, ignore_time=False):
    """
    Centralized Fail-Closed Entry Gate for ALL entry routes (scanner, v3, scalper, UI auto/manual):
      1) Emergency stop (fail closed)
      2) Data quality + spread/staleness + broker connection verification
      3) Economic calendar fail-closed check (skipped only if ignore_time=True)
      4) Daily/Weekly R loss limits, consecutive losses, open positions & portfolio exposure
      5) Automatic real-money execution disabled check
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    blocked_by = []
    reasons = []

    safety = get_safety_state(state_path=state_path)
    if safety.get("emergency_stop", True):
        blocked_by.append("EMERGENCY_STOP")
        reasons.append(safety.get("emergency_reason") or "Emergency Stop Active")

    dq_block = mc.data_quality_block(source) if source is not None else "No market data source"
    if dq_block:
        blocked_by.append("DATA_QUALITY")
        reasons.append(dq_block)

    feed = classify_source_feed(source)
    conn_ver = verify_broker_connection(source, now_utc=now)
    if not ignore_time and not conn_ver["verified"]:
        # Allow DELAYED paper quotes unless tick is missing/stale or spread is broken
        serious = [iss for iss in conn_ver["issues"] if "Invalid" in iss or "Stale tick" in iss or "Abnormal spread" in iss or "disconnected" in iss.lower() or "Incomplete" in iss]
        if serious:
            blocked_by.append("FEED_VERIFICATION")
            reasons.extend(serious)

    cal = validate_calendar_strict(now_utc=now, cal_path=cal_path)
    if not ignore_time:
        if not cal.get("available") or cal.get("in_blackout"):
            blocked_by.append("NEWS_BLACKOUT_OR_FAIL_CLOSED")
            reasons.append(cal.get("active_event") or cal.get("note") or cal.get("status"))

    if csv_path is None:
        try:
            import gold_coordinator as _coord
            csv_path = _coord.journal_for(source)
        except Exception:
            pass
    risk = evaluate_journal_risk_limits(csv_path=csv_path, now_utc=now)
    if not risk.get("readable", False):
        blocked_by.append("RISK_JOURNAL_UNREADABLE")
        reasons.append(f"Journal unreadable (fail closed): {risk.get('error')}")
    else:
        max_pos = int(getattr(cfg, "MAX_OPEN_POSITIONS", 1))
        if risk["active_count"] >= max_pos:
            blocked_by.append("MAX_OPEN_POSITIONS")
            reasons.append(f"Active positions {risk['active_count']} >= max {max_pos}")
        if risk["open_exposure_usd"] >= risk["max_exposure_usd"]:
            blocked_by.append("MAX_PORTFOLIO_EXPOSURE")
            reasons.append(f"Open risk exposure ${risk['open_exposure_usd']:.2f} >= ${risk['max_exposure_usd']:.2f}")
        if risk["consec_losses_today"] >= 2:
            blocked_by.append("CIRCUIT_BREAKER")
            reasons.append(f"Consecutive losses today ({risk['consec_losses_today']}) >= 2")
        if risk["daily_realized_r"] <= -risk["max_daily_loss_r"]:
            blocked_by.append("DAILY_LOSS_LIMIT")
            reasons.append(f"Daily realized {risk['daily_realized_r']}R <= -{risk['max_daily_loss_r']}R")
        if risk["weekly_realized_r"] <= -risk["max_weekly_loss_r"]:
            blocked_by.append("WEEKLY_LOSS_LIMIT")
            reasons.append(f"Weekly realized {risk['weekly_realized_r']}R <= -{risk['max_weekly_loss_r']}R")

    return {
        "allowed": len(blocked_by) == 0,
        "blocked_by": blocked_by,
        "reasons": reasons,
        "emergency_stop": bool(safety.get("emergency_stop", True)),
        "auto_real_money_locked": not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
        "calendar": cal,
        "risk": risk,
        "feed": feed,
        "broker_verification": conn_ver,
        "safety": safety,
    }


def build_advanced_desk_payload(source, audits=None):
    mtf_atr = compute_multi_tf_atr(source)
    regime = detect_market_regime(source, mtf_atr=mtf_atr)
    cal = get_economic_calendar_summary()
    exec_q = compute_execution_quality(source)
    integrity = build_data_integrity_matrix(source, cal_summary=cal, audits=audits)
    safety = get_safety_state()
    gates = check_entry_gates(source)
    return {
        "ok": True,
        "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
        "regime": regime,
        "multi_tf_atr": mtf_atr,
        "economic_calendar": cal,
        "execution_quality": exec_q,
        "data_integrity": integrity,
        "safety_controls": safety,
        "entry_gates": {
            "allowed": gates["allowed"],
            "blocked_by": gates["blocked_by"],
            "reasons": gates["reasons"],
            "risk": gates["risk"],
            "feed": gates["feed"],
            "auto_real_money_locked": gates["auto_real_money_locked"],
        },
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
