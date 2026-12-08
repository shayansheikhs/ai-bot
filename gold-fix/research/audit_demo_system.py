#!/usr/bin/env python3
"""
Phase A: Comprehensive Demo-Data Audit of Existing Gold Quant Desk (Zero Live Contamination)
Tests:
  1. 9-Agent Coordinator (BUY & SELL) on DemoSource scenarios ('bull_setup', 'random')
  2. Real Agent Votes, Flow Audit, ICT Strategy, Liquidity, Quant Risk, Macro & Inspector
  3. live_entry_scanner v4.0 Fast Evaluator & Plan Builder
  4. performance_tracker outcome recording & attribution on temporary CSV
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import gold_coordinator as coord
import live_entry_scanner as les
import performance_tracker as pt
import agent_scalper
from mt5_client import DemoSource


def audit_demo_coordinator():
    print("=== 1. DEMO COORDINATOR AUDIT (9 AGENTS + REAL VOTES) ===")
    issues = []
    for scenario in ("bull_setup", "random"):
        src = DemoSource(seed=7, scenario=scenario)
        src.diag_disabled = True
        for side in ("BUY", "SELL"):
            res = coord.audit_trade_setup(src, side, ignore_time=True)
            votes = res.get("agent_votes") or {}
            a3 = res.get("agent_3") or {}
            a4 = res.get("agent_4") or {}
            ict = res.get("ict_strategy") or {}
            flow = res.get("flow_audit") or {}
            insp = a3.get("checker_inspection") or {}
            liq = res.get("liquidity_audit") or {}

            required_votes = {"SENTINEL", "MACRO_YIELD", "SMC_STRUCTURE", "QUANT_RISK", "INSPECTOR", "LIQUIDITY", "FLOW_MASTER", "ICT_STRATEGIST"}
            missing_v = required_votes - set((votes.get("votes") or {}).keys())
            if missing_v:
                issues.append(f"{scenario}/{side}: missing agent_votes keys {missing_v}")

            print(
                f"  [{scenario:10s} | {side:4s}] approved={str(res.get('approved')):5s} "
                f"grade={str(res.get('grade')):8s} score={ict.get('score')} "
                f"votes_pass={votes.get('pass_count')}/8 ({votes.get('consensus_pct')}%) "
                f"vetos={votes.get('veto_agents')} cvd_pass={flow.get('cvd_pass')}"
            )
            if scenario == "bull_setup" and side == "BUY" and not res.get("approved"):
                issues.append(f"bull_setup/BUY NOT approved: {res.get('decision')}")
            if not insp:
                issues.append(f"{scenario}/{side}: checker_inspection missing")
            if not liq:
                issues.append(f"{scenario}/{side}: liquidity_audit missing")

    return issues


def audit_v3_fast_scanner_demo():
    print("\n=== 2. V3/V4 FAST SCANNER & PLAN BUILDER AUDIT ===")
    issues = []
    src = DemoSource(seed=42, scenario="bull_setup")
    src.diag_disabled = True
    tk = src.get_tick() or {}
    bid, ask = tk.get("bid"), tk.get("ask")
    if bid is None or ask is None:
        issues.append("DemoSource tick bid/ask missing")
    t4h, atr1h = les.compute_trend_4h_and_atr(src)
    m15 = src.get_rates("M15", 25)
    rvol = les.compute_rvol_15m(m15)
    plan_sell = les.build_v3_plan("SELL", bid + 3.0, bid - 3.0, bid - 2.5, bid + 10.0, max(atr1h, 12.0), bid, ask)
    plan_buy = les.build_v3_plan("BUY", ask + 3.0, ask - 3.0, ask + 2.5, ask - 10.0, max(atr1h, 12.0), bid, ask)
    ev = les.evaluate_v3_fast_signal(src)
    sc = agent_scalper.evaluate_scalper_signal(src, ignore_time=True)
    sn = les.get_session_and_news_status()
    print(f"  Demo Tick Bid={bid} Ask={ask} | 4H={t4h} ATR1H={atr1h:.2f} RVOL15={rvol}")
    print(f"  Session={sn['session_name']} Blocked={sn['blocked']} | Eval={bool(ev)} | ScalperCleanRun={sc is None or sc.get('approved')}")
    print(f"  Plan SELL={plan_sell}")
    print(f"  Plan BUY ={plan_buy}")
    if plan_sell is None or plan_buy is None:
        issues.append(f"build_v3_plan returned None on clean ATR setup (sell={plan_sell}, buy={plan_buy})")
    return issues


def audit_performance_tracker_temp():
    print("\n=== 3. PERFORMANCE TRACKER & LEARNING LOOP AUDIT (TEMP CSV) ===")
    issues = []
    with tempfile.TemporaryDirectory() as tmp:
        sig_csv = os.path.join(tmp, "signals_log.csv")
        learn_csv = os.path.join(tmp, "learn.csv")
        loss_csv = os.path.join(tmp, "loss.csv")
        with open(sig_csv, "w", encoding="utf-8") as f:
            f.write("ts_utc,symbol,side,grade,entry,sl,tp1,tp2,lot,risk_usd,key,status,reason\n")
            f.write("2026-12-01 10:00:00,XAUUSD,SELL,V3_M5_SNIPER,3610.0,3620.0,3595.0,3585.0,0.01,10.0,K1,WIN_TP1,ok\n")
            f.write("2026-12-01 12:00:00,XAUUSD,BUY,V3_M5_SNIPER,3600.0,3590.0,3615.0,3625.0,0.01,10.0,K2,LOSS_SL,sl\n")
            f.write("2026-12-01 14:00:00,XAUUSD,SELL,V3_STAIR_BEAR,3605.0,3615.0,3590.0,3580.0,0.01,10.0,K3,WIN_TP1,ok\n")
        rep = pt.compute_performance_report(csv_path=sig_csv)
        ok = pt.record_v3_outcome_to_learning(
            {"ts_utc": "2026-12-01 15:00:00", "key": "K4", "side": "SELL", "grade": "V3_M5_SNIPER", "entry": 3600.0, "sl": 3610.0, "tp1": 3585.0, "tp2": 3575.0},
            "LOSS_SL",
            learning_log_path=learn_csv,
            loss_log_path=loss_csv,
        )
        print(f"  Overall={rep['overall']} | Drift={rep['drift_status']} | LearningWriteOK={ok}")
        if rep["overall"]["total_closed"] != 3 or rep["overall"]["wins"] != 2 or not ok:
            issues.append(f"performance_tracker mismatch: {rep}")
        if not os.path.exists(learn_csv) or not os.path.exists(loss_csv):
            issues.append("learning or loss csv not created")
    return issues


def main():
    all_issues = []
    all_issues.extend(audit_demo_coordinator())
    all_issues.extend(audit_v3_fast_scanner_demo())
    all_issues.extend(audit_performance_tracker_temp())
    print("\n=== DEMO AUDIT VERDICT ===")
    if all_issues:
        print(f"ISSUES FOUND ({len(all_issues)}):")
        for it in all_issues:
            print("  -", it)
        sys.exit(1)
    else:
        print("ALL DEMO SYSTEM AUDITS PASSED WITH ZERO ISSUES!")


if __name__ == "__main__":
    main()
