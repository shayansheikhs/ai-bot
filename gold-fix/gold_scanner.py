#!/usr/bin/env python3
"""
Gold live scanner.
  python gold_scanner.py                # MT5 se live, har 60 sec scan
  python gold_scanner.py --once         # ek baar scan
  python gold_scanner.py --demo --once  # synthetic data (MT5 ke baghair test)
  python gold_scanner.py --demo --scenario bull_setup --once
"""
import argparse
import json
import os
import time

import agent_scalper
import alerts_telegram
import gold_config as cfg
import gold_coordinator as coord
import production_policy as pp
from mt5_client import MT5Source, DemoSource, LiveWebSource, make_web_source, gate_audit


def telegram(text):
    alerts_telegram.send_alert(text)


def scan_once(source, ignore_time=False, verbose=True, production_config=None):
    # Active open signals ka outcome update karo (TP1 / TP2 / BE / SL)
    try:
        updated = coord.update_journal_outcomes(source)
        if updated and verbose:
            print(f"  [Journal] {updated} open signals updated with live outcome")
    except Exception:
        pass
    prod_cfg = pp.get_production_config(production_config)
    results = [
        gate_audit(source, coord.audit_trade_setup(source, s, ignore_time=ignore_time, production_config=prod_cfg))
        for s in ("BUY", "SELL")
    ]
    if verbose:
        for r in results:
            print(f"  {r['side']:4}  {r['decision']}")

    candidates = []
    if pp.is_scalper_actionable(prod_cfg):
        try:
            sc = agent_scalper.evaluate_scalper_signal(source, ignore_time=ignore_time, production_config=prod_cfg)
            if sc:
                sc_gated = gate_audit(source, sc)
                if sc_gated.get("approved"):
                    candidates.append(sc_gated)
        except Exception:
            pass
    if pp.is_coordinator_actionable(prod_cfg):
        candidates.extend(r for r in results if r.get("approved"))

    approved = []
    for r in candidates:
        ok_act, _sid, _rsn = pp.is_signal_actionable(r, mode=prod_cfg)
        if ok_act:
            approved.append(r)

    for r in approved:
        j_path = coord.journal_for(source)
        if coord.already_logged(r["key"], journal_path=j_path):
            if verbose:
                print(f"  (signal {r['key']} pehle bhej chuka)")
            continue
        text = coord.format_signal(r)
        print(text)
        if alerts_telegram.notify_signal(r, production_config=prod_cfg):
            pass
        coord.log_signal(r, journal_path=j_path)
    return results


def main():
    cfg.load_yaml_overrides()
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="synthetic data (MT5 ke baghair)")
    ap.add_argument("--web", action="store_true", help="Real-time Live Market Web Feed")
    ap.add_argument("--biquote", action="store_true", help="Verified Free Biquote XAUUSD Feed (SignalR + REST)")
    ap.add_argument("--scenario", default="random", choices=["random", "bull_setup"])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--json", action="store_true", help="poora audit JSON print")
    args = ap.parse_args()

    env_src = (os.environ.get("GOLD_DESK_SOURCE") or "").strip().lower()
    if args.demo:
        source = DemoSource(scenario=args.scenario)
    elif args.biquote or env_src == "biquote":
        import biquote_client
        source = biquote_client.BiquoteSource(enable_stream=True)
    elif args.web or env_src == "web":
        source = make_web_source()
    elif env_src == "oanda":
        import oanda_client
        source = oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
    else:
        try:
            source = MT5Source(login=os.environ.get("MT5_LOGIN"), password=os.environ.get("MT5_PASSWORD"),
                               server=os.environ.get("MT5_SERVER"), path=os.environ.get("MT5_PATH"))
        except Exception as e:
            print(f"[MT5 Notice] MT5 Terminal connect nahi hua: {e}")
            print("[Paper Web Feed] MT5 nahi - web feed (Dukascopy spot, warna delayed GC=F) par...\n")
            source = make_web_source()
    print(f"Source: {source.name} | Symbol: {source.symbol}")
    try:
        while True:
            print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] scanning...")
            res = scan_once(source, ignore_time=args.demo)
            if args.json:
                print(json.dumps(res, indent=2, default=str))
            if args.once:
                break
            time.sleep(cfg.SCAN_INTERVAL_SEC)
    except KeyboardInterrupt:
        print("\nBand.")
    finally:
        source.shutdown()


if __name__ == "__main__":
    main()
