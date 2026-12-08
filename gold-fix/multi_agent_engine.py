"""
multi_agent_engine.py - Parallel Multi-Agent Execution & Maker-Checker Consensus Engine
- Agent Alpha (Scout) & Agent Beta (Inspector) implement the Maker-Checker protocol
- Agent Gamma (Sentinel) monitors News & Macro in parallel
- Agent Delta (Guardian) enforces Quant Risk
- Lead Agent (Commander) aggregates consensus & emits conversational dialogue on agent_bus
"""
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, Tuple

from agent_bus import bus
from agent_scout import scout
from agent_inspector import inspector
import agent_1_session_news as a1
import agent_2_usd_gate as a2
import agent_3_smc_structure as a3
import agent_4_quant_risk as a4
import gold_config as cfg


def run_sentinel_worker(source, side: str, now, ignore_time: bool, calendar_path: str) -> Tuple[dict, dict]:
    """Worker 1: Macro & Session Sentinel"""
    rep1 = a1.check_session(now) if not ignore_time else {"blocked": False, "in_killzone": True, "name": "DEMO", "reason": "DEMO ignore-time"}
    news_res = a1.check_news(now, calendar_path) if not ignore_time else {"blocked": False, "reason": "DEMO ignore-time"}
    sentinel_res = {"passed": not rep1["blocked"] and not news_res["blocked"], "session": rep1, "macro_news": news_res}

    # Dialogue from Sentinel
    sess_name = rep1.get("name", "OFF-SESSION")
    kz_status = "Killzone Active" if rep1.get("in_killzone") else "Off-Killzone"
    news_status = "News Safe" if not news_res.get("blocked") else f"News Blackout ({news_res.get('reason')})"

    bus.post(
        sender="SENTINEL",
        recipient="COMMANDER",
        msg_type="MACRO_STATUS",
        payload=sentinel_res,
        dialogue_urdu=f"Sentinel Report: Session {sess_name} ({kz_status}) | {news_status}."
    )

    # Agent 2 USD Gate & Yield
    rep2 = a2.run_agent_2(source, side)
    yield_desc = rep2.get("yield_info", {}).get("yield_desc", "")
    if yield_desc:
        bus.post(
            sender="SENTINEL",
            recipient="COMMANDER",
            msg_type="YIELD_UPDATE",
            payload=rep2,
            dialogue_urdu=f"Macro Confluence: {yield_desc}."
        )

    return sentinel_res, rep2


def run_structure_scout_inspector_worker(source, side: str, in_kz: bool, sess_name: str) -> Tuple[dict, dict]:
    """Worker 2: Pattern Scout (Maker) + Quality Inspector (Checker)"""
    m15 = source.get_rates("M15", cfg.M15_BARS)
    h1 = source.get_rates("H1", cfg.H1_BARS)
    if not m15 or not h1:
        return {"data_ok": False, "data_reason": "M15/H1 data feed nahi mila"}, {}

    atr_1h = a3.atr(h1["high"], h1["low"], h1["close"], cfg.ATR_PERIOD)

    # 1. Scout discovers patterns (Maker)
    proposals = scout.scout_patterns(source, side, m15, h1, atr_1h)

    # 2. Inspector verifies patterns (Checker)
    inspection = inspector.audit_proposals(source, side, proposals, m15, h1, atr_1h)

    # Full Agent 3 structure computation
    rep3 = a3.run_agent_3(source, side, in_killzone=in_kz, session_name=sess_name)
    rep3["maker_proposals"] = proposals
    rep3["checker_inspection"] = inspection

    return rep3, inspection


