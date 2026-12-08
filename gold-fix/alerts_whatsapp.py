"""
alerts_whatsapp.py - Multi-Provider WhatsApp Signal & Lifecycle Alert Dispatcher
Supports:
  1. CallMeBot (free personal WhatsApp API):
     WHATSAPP_CALLMEBOT_PHONE, WHATSAPP_CALLMEBOT_APIKEY
  2. Meta WhatsApp Cloud API:
     WHATSAPP_META_TOKEN, WHATSAPP_META_PHONE_NUMBER_ID, WHATSAPP_TO_PHONE
  3. Twilio WhatsApp API:
     TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM, TWILIO_WHATSAPP_TO

Provider selection: WHATSAPP_PROVIDER=auto|callmebot|meta|twilio|disabled (default: auto).
Never logs tokens, secrets, or API keys. Enforces production_policy gating on signals.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import production_policy as pp
import time_utils as tu

_SENT_CACHE: dict[str, float] = {}


def load_dotenv_file(path: str | None = None) -> int:
    """Load key=value pairs from .env without overriding already-set env vars."""
    here = os.path.dirname(os.path.abspath(__file__))
    target = path or os.path.join(here, ".env")
    if not os.path.isfile(target):
        return 0
    loaded = 0
    try:
        with open(target, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
                    loaded += 1
    except Exception:
        pass
    return loaded


def _env(name: str, default: str = "") -> str:
    return str(os.environ.get(name, default) or "").strip()


def _clean_digits(phone: str) -> str:
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def _provider_ready(name: str) -> bool:
    if name == "callmebot":
        return bool(_clean_digits(_env("WHATSAPP_CALLMEBOT_PHONE")) and _env("WHATSAPP_CALLMEBOT_APIKEY"))
    if name == "meta":
        return bool(_env("WHATSAPP_META_TOKEN") and _env("WHATSAPP_META_PHONE_NUMBER_ID") and _clean_digits(_env("WHATSAPP_TO_PHONE")))
    if name == "twilio":
        return bool(_env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN") and _env("TWILIO_WHATSAPP_FROM") and _env("TWILIO_WHATSAPP_TO"))
    return False


def active_provider() -> str | None:
    pref = _env("WHATSAPP_PROVIDER", "auto").lower()
    if pref in ("disabled", "off", "none", "false", "0"):
        return None
    if pref in ("callmebot", "meta", "twilio"):
        return pref if _provider_ready(pref) else None
    for cand in ("callmebot", "meta", "twilio"):
        if _provider_ready(cand):
            return cand
    return None


def is_configured() -> bool:
    return active_provider() is not None


def _send_callmebot(text: str) -> bool:
    phone = _clean_digits(_env("WHATSAPP_CALLMEBOT_PHONE"))
    apikey = _env("WHATSAPP_CALLMEBOT_APIKEY")
    qs = urllib.parse.urlencode({"phone": phone, "text": text, "apikey": apikey})
    url = f"https://api.callmebot.com/whatsapp.php?{qs}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=12) as resp:
        return 200 <= int(getattr(resp, "status", 200)) < 300


def _send_meta(text: str) -> bool:
    token = _env("WHATSAPP_META_TOKEN")
    phone_id = _env("WHATSAPP_META_PHONE_NUMBER_ID")
    to_phone = _clean_digits(_env("WHATSAPP_TO_PHONE"))
    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    payload = json.dumps({
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"preview_url": False, "body": text[:4000]},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return 200 <= int(getattr(resp, "status", 200)) < 300


def _send_twilio(text: str) -> bool:
    sid = _env("TWILIO_ACCOUNT_SID")
    tok = _env("TWILIO_AUTH_TOKEN")
    wa_from = _env("TWILIO_WHATSAPP_FROM")
    wa_to = _env("TWILIO_WHATSAPP_TO")
    if not wa_from.startswith("whatsapp:"):
        wa_from = f"whatsapp:{wa_from}"
    if not wa_to.startswith("whatsapp:"):
        wa_to = f"whatsapp:{wa_to}"
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    body = urllib.parse.urlencode({"From": wa_from, "To": wa_to, "Body": text[:1550]}).encode("utf-8")
    auth_b64 = base64.b64encode(f"{sid}:{tok}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Basic {auth_b64}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return 200 <= int(getattr(resp, "status", 200)) < 300


def send_alert(text: str) -> bool:
    """Send WhatsApp text via configured provider. Never raises or leaks credentials."""
    prov = active_provider()
    if not prov:
        return False
    msg = str(text or "").strip()
    if not msg:
        return False
    try:
        if prov == "callmebot":
            return bool(_send_callmebot(msg))
        if prov == "meta":
            return bool(_send_meta(msg))
        if prov == "twilio":
            return bool(_send_twilio(msg))
        return False
    except Exception as exc:
        print(f"[WHATSAPP WARN] provider={prov} send failed: {type(exc).__name__}")
        return False


def _dedup_allow(key: str, cooldown_sec: float = 300.0) -> bool:
    now = time.time()
    last = _SENT_CACHE.get(key)
    if last is not None and (now - last) < float(cooldown_sec):
        return False
    _SENT_CACHE[key] = now
    if len(_SENT_CACHE) > 500:
        cutoff = now - 3600.0
        for k in [k for k, t in _SENT_CACHE.items() if t < cutoff]:
            _SENT_CACHE.pop(k, None)
    return True


def format_signal_alert(result: dict) -> str:
    a1 = result.get("agent_1") or {}
    a3 = result.get("agent_3") or {}
    a4 = result.get("agent_4") or {}
    ict = result.get("ict_strategy") or {}
    sess = a1.get("session") or {}
    dual = tu.format_dual_time()
    side = result.get("side", "?")
    sym = result.get("symbol", "XAUUSD")
    strat = ict.get("primary_strategy", result.get("strategy_id", "S1_M5_DISP_ACTIVE"))
    prod_cfg = result.get("production_config") or pp.get_production_config()
    prov = result.get("data_provider") or result.get("feed_classification") or ""
    sl_dist = a4.get("sl_distance", result.get("risk_usd"))
    return (
        f"*XAU/USD SIGNAL: {side}* [{result.get('grade', 'V4_SCALPER')}]\n"
        f"Config: {prod_cfg} | Strategy: {strat} ({sym})\n"
        f"Feed: {prov or 'Biquote Live'} | REAL MONEY DISABLED\n"
        f"Time: {dual['pkt']} | {dual['ny']}\n"
        f"Session: {sess.get('name', 'LIVE')}\n"
        f"Entry: {a4.get('entry')} ({a4.get('order_type', 'MARKET')})\n"
        f"SL: {a4.get('sl')} (dist ${sl_dist})\n"
        f"TP1 / TP2: {a4.get('tp1')} / {a4.get('tp2')}\n"
        f"Lot: {a4.get('lot', 0.01)} | Risk ${a4.get('risk_usd')} | R:R {a4.get('net_rr_tp1')}\n"
        f"Reason: {a3.get('mss_reason') or result.get('reason') or '-'}"
    )


def notify_event(event_type: str, message: str, dedup_key: str | None = None, cooldown_sec: float = 300.0) -> bool:
    if not is_configured():
        return False
    et = str(event_type or "INFO").upper()
    key = dedup_key or f"WA_EVT:{et}:{str(message)[:80]}"
    if not _dedup_allow(key, cooldown_sec=cooldown_sec):
        return False
    return send_alert(f"[{et}] {message}")


def notify_signal(result: dict, production_config: str | None = None) -> bool:
    if not is_configured():
        return False
    ok, _sid, _rsn = pp.is_signal_actionable(result, mode=production_config)
    if not ok:
        return False
    skey = str(result.get("key") or f"{result.get('side')}_{result.get('entry')}")
    if not _dedup_allow(f"WA_SIG:{skey}", cooldown_sec=3600.0):
        return False
    return send_alert(format_signal_alert(result))


def notify_outcome(signal_key: str, event: str, price: float | None = None, r_mult: float | None = None) -> bool:
    if not is_configured():
        return False
    if not _dedup_allow(f"WA_OUT:{signal_key}:{event}", cooldown_sec=120.0):
        return False
    r_txt = f" ({r_mult:+.2f}R)" if r_mult is not None else ""
    px_txt = f" @ {price:.2f}" if price is not None else ""
    return send_alert(f"GOLD SIGNAL UPDATE [{signal_key}]: {event}{px_txt}{r_txt}")


def notify_scenario(scenario: dict) -> bool:
    """Opt-in advisory alert when WHATSAPP_NOTIFY_SCENARIOS=1 and scenario is TRIGGER_READY."""
    if _env("WHATSAPP_NOTIFY_SCENARIOS") != "1" or not is_configured():
        return False
    if not isinstance(scenario, dict) or scenario.get("status") != "TRIGGER_READY":
        return False
    key = f"WA_SCEN:{scenario.get('id')}:{scenario.get('bar_time_sec')}:{scenario.get('status')}"
    if not _dedup_allow(key, cooldown_sec=900.0):
        return False
    msg = (
        f"[ADVISORY SCENARIO - NOT AUTO TRADE]\n"
        f"{scenario.get('title')} ({scenario.get('side')})\n"
        f"Zone: ${scenario.get('zone_low')}–${scenario.get('zone_high')} | Live Mid: ${scenario.get('live_mid')}\n"
        f"SL: ${scenario.get('sl')} | TP1: ${scenario.get('tp1')} | TP2: ${scenario.get('tp2')}\n"
        f"Mgmt: {scenario.get('partial_rule')}\n"
        f"Inval: {scenario.get('invalidation_rule')}\n"
        f"Verdict: {scenario.get('verdict')}"
    )
    return send_alert(msg)


if __name__ == "__main__":
    load_dotenv_file()
    prov = active_provider()
    print(f"WHATSAPP_PROVIDER={prov or 'NOT_CONFIGURED'}")
    if "--test" in sys.argv:
        if not prov:
            print("FAIL: Configure WHATSAPP_CALLMEBOT_* / WHATSAPP_META_* / TWILIO_* in gold-fix/.env first.")
            sys.exit(2)
        dual = tu.format_dual_time()
        ok = send_alert(f"[GOLD DESK TEST] WhatsApp alert verified via {prov} ({dual['pkt']} | {dual['ny']}).")
        print("SEND_OK=" + str(ok))
        sys.exit(0 if ok else 1)
