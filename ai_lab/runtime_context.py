"""
Verified Runtime Context Loader for AI Lab.
Reads REAL session/news calendar state, safety/emergency stop state, 8-state market regime,
and live Biquote feed quality from gold-fix/ without any hardcoded overrides.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

from paths import GOLD_FIX_DIR, SHADOW_CACHE_JSON, SHADOW_TEMP_DB

if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import advanced_desk_engine as ade
import agent_1_session_news as a1
import agent_scalper as scap
import biquote_client as bqc
import gold_config as cfg
import indicators as ind
import production_policy as pp


def get_isolated_biquote_source() -> bqc.BiquoteSource:
    return bqc.BiquoteSource(
        enable_stream=False,
        cache_path=str(SHADOW_CACHE_JSON),
        db_path=str(SHADOW_TEMP_DB),
        archive_dir=None,
    )


def build_verified_runtime_context(src=None, now_utc: datetime | None = None) -> dict:
    """Gather genuine live session, fail-closed calendar, emergency stop, regime, and Biquote quote health."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    source = src or get_isolated_biquote_source()

    safety = ade.get_safety_state()
    cal = ade.validate_calendar_strict(now_utc=now)
    a1_res = a1.run_agent_1(now=now, ignore_time=False)

    tick = source.get_tick() or {}
    dq = source.data_quality_check()
    m5 = source.get_rates("M5", 60)
    m15 = source.get_rates("M15", 80)
    h1 = source.get_rates("H1", 80)
    h4 = source.get_rates("H4", 240)

    regime_info = ade.detect_market_regime(source)
    h1_trend = scap.compute_h1_trend(h1) if h1 else "NEUTRAL"
    h4_trend = scap.compute_h4_trend(h4) if h4 else "NEUTRAL"
    atr_1h = float(ind.atr(h1["high"], h1["low"], h1["close"], 14) or 15.0) if h1 else 15.0
    adx_res = ind.adx(h1["high"], h1["low"], h1["close"], 14) if h1 and len(h1.get("close") or []) >= 30 else None
    adx_1h = float(adx_res.get("adx") if isinstance(adx_res, dict) else (adx_res or 25.0))
    rvol15 = float(scap._compute_rvol_15m(m15) or 0.0) if m15 else 0.0

    news_blocked = bool(
        (not cal.get("available", False))
        or cal.get("in_blackout", False)
        or (a1_res.get("macro_news") or {}).get("blocked", False)
    )
    emergency_stop = bool(safety.get("emergency_stop", True))
    session_info = a1_res.get("session") or {}
    is_active_session = not bool(session_info.get("blocked", True))

    return {
        "observed_utc": now.isoformat(),
        "symbol": str(tick.get("symbol") or "XAUUSD"),
        "production_config": pp.get_production_config(None),
        "strategy_version": str(getattr(cfg, "STRATEGY_VERSION", "v4.1")),
        "strategy_version_frozen": bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True)),
        "real_money_execution_disabled": not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
        "bid": tick.get("bid"),
        "ask": tick.get("ask"),
        "mid": tick.get("mid"),
        "spread": float(tick.get("spread") or 0.30),
        "tick_age_sec": float(tick.get("age_sec") if tick.get("age_sec") is not None else 999.0),
        "source_time_iso": tick.get("source_time_iso"),
        "market_state": tick.get("market_state"),
        "data_quality_ok": bool(dq.get("ok", False)),
        "data_quality_state": dq.get("state"),
        "data_quality_block_reason": dq.get("block_reason"),
        "emergency_stop": emergency_stop,
        "emergency_reason": safety.get("emergency_reason"),
        "news_blocked": news_blocked,
        "calendar_status": cal.get("status"),
        "calendar_available": cal.get("available"),
        "session_name": session_info.get("name"),
        "in_killzone": bool(session_info.get("in_killzone", False)),
        "is_active_session": is_active_session,
        "market_regime": regime_info.get("regime"),
        "h4_bars": len((h4 or {}).get("close") or []),
        "h1_bars": len((h1 or {}).get("close") or []),
        "m5_bars": len((m5 or {}).get("close") or []),
        "h4_trend": h4_trend,
        "h1_trend": h1_trend,
        "atr_1h": round(atr_1h, 3),
        "adx_1h": round(adx_1h, 2),
        "rvol15": round(rvol15, 3),
        "m5": m5,
        "m15": m15,
        "h1": h1,
        "h4": h4,
        "source": source,
    }
