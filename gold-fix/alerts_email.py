"""
alerts_email.py - Gmail / SMTP Signal & Lifecycle Email Alert Dispatcher
Uses Python stdlib smtplib + email.message.EmailMessage (zero extra packages).
Env vars:
  EMAIL_ENABLED        : auto|1|true|disabled|off (default: auto)
  SMTP_HOST            : default smtp.gmail.com
  SMTP_PORT            : default 465 (SSL) or 587 (STARTTLS)
  SMTP_USER            : sender email address
  SMTP_APP_PASSWORD    : Gmail App Password (spaces automatically stripped)
  EMAIL_FROM           : optional From header (defaults to SMTP_USER)
  EMAIL_TO             : comma-separated recipients (defaults to SMTP_USER)
  EMAIL_NOTIFY_SCENARIOS: set 1 to also email Advisory Scenario A/B TRIGGER_READY
Never logs credentials or passwords. Enforces production_policy gating on signals.
"""
from __future__ import annotations

from email.message import EmailMessage
import os
import smtplib
import sys
import time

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


def _smtp_password() -> str:
    return "".join(_env("SMTP_APP_PASSWORD").split())


def recipients() -> list[str]:
    raw = _env("EMAIL_TO") or _env("SMTP_USER")
    if not raw:
        return []
    out: list[str] = []
    for part in raw.replace(";", ",").split(","):
        addr = part.strip()
        if addr and "@" in addr and addr not in out:
            out.append(addr)
    return out


def is_configured() -> bool:
    pref = _env("EMAIL_ENABLED", "auto").lower()
    if pref in ("disabled", "off", "none", "false", "0"):
        return False
    user = _env("SMTP_USER")
    pw = _smtp_password()
    return bool(user and pw and recipients())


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


def send_alert(subject: str, body: str) -> bool:
    """Send plain-text email via SMTP SSL/STARTTLS. Never raises or leaks credentials."""
    if not is_configured():
        return False
    subj = str(subject or "").strip() or "[GOLD DESK] Alert"
    text = str(body or "").strip()
    if not text:
        return False

    host = _env("SMTP_HOST", "smtp.gmail.com") or "smtp.gmail.com"
    try:
        port = int(_env("SMTP_PORT", "465") or "465")
    except ValueError:
        port = 465
    user = _env("SMTP_USER")
    pw = _smtp_password()
    sender = _env("EMAIL_FROM") or user
    to_list = recipients()
    if not to_list:
        return False

    msg = EmailMessage()
    msg["Subject"] = subj[:200]
    msg["From"] = sender
    msg["To"] = ", ".join(to_list)
    msg.set_content(text)

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as srv:
                srv.login(user, pw)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as srv:
                srv.ehlo()
                srv.starttls()
                srv.ehlo()
                srv.login(user, pw)
                srv.send_message(msg)
        return True
    except Exception as exc:
        print(f"[EMAIL WARN] send failed: {type(exc).__name__}")
        return False


def format_signal_email(result: dict) -> tuple[str, str]:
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
    prov = result.get("data_provider") or result.get("feed_classification") or "Biquote Live"
    sl_dist = a4.get("sl_distance", result.get("risk_usd"))
    exit_pol = result.get("cloud_exit_policy") or "PROD_FORWARD_50_15R"

    subject = (
        f"[GOLD SIGNAL] {side} XAU/USD @ {a4.get('entry')} | "
        f"SL {a4.get('sl')} | TP1 {a4.get('tp1')} ({exit_pol.split(':')[0]})"
    )
    body = (
        f"XAU/USD SIGNAL: {side} [{result.get('grade', 'V4_SCALPER')}]\n"
        f"Config      : {prod_cfg}\n"
        f"Strategy    : {strat} ({sym})\n"
        f"Feed        : {prov}\n"
        f"Execution   : PAPER ONLY (REAL MONEY EXECUTION DISABLED)\n"
        f"Time        : {dual['pkt']} | {dual['ny']}\n"
        f"Session     : {sess.get('name', 'LIVE')}\n"
        f"Order Type  : {a4.get('order_type', 'MARKET')}\n"
        f"Entry       : {a4.get('entry')}\n"
        f"Stop Loss   : {a4.get('sl')} (dist ${sl_dist})\n"
        f"TP1 / TP2   : {a4.get('tp1')} / {a4.get('tp2')}\n"
        f"Exit Policy : {exit_pol}\n"
        f"Lot / Risk  : {a4.get('lot', 0.01)} lot | Risk ${a4.get('risk_usd')} | R:R {a4.get('net_rr_tp1')}\n"
        f"Reason      : {a3.get('mss_reason') or result.get('reason') or '-'}\n"
    )
    return subject, body