def run_multi_agent_cycle(source, side: str, now=None, ignore_time=False, calendar_path=None) -> Dict[str, Any]:
    """
    Executes all agents in parallel, conducts consensus vote, and publishes real-time dialogue.
    """
    start_t = time.time()

    # Step 1: Run Sentinel & Structure Scout/Inspector in parallel
    with ThreadPoolExecutor(max_workers=2) as executor:
        f_sentinel = executor.submit(run_sentinel_worker, source, side, now, ignore_time, calendar_path)
        # Pre-fetch session name for worker 2
        f_struct = executor.submit(run_structure_scout_inspector_worker, source, side, True, "NEW YORK")

        (rep1, rep2) = f_sentinel.result()
        (rep3, inspection) = f_struct.result()

    # Step 2: Agent Delta (Quant Risk Guardian)
    rep4 = {"risk_pass": False, "status_reason": "Structure data nahi mila"}
    if rep3.get("data_ok"):
        rep4 = a4.run_agent_4(source, side, rep3)
        if rep4.get("risk_pass"):
            bus.post(
                sender="GUARDIAN",
                recipient="COMMANDER",
                msg_type="RISK_AUDIT_PASS",
                payload=rep4,
                dialogue_urdu=f"Guardian Risk Check: SL ${rep4.get('sl')} ({rep4.get('sl_distance')} pts) | Lot: {rep4.get('lot')} | Risk: ${rep4.get('risk_usd')} (Allowed: ${rep4.get('allowed_risk_usd')}) - PASS OK!"
            )
        else:
            bus.post(
                sender="GUARDIAN",
                recipient="COMMANDER",
                msg_type="RISK_AUDIT_FAIL",
                payload=rep4,
                dialogue_urdu=f"Guardian Risk Warning: {rep4.get('status_reason')}."
            )

    # Step 3: Lead Agent (Commander) Consensus Synthesis
    hard, confirm = [], []
    sess_name = rep1.get("session", {}).get("name", "")
    allowed_sess = getattr(cfg, "ALLOWED_SESSIONS", None)
    if allowed_sess and sess_name not in allowed_sess and sess_name != "DEMO":
        confirm.append(f"Session {sess_name} allowed list mein nahi")

    if not rep1.get("passed"):
        if rep1["session"]["blocked"]:
            hard.append(rep1["session"]["reason"])
        if rep1["macro_news"]["blocked"]:
            hard.append(rep1["macro_news"]["reason"])

    if not rep3.get("data_ok"):
        hard.append(rep3.get("data_reason", "Data nahi mila"))
    else:
        if not rep3.get("trend_ok"):
            confirm.append(f"4H trend {rep3.get('trend_4h')} - {side} ke mutabiq nahi")
        if not rep3.get("sweep_reclaimed"):
            confirm.append(rep3.get("sweep_reason", "Liquidity sweep nahi"))
        elif not rep3.get("mss_confirmed"):
            confirm.append(rep3.get("mss_reason", "CHoCH / MSS break nahi"))

    if rep3.get("data_ok") and rep3.get("tradable") and not rep4.get("risk_pass"):
        hard.append(rep4.get("status_reason", "Risk reject"))

    approved = not hard and not confirm and rep3.get("tradable", False) and rep4.get("risk_pass", False)

    if approved:
        decision_tag = f"APPROVED {rep3.get('grade', 'GRADE A')}"
        bus.post(
            sender="COMMANDER",
            recipient="BROADCAST",
            msg_type="TRADE_APPROVED",
            payload={"side": side, "entry": rep4.get("entry"), "sl": rep4.get("sl"), "tp1": rep4.get("tp1")},
            dialogue_urdu=f"🔥 ALL AGENTS CONSENSUS APPROVED! Side: {side} @ ${rep4.get('entry')} | SL: ${rep4.get('sl')} | TP1: ${rep4.get('tp1')} (R:R {rep4.get('net_rr_tp1')}x)"
        )
    elif not hard:
        decision_tag = "WAIT: " + "; ".join(confirm)
        bus.post(
            sender="COMMANDER",
            recipient="BROADCAST",
            msg_type="CONSENSUS_WAIT",
            payload={"confirm": confirm},
            dialogue_urdu=f"Commander Desk State: WAIT ({'; '.join(confirm[:2])}). Tamam agents ready hain, trigger level ka intezar hai."
        )
    else:
        decision_tag = "BLOCKED: " + "; ".join(hard + confirm)

    latency_ms = int((time.time() - start_t) * 1000)

    return {
        "symbol": getattr(source, "symbol", "XAUUSD"),
        "side": side,
        "approved": approved,
        "decision": decision_tag,
        "grade": rep3.get("grade") if approved else "GRADE B",
        "hard_failures": hard,
        "confirm_failures": confirm,
        "agent_1": rep1,
        "agent_2": rep2,
        "agent_3": rep3,
        "agent_4": rep4,
        "maker_proposals": rep3.get("maker_proposals"),
        "checker_inspection": inspection,
        "latency_ms": latency_ms,
        "key": f"{side}:{rep3.get('sweep_bar_time')}",
        "is_demo": bool(getattr(source, "is_demo", False)),
        "lessons": {"block": [], "warn": [], "flip": []}
    }

