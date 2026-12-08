"""
10-Role Shadow Pre-Signal Validation Committee + Advisory-Separated Architecture
+ Real Local Ollama Execution + Autonomous Incident Self-Healing Analyzer.

Ablation-Validated Policy Separation:
- HARD VETOES (safety & verified requirements): emergency stop, fail-closed news blackout,
  spread > MAX_SPREAD_USD, stale quote, invalid SL/TP risk geometry, missing MTF/RVOL15.
- ADVISORY ROLES (logged for learning, NEVER cut valid early displacement breakouts):
  Role 1 ADX intensity, Role 5 wick/exhaustion caution, Role 8 memory note, Role 9 Devil's Advocate.
"""
from __future__ import annotations

import sys

from paths import GOLD_FIX_DIR

if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import gold_config as cfg
from llm_client import LLMClient
from memory_store import MemoryStore


def run_shadow_committee(
    candidate: dict | None,
    market_ctx: dict,
    *,
    memory_store: MemoryStore | None = None,
    llm_client: LLMClient | None = None,
    run_mode: str = "SHADOW",
    allow_llm_network: bool = True,
    advisory_mode: bool = True,
) -> dict:
    """Evaluate all 10 roles on a candidate (or clean NO_SIGNAL when candidate is None)."""
    real_money_enabled = bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False))
    assert not real_money_enabled, "Invariant breach: real-money execution permanently disabled!"

    strategy_id = str((candidate or {}).get("strategy") or market_ctx.get("strategy_id") or "S1_M5_DISP_ACTIVE")
    symbol = str(market_ctx.get("symbol") or "XAUUSD")

    if not candidate:
        out = {
            "baseline_signal": False,
            "forced_signal": False,
            "shadow_action": "NO_SIGNAL",
            "qa_verdict": "NO_CANDIDATE",
            "engine_mode": "DETERMINISTIC_FAST_PATH",
            "reason": "No baseline candidate emitted; shadow AI never forces entries.",
            "role_scores": {},
            "devils_advocate": {"adverse_risk_score": 0.0, "risks": []},
            "real_money_execution_disabled": True,
        }
        if memory_store is not None:
            vid = memory_store.record_validation(
                run_mode=run_mode,
                strategy_id=strategy_id,
                side=None,
                symbol=symbol,
                entry_price=None,
                sl_price=None,
                tp_price=None,
                baseline_signal=False,
                shadow_action=out["shadow_action"],
                engine_mode=out["engine_mode"],
                role_scores={},
                devils_advocate=out["devils_advocate"],
                qa_verdict=out["qa_verdict"],
                reason=out["reason"],
            )
            memory_store.record_qa_verdict(validation_id=vid, verdict=out["qa_verdict"], min_rr_ok=True, invariant_ok=True, notes=out["reason"])
        return out

    side = str(candidate.get("side") or "").upper()
    entry = float(candidate["entry"])
    sl = float(candidate["sl"])
    tp = float(candidate.get("tp2") or candidate.get("tp1") or candidate.get("tp") or 0.0)
    risk = abs(entry - sl)
    reward = abs(tp - entry)
    gross_rr = (reward / risk) if risk > 0 else 0.0

    spread = float(market_ctx.get("spread") if market_ctx.get("spread") is not None else 0.30)
    tick_age_sec = float(market_ctx.get("tick_age_sec") if market_ctx.get("tick_age_sec") is not None else 0.5)
    atr_1h = float(market_ctx.get("atr_1h") or 15.0)
    adx_1h = float(market_ctx.get("adx_1h") or 22.0)
    h1_trend = str(market_ctx.get("h1_trend") or "NEUTRAL").upper()
    h4_trend = str(market_ctx.get("h4_trend") or "NEUTRAL").upper()
    rvol15 = float(candidate.get("rvol15") or market_ctx.get("rvol15") or 1.0)
    eff5 = float(candidate.get("eff5") or market_ctx.get("eff5") or 0.6)
    body5 = float(candidate.get("body5") or market_ctx.get("body5") or 2.0)
    news_blocked = bool(market_ctx.get("news_blocked", False))
    emergency_stop = bool(market_ctx.get("emergency_stop", False))
    is_active_session = bool(market_ctx.get("is_active_session", True))

    max_spread = float(getattr(cfg, "MAX_SPREAD_USD", 0.80))
    max_tick_age = float(getattr(cfg, "MAX_TICK_AGE_SEC", 20.0))

    # Role 1: Market Regime Agent (Advisory per ablation study — early breakouts emerge from low ADX)
    r1_advisory_ok = adx_1h >= 16.0 and atr_1h >= 4.0
    r1_score = min(1.0, max(0.35, adx_1h / 35.0))

    # Role 2: SMC & MTF Structure Agent (Hard requirement: H4 aligned OR H4=NEUTRAL + H1 aligned)
    aligned_h1 = (side == "BUY" and h1_trend == "BULL") or (side == "SELL" and h1_trend == "BEAR")
    aligned_h4 = (side == "BUY" and h4_trend == "BULL") or (side == "SELL" and h4_trend == "BEAR")
    h4_neutral_fallback = (h4_trend == "NEUTRAL" and aligned_h1)
    r2_ok = aligned_h4 or h4_neutral_fallback
    r2_score = 1.0 if (aligned_h4 and aligned_h1) else (0.80 if h4_neutral_fallback else 0.2)

    # Role 3: Liquidity & Tick-Volume Proxy Agent
    r3_ok = rvol15 >= 1.0
    r3_score = min(1.0, rvol15 / 1.5) if rvol15 > 0 else 0.0

    # Role 4: Session & Macro/News Agent
    r4_ok = (not news_blocked) and is_active_session
    r4_score = 1.0 if r4_ok else 0.0

    # Role 5: Early Entry Intelligence Agent (Advisory caution on extreme exhaustion)
    exhaustion = body5 > (2.0 * atr_1h) or eff5 < 0.42
    r5_advisory_ok = (eff5 >= 0.48) and (not exhaustion)
    r5_score = round(min(1.0, eff5) * (0.55 if exhaustion else 1.0), 3)

    # Role 6: Execution Feasibility & Spread/Slippage Agent (Hard safety check)
    cost_est = spread + 0.37
    cost_to_risk = (cost_est / risk) if risk > 0 else 1.0
    r6_ok = (spread <= max_spread) and (tick_age_sec <= max_tick_age) and (cost_to_risk <= 0.35)
    r6_score = round(max(0.0, 1.0 - cost_to_risk * 1.5), 3) if (spread <= max_spread and tick_age_sec <= max_tick_age) else 0.0

    # Role 7: Risk & Position Sizing Invariants (Hard safety check)
    geometry_ok = ((side == "BUY" and sl < entry < tp) or (side == "SELL" and tp < entry < sl))
    stop_ok = (1.50 <= risk <= max(30.0, 1.5 * atr_1h))
    rr_ok = gross_rr >= 1.35
    r7_ok = (not emergency_stop) and geometry_ok and stop_ok and rr_ok
    r7_score = round(min(1.0, gross_rr / 2.2), 3) if r7_ok else 0.0

    # Role 8: Lesson-Memory & Mistake-Prevention Agent
    past_incidents = memory_store.get_recent_incidents(limit=8) if memory_store else []
    h4_warmup_active = any(i.get("incident_code") == "H4_WARMUP_DEFICIT" for i in past_incidents)
    r8_notes = []
    if h4_warmup_active and h4_trend == "NEUTRAL":
        r8_notes.append("H4<200 active; relying on H1 EMA20/50 fallback (verified positive IS).")
    if not r1_advisory_ok:
        r8_notes.append("Ablation note: low-ADX early displacement kept allowed (advisory only).")
    r8_score = 0.85 if not r8_notes else 0.72

    # Role 9: Pre-Signal Devil's Advocate / Contrarian Agent (Advisory unless real LLM highlights structural error)
    risks = []
    adverse = 0.0
    if h4_trend == "NEUTRAL":
        adverse += 0.12
        risks.append("4H trend NEUTRAL; using verified H1 EMA20/50 alignment.")
    elif not aligned_h4:
        adverse += 0.45
        risks.append(f"Counter-4H setup ({side} vs H4={h4_trend}).")
    if rvol15 < 1.15:
        adverse += 0.15
        risks.append(f"Moderate RVOL15 ({rvol15:.2f}x < 1.15x).")
    if cost_to_risk > 0.25:
        adverse += 0.20
        risks.append(f"Friction ratio {cost_to_risk * 100:.1f}% of SL risk.")
    if exhaustion:
        adverse += 0.25
        risks.append("Potential impulse exhaustion (>2.0x ATR1H or low candle efficiency).")
    if not r4_ok:
        adverse += 0.50
        risks.append("Outside active session or news blackout active.")

    adverse_score = round(min(1.0, adverse), 3)
    engine_mode = "DETERMINISTIC_SHADOW_ENGINE"
    llm_note = "Advisory adversarial synthesis (ablation-calibrated)."
    llm_metrics = {}

    if llm_client is not None and allow_llm_network:
        res = llm_client.chat_with_tools(
            [
                {"role": "system", "content": "You are Role 9 Devil's Advocate for XAU/USD. Summarize counter-risks in 1 concise sentence."},
                {"role": "user", "content": f"Strat={strategy_id} Side={side} Entry={entry:.2f} SL={sl:.2f} TP={tp:.2f} H4={h4_trend} H1={h1_trend} ADX={adx_1h:.1f} RVOL={rvol15:.2f} Risks={risks}"},
            ],
            allow_network=True,
            num_predict=80,
        )
        engine_mode = res.get("engine_mode", "DETERMINISTIC_SHADOW_ENGINE")
        if res.get("content"):
            llm_note = str(res["content"])[:280]
        llm_metrics = {"gen_tok_s": res.get("gen_tok_s"), "latency_ms": res.get("latency_ms")}

    devils_advocate = {
        "adverse_risk_score": adverse_score,
        "risks": risks,
        "critique": llm_note,
        "llm_metrics": llm_metrics,
    }

    role_scores = {
        "role_1_market_regime_advisory": {"advisory_ok": r1_advisory_ok, "score": round(r1_score, 3), "adx_1h": round(adx_1h, 2)},
        "role_2_smc_mtf_structure": {"pass": r2_ok, "score": round(r2_score, 3), "h4": h4_trend, "h1": h1_trend},
        "role_3_liquidity_tick_proxy": {"pass": r3_ok, "score": round(r3_score, 3), "rvol15": round(rvol15, 2)},
        "role_4_session_macro_news": {"pass": r4_ok, "score": r4_score, "news_blocked": news_blocked, "active_session": is_active_session},
        "role_5_early_entry_advisory": {"advisory_ok": r5_advisory_ok, "score": r5_score, "eff5": round(eff5, 3), "exhaustion": exhaustion},
        "role_6_execution_feasibility": {"pass": r6_ok, "score": r6_score, "spread": spread, "tick_age_sec": tick_age_sec, "cost_to_risk": round(cost_to_risk, 3)},
        "role_7_risk_invariants": {"pass": r7_ok, "score": r7_score, "risk_usd": round(risk, 2), "gross_rr": round(gross_rr, 2)},
        "role_8_lesson_memory": {"pass": True, "score": r8_score, "notes": r8_notes},
    }

    # Role 10: Independent Supervisor & QA Gatekeeper
    hard_invariant_ok = r4_ok and r6_ok and r7_ok and r2_ok and r3_ok
    if advisory_mode:
        approved = hard_invariant_ok
    else:
        approved = hard_invariant_ok and r1_advisory_ok and r5_advisory_ok and (adverse_score < 0.60)

    shadow_action = "APPROVED_SHADOW" if approved else "VETOED_SHADOW"
    qa_verdict = "PASS_SHADOW_GATE" if approved else "FAIL_QA_VETO"
    veto_reasons = []
    if not (r4_ok and r6_ok and r7_ok):
        veto_reasons.append("Hard execution/risk/session invariant failed")
    if not r2_ok:
        veto_reasons.append("MTF structure alignment missing")
    if not r3_ok:
        veto_reasons.append("Volume proxy RVOL15 < 1.0x")
    if not advisory_mode:
        if not r1_advisory_ok:
            veto_reasons.append(f"Weak regime intensity (ADX={adx_1h:.1f} < 16 or ATR1H={atr_1h:.1f} < 4)")
        if not r5_advisory_ok:
            veto_reasons.append("Weak candle efficiency or exhaustion bar")
        if adverse_score >= 0.60:
            veto_reasons.append(f"Devil's Advocate adverse risk too high ({adverse_score:.2f} >= 0.60)")
    reason = " | ".join(veto_reasons) if veto_reasons else "Hard invariants & validated MTF/volume gates passed (advisory risks logged)."

    if memory_store is not None:
        vid = memory_store.record_validation(
            run_mode=run_mode,
            strategy_id=strategy_id,
            side=side,
            symbol=symbol,
            entry_price=entry,
            sl_price=sl,
            tp_price=tp,
            baseline_signal=True,
            shadow_action=shadow_action,
            engine_mode=engine_mode,
            role_scores=role_scores,
            devils_advocate=devils_advocate,
            qa_verdict=qa_verdict,
            reason=reason,
        )
        memory_store.record_qa_verdict(validation_id=vid, verdict=qa_verdict, min_rr_ok=rr_ok, invariant_ok=(r4_ok and r6_ok and r7_ok), notes=reason)

    return {
        "baseline_signal": True,
        "forced_signal": False,
        "strategy_id": strategy_id,
        "side": side,
        "shadow_action": shadow_action,
        "qa_verdict": qa_verdict,
        "engine_mode": engine_mode,
        "reason": reason,
        "role_scores": role_scores,
        "devils_advocate": devils_advocate,
        "real_money_execution_disabled": True,
    }


