"""
alerts_telegram.py - Telegram Signal & Outcome Alert Dispatcher
Supports both TELEGRAM_BOT_TOKEN and legacy TELEGRAM_TOKEN + TELEGRAM_CHAT_ID.
Formats signal alerts with Asia/Karachi (PKT) & America/New_York times, Entry/SL/TP1/TP2/TP3,
Units (ounces) + Lot, Weighted Score Breakdown, Confluences, and invalidation reason.
"""
import os
import time
import urllib.parse
import urllib.request

import production_policy as pp
import time_utils as tu

_SENT_CACHE = {}

ALERT_EVENT_TYPES = {
    "NEW_SIGNAL",
    "ENTRY_TRIGGERED",
    "TP1_HIT",
    "TP2_HIT",
    "SL_HIT",
    "BREAKEVEN_EXIT",
    "SIGNAL_EXPIRED",
    "SIGNAL_INVALIDATED",
    "API_DISCONNECTED",
    "API_RECONNECTED",
    "STALE_DATA",
    "NEWS_RISK",
    "DAILY_LOSS_LIMIT",
    "EMERGENCY_STOP",
    "FORWARD_TEST_COMPLETE",
}


def notify_event(event_type, message, dedup_key=None, cooldown_sec=300):
    """Unified deduplicated dispatcher covering all 15 lifecycle, risk & connectivity alerts."""
    et = str(event_type or "INFO").upper()
    key = dedup_key or f"{et}:{message[:80]}"
    now = time.time()
    last = _SENT_CACHE.get(key)
    if last is not None and (now - last) < float(cooldown_sec):
        return False
    _SENT_CACHE[key] = now
    if len(_SENT_CACHE) > 500:
        cutoff = now - 3600
        for k in [k for k, t in _SENT_CACHE.items() if t < cutoff]:
            _SENT_CACHE.pop(k, None)
    try:
        import alerts_whatsapp
        if alerts_whatsapp.is_configured():
            alerts_whatsapp.notify_event(et, message, dedup_key=f"WA:{key}", cooldown_sec=cooldown_sec)
    except Exception:
        pass
    try:
        import alerts_email
        if alerts_email.is_configured():
            alerts_email.notify_event(et, message, dedup_key=f"EM:{key}", cooldown_sec=cooldown_sec)
    except Exception:
        pass
    return send_alert(f"[{et}] {message}")


def get_credentials():
    tok = os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    return tok, chat


def send_alert(text, chart_image_path=None):
    """Send Telegram text message (and optional photo if path provided). Returns True if sent."""
    tok, chat = get_credentials()
    if not tok or not chat:
        return False
    try:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode("utf-8")
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=8)
        if chart_image_path and os.path.exists(chart_image_path):
            try:
                import requests
                with open(chart_image_path, "rb") as img:
                    requests.post(
                        f"https://api.telegram.org/bot{tok}/sendPhoto",
                        data={"chat_id": chat},
                        files={"photo": img},
                        timeout=10,
                    )
            except Exception:
                pass
        return True
    except Exception as e:
        print(f"[TELEGRAM WARN] send failed: {e}")
        return False


def format_signal_alert(result):
    a1 = result.get("agent_1") or {}
    a3 = result.get("agent_3") or {}
    a4 = result.get("agent_4") or {}
    ict = result.get("ict_strategy") or {}
    sess = a1.get("session") or {}
    dual = tu.format_dual_time()
    side = result.get("side", "?")
    sym = result.get("symbol", "XAU_USD")
    score = ict.get("score", result.get("confluence_score", 0))
    strat = ict.get("primary_strategy", a3.get("setup_type", "SMC"))

    confs = []
    if a3.get("major_liquidity"):
        confs.append(a3["major_liquidity"])
    if a3.get("fvg_found"):
        confs.append(f"FVG [{a3.get('fvg_bottom')}-{a3.get('fvg_top')}] CE {a3.get('fvg_ce')}")
    if a3.get("ob_found"):
        confs.append(a3.get("ob_desc"))
    if a3.get("smt_found"):
        confs.append("SMT Silver")
    if a3.get("adx_1h") is not None:
        confs.append(f"ADX {a3['adx_1h']}")
    if a3.get("vwap_15m") is not None:
        confs.append(f"VWAP ${a3['vwap_15m']}")

    prod_cfg = result.get("production_config") or pp.get_production_config()
    prov = result.get("data_provider") or result.get("feed_classification") or ""
    prov_line = f"\nProvider : {prov}" if prov else ""
    return (
        f"XAU/USD SIGNAL: {side} [{result.get('grade', 'GRADE A')}] | Score {score}/100\n"
        f"Config   : {prod_cfg}{prov_line}\n"
        f"Strategy : {strat} ({sym})\n"
        f"Time     : {dual['pkt']} | {dual['ny']}\n"
        f"Session  : {sess.get('name', '?')} ({'Killzone' if sess.get('in_killzone') else 'Off-KZ'})\n"
        f"Entry    : {a4.get('entry')} ({a4.get('order_type', 'MARKET')})\n"
        f"SL       : {a4.get('sl')} (dist ${a4.get('sl_distance')})\n"
        f"TP1/2/3  : {a4.get('tp1')} / {a4.get('tp2')} / {a4.get('tp3')}\n"
        f"Size     : {a4.get('units')} oz (units) / {a4.get('lot')} lot | Risk ${a4.get('risk_usd')} | R:R {a4.get('net_rr_tp1')}\n"
        f"Confl.   : {', '.join(str(x) for x in confs if x) or 'Sweep + MSS'}\n"
        f"Reason   : {a3.get('sweep_reason')} -> {a3.get('mss_reason')}"
    )


def notify_signal(result, chart_image_path=None, production_config=None):
    ok, _sid, _rsn = pp.is_signal_actionable(result, mode=production_config)
    if not ok:
        return False
    try:
        import alerts_whatsapp
        if alerts_whatsapp.is_configured():
            alerts_whatsapp.notify_signal(result, production_config=production_config)
    except Exception:
        pass
    try:
        import alerts_email
        if alerts_email.is_configured():
            alerts_email.notify_signal(result, production_config=production_config)
    except Exception:
        pass
    return send_alert(format_signal_alert(result), chart_image_path=chart_image_path)


def notify_outcome(signal_key, event, price=None, r_mult=None):
    r_txt = f" ({r_mult:+.2f}R)" if r_mult is not None else ""
    px_txt = f" @ {price:.2f}" if price is not None else ""
    try:
        import alerts_whatsapp
        if alerts_whatsapp.is_configured():
            alerts_whatsapp.notify_outcome(signal_key, event, price=price, r_mult=r_mult)
    except Exception:
        pass
    try:
        import alerts_email
        if alerts_email.is_configured():
            alerts_email.notify_outcome(signal_key, event, price=price, r_mult=r_mult)
    except Exception:
        pass
    return send_alert(f"GOLD SIGNAL UPDATE [{signal_key}]: {event}{px_txt}{r_txt}")
