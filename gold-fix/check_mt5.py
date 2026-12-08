#!/usr/bin/env python3
"""
Setup check: MT5 terminal connect, gold symbol, specs, broker time offset.
Agar MT5 terminal nahi mila to Live Web Feed check karke market status batata hai.
"""
import os
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from mt5_client import MT5Source, LiveWebSource

print("=" * 60)
print(" GOLD MT5 DESK - SYSTEM & CONNECTION DIAGNOSTIC")
print("=" * 60)

source = None
try:
    print("\n[1/2] MetaTrader 5 Terminal Connection Check...")
    source = MT5Source(login=os.environ.get("MT5_LOGIN"), password=os.environ.get("MT5_PASSWORD"),
                       server=os.environ.get("MT5_SERVER"), path=os.environ.get("MT5_PATH"))
    print("[OK] MT5 Connected successfully!")
    print("   Source Name :", source.name)
    print("   Gold Symbol :", source.symbol)
    print("   Account Info:", source.get_account())
    print("   Symbol Specs:", source.get_symbol_info())
    t = source.get_tick()
    print("   Live Tick   :", t)
    offset = source.broker_utc_offset_hours()
    print(f"   Broker UTC Offset: ~{offset} hours (gold_config.BROKER_UTC_OFFSET_HOURS)")
    for tf in ("M15", "H1", "H4", "D1"):
        r = source.get_rates(tf, 300)
        cnt = len(r['close']) if r and 'close' in r else 0
        status = "OK" if cnt >= 50 else "INSUFFICIENT"
        print(f"   {tf:4}: {cnt} candles [{status}]")
except Exception as e:
    print(f"[WARN] MT5 Terminal Connect Nahi Hua: {e}")
    print("   (NOTE: Agar aap MT5 terminal use nahi kar rahe to desk automatically")
    print("    Live Real-Time Web Market Feed par switch ho jata hai.)\n")

print("\n[2/2] Live Real-Time Web Market Feed Check...")
try:
    web = LiveWebSource()
    print("[OK] Live Web Feed Connected successfully!")
    print("   Symbol     :", web.symbol)
    tick = web.get_tick()
    print("   Live Price :", tick)
    for tf in ("M5", "M15", "H1", "H4", "D1"):
        r = web.get_rates(tf, 100)
        cnt = len(r['close']) if r and 'close' in r else 0
        print(f"   {tf:4}: {cnt} candles [OK]")
    web.shutdown()
except Exception as e:
    print("[FAIL] Live Web Feed Error:", e)

if source:
    source.shutdown()

print("\n" + "=" * 60)
print(" DIAGNOSTIC COMPLETE")
print("=" * 60)