INCIDENT_PLAYBOOKS = {
    "H4_WARMUP_DEFICIT": {
        "severity": "MEDIUM",
        "component": "agent_3_smc_structure / forward_test.py",
        "root_cause": "Biquote REST window supplies <200 H4 bars; Track A requires 200 for EMA200 while S1_M5_DISP_ACTIVE uses H1 EMA20/EMA50 fallback.",
        "action": "Accumulate genuine H4 closed bars in gold_desk.db (~80 trading hours to reach 200); never fabricate bars; isolate Track A message from S1 WAIT logs.",
        "modifies_risk_gates": False,
    },
    "BIQUOTE_WS_DISCONNECT": {
        "severity": "HIGH",
        "component": "biquote_client.py",
        "root_cause": "WebSocket stream closed or ping timed out.",
        "action": "Fallback seamlessly to REST tick polling, execute WS reconnect + resubscribe, fail closed if tick age exceeds MAX_TICK_AGE_SEC.",
        "modifies_risk_gates": False,
    },
    "CALENDAR_STALE": {
        "severity": "HIGH",
        "component": "agent_1_session_news.py / advanced_desk_engine.py",
        "root_cause": "Economic calendar CSV/JSON stale or unrefreshable.",
        "action": "Refresh official calendar cache; if refresh fails or file stale, stay FAIL-CLOSED (news_blocked=True).",
        "modifies_risk_gates": False,
    },
    "RVOL_DROUGHT": {
        "severity": "LOW",
        "component": "agent_scalper.py",
        "root_cause": "Asian/rollover tick volume below 1.0x relative threshold.",
        "action": "Hold WAIT cleanly; never lower RVOL15 < 1.0x just to force entries.",
        "modifies_risk_gates": False,
    },
}