def notify_event(event_type: str, message: str, dedup_key: str | None = None, cooldown_sec: float = 300.0) -> bool:
    if not is_configured():
        return False
    et = str(event_type or "INFO").upper()
    key = dedup_key or f"EM_EVT:{et}:{str(message)[:80]}"
    if not _dedup_allow(key, cooldown_sec=cooldown_sec):
        return False
    dual = tu.format_dual_time()
    return send_alert(
        f"[GOLD DESK {et}] Alert",
        f"[{et}] {message}\nTime: {dual['pkt']} | {dual['ny']}\n",
    )


def notify_signal(result: dict, production_config: str | None = None) -> bool:
    if not is_configured():
        return False
    ok, _sid, _rsn = pp.is_signal_actionable(result, mode=production_config)
    if not ok:
        return False
    skey = str(result.get("key") or f"{result.get('side')}_{result.get('entry')}")
    if not _dedup_allow(f"EM_SIG:{skey}", cooldown_sec=3600.0):
        return False
    subj, body = format_signal_email(result)
    return send_alert(subj, body)


def notify_outcome(signal_key: str, event: str, price: float | None = None, r_mult: float | None = None) -> bool:
    if not is_configured():
        return False
    if not _dedup_allow(f"EM_OUT:{signal_key}:{event}", cooldown_sec=120.0):
        return False
    r_txt = f" ({r_mult:+.2f}R)" if r_mult is not None else ""
    px_txt = f" @ {price:.2f}" if price is not None else ""
    dual = tu.format_dual_time()
    subj = f"[GOLD UPDATE] {event}{px_txt}{r_txt} [{signal_key}]"
    body = (
        f"GOLD SIGNAL UPDATE [{signal_key}]\n"
        f"Event : {event}{px_txt}{r_txt}\n"
        f"Time  : {dual['pkt']} | {dual['ny']}\n"
        f"Mode  : PAPER ONLY (REAL MONEY EXECUTION DISABLED)\n"
    )
    return send_alert(subj, body)


def notify_scenario(scenario: dict) -> bool:
    """Opt-in advisory email when EMAIL_NOTIFY_SCENARIOS=1 and scenario is TRIGGER_READY."""
    if _env("EMAIL_NOTIFY_SCENARIOS") != "1" or not is_configured():
        return False
    if not isinstance(scenario, dict) or scenario.get("status") != "TRIGGER_READY":
        return False
    key = f"EM_SCEN:{scenario.get('id')}:{scenario.get('bar_time_sec')}:{scenario.get('status')}"
    if not _dedup_allow(key, cooldown_sec=900.0):
        return False
    dual = tu.format_dual_time()
    subj = f"[GOLD ADVISORY] {scenario.get('title')} ({scenario.get('side')}) TRIGGER_READY"
    body = (
        f"[ADVISORY SCENARIO - NOT AUTO TRADE]\n"
        f"Scenario : {scenario.get('title')} ({scenario.get('side')})\n"
        f"Zone     : ${scenario.get('zone_low')} - ${scenario.get('zone_high')} | Live Mid: ${scenario.get('live_mid')}\n"
        f"SL       : ${scenario.get('sl')} | TP1: ${scenario.get('tp1')} | TP2: ${scenario.get('tp2')}\n"
        f"Mgmt     : {scenario.get('partial_rule')}\n"
        f"Inval    : {scenario.get('invalidation_rule')}\n"
        f"Verdict  : {scenario.get('verdict')}\n"
        f"Time     : {dual['pkt']} | {dual['ny']}\n"
    )
    return send_alert(subj, body)


if __name__ == "__main__":
    load_dotenv_file()
    cfg_ok = is_configured()
    print(f"EMAIL_CONFIGURED={cfg_ok}")
    print(f"EMAIL_RECIPIENTS={','.join(recipients()) or 'NONE'}")
    if "--test" in sys.argv:
        if not cfg_ok:
            print("FAIL: Configure SMTP_USER, SMTP_APP_PASSWORD, EMAIL_TO in gold-fix/.env first.")
            sys.exit(2)
        dual = tu.format_dual_time()
        ok = send_alert(
            "[GOLD DESK TEST] Email Alert Verified",
            f"[GOLD DESK TEST] Email alert verified.\nTime: {dual['pkt']} | {dual['ny']}\nMode: SCALPER_ONLY v4.1 (REAL MONEY DISABLED)\n",
        )
        print("SEND_OK=" + str(ok))
        sys.exit(0 if ok else 1)
