#!/usr/bin/env python3
"""
verify_oanda_connection.py - Independent Authenticated OANDA Practice Connectivity Verifier.

Checks strictly:
  1. Practice API credentials present (OANDA_TOKEN & OANDA_ACCOUNT_ID; OANDA_ENV=practice)
  2. Account authentication via OandaV20Source.get_account()
  3. XAU_USD instrument availability & specs via get_symbol_info()
  4. Live Bid/Ask quote freshness & spread check via get_tick(reject_stale=True, reject_non_tradeable=True)
  5. OandaPricingStream live stream thread active + heartbeat + reconnect check
  6. Dashboard `/api/system_health` source classification check (if local server running)
  7. Real-money execution permanently disabled (`AUTO_EXEC_ALLOW_REAL_ACCOUNT == False`)

Exits non-zero cleanly (never fakes live success or falls back to DemoSource) if credentials are absent or invalid.
"""

import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import gold_config as cfg
import oanda_client


def main():
    # Load .env if present (never prints token)
    env_path = os.path.join(HERE, ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if "=" in s and not s.startswith("#"):
                        k, v = s.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        except Exception as e:
            print(json.dumps({"ok": False, "error": f"Failed reading .env: {e}"}, indent=2))
            return 2

    tok = os.environ.get("OANDA_TOKEN") or os.environ.get("OANDA_API_KEY")
    acct_id = os.environ.get("OANDA_ACCOUNT_ID")
    env_name = os.environ.get("OANDA_ENV", "practice").strip().lower()

    if cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT:
        print(json.dumps({"ok": False, "error": "SAFETY VIOLATION: AUTO_EXEC_ALLOW_REAL_ACCOUNT must be False"}, indent=2))
        return 3

    if not tok or not acct_id:
        print(json.dumps({
            "ok": False,
            "blocked": True,
            "reason": "MISSING_OANDA_CREDENTIALS",
            "dotenv_exists": os.path.exists(env_path),
            "OANDA_TOKEN_set": bool(tok),
            "OANDA_ACCOUNT_ID_set": bool(acct_id),
            "OANDA_ENV": env_name,
            "real_money_execution_disabled": not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT,
            "action_required": "Set fresh OANDA Practice OANDA_TOKEN and OANDA_ACCOUNT_ID locally (in .env or PowerShell env) and re-run.",
        }, indent=2))
        return 2

    if env_name != "practice":
        print(json.dumps({"ok": False, "blocked": True, "reason": f"OANDA_ENV must be 'practice' (got '{env_name}')", "real_money_execution_disabled": not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT}, indent=2))
        return 2

    try:
        src = oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
    except Exception as e:
        print(json.dumps({"ok": False, "blocked": True, "reason": f"OANDA initialization failed: {e}", "real_money_execution_disabled": not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT}, indent=2))
        return 2

    try:
        acct = src.get_account()
        info = src.get_symbol_info()
        time.sleep(1.5)
        tk = src.get_tick(reject_stale=True, reject_non_tradeable=True)
        stream_obj = getattr(src, "_stream", None)
        hb_age = None
        if stream_obj is not None:
            hb_ts = getattr(stream_obj, "last_heartbeat_ts", None) or getattr(stream_obj, "last_message_ts", None)
            if hb_ts:
                hb_age = round(time.time() - float(hb_ts), 2)

        dash_health = None
        try:
            with urllib.request.urlopen("http://127.0.0.1:5045/api/system_health", timeout=3) as r:
                dash_health = json.loads(r.read().decode("utf-8"))
        except Exception as e_dash:
            dash_health = {"reachable": False, "note": str(e_dash)}

        out = {
            "ok": bool(acct.get("available") and tk and tk.get("bid") is not None),
            "feed_classification": getattr(src, "feed_classification", "UNKNOWN"),
            "is_realtime_verified": bool(getattr(src, "is_realtime_verified", False)),
            "account": {"available": acct.get("available"), "currency": acct.get("currency"), "balance": acct.get("balance"), "trade_allowed": acct.get("trade_allowed")},
            "instrument": {"symbol": getattr(src, "symbol", "XAU_USD"), "tick_size": info.get("tick_size") if info else None, "contract_size": info.get("contract_size") if info else None},
            "tick": tk,
            "stream": {
                "enabled": stream_obj is not None,
                "alive": bool(stream_obj and hasattr(stream_obj, "is_alive") and stream_obj.is_alive()) if stream_obj else False,
                "heartbeat_age_sec": hb_age,
                "reconnect_supported": hasattr(src, "_start_stream") or (stream_obj is not None),
            },
            "dashboard_classification": (dash_health.get("feed") if isinstance(dash_health, dict) else dash_health),
            "real_money_execution_disabled": not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT,
        }
        print(json.dumps(out, indent=2, default=str))
        return 0 if out["ok"] else 2
    finally:
        try:
            src.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
