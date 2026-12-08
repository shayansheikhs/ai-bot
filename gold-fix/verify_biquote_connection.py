#!/usr/bin/env python3
"""
verify_biquote_connection.py - Independent Non-Destructive Biquote XAUUSD Connectivity Verifier.

Exit codes:
  0 = Biquote REST + SignalR + all 7 OHLC timeframes verified AND market is OPEN & fresh.
  3 = Biquote REST + SignalR + all 7 OHLC timeframes reachable, but market is CLOSED / quote stale (fail-closed safe).
  1 = API / network / schema / timeframe verification failed.
"""

import json
import sys
import time

import biquote_client as bq
import gold_config as cfg
import production_policy as pp


def main():
    out = {
        "provider": "biquote",
        "base_url": bq.DEFAULT_BASE_URL,
        "symbol": "XAUUSD",
        "canonical_symbol": "XAU_USD",
        "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
        "production_config": pp.get_production_config(),
        "real_money_execution_disabled": not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
    }
    src = bq.BiquoteSource(enable_stream=True)
    try:
        health = src.get_health()
        out["service_health"] = {
            "status": health.get("status"),
            "timestamp": health.get("timestamp"),
            "signalR_connections": ((health.get("signalR") or {}).get("connectionCount")),
            "xauusd_subscriptions": ((health.get("signalR") or {}).get("topSymbolSubscriptions") or {}).get("XAUUSD"),
        }
        # Allow brief time for SignalR handshake & ReceiveSubscriptionState
        time.sleep(2.5)

        tick = src.get_tick()
        tf_counts = {}
        for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
            bars = src.get_rates(tf, 200)
            tf_counts[tf] = len(bars.get("close") or []) if bars else 0

        warmup = src.check_warmup()
        dq = src.data_quality_check(verify_candles=True)
        snap = src.get_status_snapshot()

        out["tick"] = tick
        out["timeframes_bars"] = tf_counts
        out["warmup"] = warmup
        out["data_quality"] = dq
        out["stream_health"] = snap.get("stream_health")
        out["connection_status"] = snap.get("connection_status")
        out["transport_mode"] = snap.get("transport_mode")
        out["ok_api_and_ohlc"] = bool(tick is not None and all(v > 0 for v in tf_counts.values()))
        out["ok_live_tradeable"] = bool(dq.get("ok"))

        print(json.dumps(out, indent=2, default=str))
        if not out["ok_api_and_ohlc"]:
            sys.exit(1)
        if not out["ok_live_tradeable"]:
            sys.exit(3)
        sys.exit(0)
    except Exception as e:
        out["ok_api_and_ohlc"] = False
        out["ok_live_tradeable"] = False
        out["error"] = str(e)
        print(json.dumps(out, indent=2, default=str))
        sys.exit(1)
    finally:
        src.shutdown()


if __name__ == "__main__":
    main()