def investigate_incident(incident_code: str, evidence: dict, *, memory_store: MemoryStore | None = None) -> dict:
    playbook = INCIDENT_PLAYBOOKS.get(
        incident_code,
        {
            "severity": "MEDIUM",
            "component": "unknown",
            "root_cause": f"Unclassified operational anomaly ({incident_code}).",
            "action": "Collect diagnostic snapshot, keep fail-closed safety guards intact, escalate for engineering review.",
            "modifies_risk_gates": False,
        },
    )
    prior_matches = memory_store.get_recent_incidents(incident_code=incident_code, limit=5) if memory_store else []
    verified_safe = not bool(playbook.get("modifies_risk_gates", True))
    proposal = {
        "action": playbook["action"],
        "modifies_risk_gates": playbook["modifies_risk_gates"],
        "requires_human_approval_for_prod_edit": True,
        "prior_occurrences_in_memory": len(prior_matches),
        "evidence": evidence,
    }
    summary = f"Incident {incident_code} investigated across {playbook['component']}."
    incident_id = None
    if memory_store is not None:
        incident_id = memory_store.record_incident(
            incident_code=incident_code,
            severity=playbook["severity"],
            component=playbook["component"],
            summary=summary,
            root_cause=playbook["root_cause"],
            proposal=proposal,
            verified_safe=verified_safe,
        )
    return {
        "incident_id": incident_id,
        "incident_code": incident_code,
        "severity": playbook["severity"],
        "component": playbook["component"],
        "root_cause": playbook["root_cause"],
        "proposal": proposal,
        "verified_safe": verified_safe,
    }
