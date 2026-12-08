"""
Master Gold Desk Coordinator (4-agent synthesis) - master_desk_coordinator.py ka gold version.
Hard gates: session, news, USD gate, risk. Confirmation: trend + zone + sweep + MSS + RVOL.
Fail closed: kuch bhi missing ho to signal nahi.
"""
import csv
import os
import threading
from datetime import datetime, timezone, timedelta

import gold_config as cfg
import production_policy as pp
import time_utils as tu
from agent_1_session_news import run_agent_1
from agent_2_usd_gate import run_agent_2
from agent_3_smc_structure import run_agent_3
from agent_4_quant_risk import run_agent_4

HERE = os.path.dirname(os.path.abspath(__file__))
JOURNAL = os.path.join(HERE, cfg.JOURNAL_FILE)
FIELDS = ["ts_utc", "symbol", "side", "grade", "entry", "sl", "tp1", "tp2", "lot", "risk_usd", "key", "status"]


EXEC_PREFIXES = ("AUTO_EXEC_", "MANUAL_")
OPEN_STATUSES = ("SIGNAL", "PENDING", "OPEN", "EXECUTED", "AUTO_EXECUTED", "WIN_TP1")   # abhi final nahi
_journal_lock = threading.RLock()


class JournalReadError(Exception):
    pass


def journal_for(source=None, is_demo=None):
    """Live (MT5) aur demo/paper journals bilkul alag. Tests JOURNAL override karte hain."""
    default_j = os.path.join(HERE, cfg.JOURNAL_FILE)
    if JOURNAL != default_j:
        return JOURNAL
    if is_demo is None:
        is_demo = bool(getattr(source, "is_demo", False))
    return os.path.join(HERE, getattr(cfg, "DEMO_JOURNAL_FILE", "signals_demo.csv")) if is_demo else JOURNAL


def _signal_key_of(row_key):
    """AUTO_EXEC_<k> / MANUAL_<k>|<ts> -> <k> (executed trade ko uske signal se jorna)."""
    for p in EXEC_PREFIXES:
        if row_key.startswith(p):
            return row_key[len(p):].split("|")[0]
    return None


def broker_limit_check(source):
    """Asli broker deal history se daily loss / consecutive losses (MT5 par). Error = fail closed."""
    if not hasattr(source, "get_today_realized_pnl"):
        return None
    try:
        pnl, _losses, consec = source.get_today_realized_pnl()
    except Exception as e:
        return f"Broker deal history nahi mili ({e}) - fail closed"
    limit = getattr(cfg, "MAX_DAILY_LOSS_USD", 60.0)
    if pnl <= -limit:
        return f"Daily Loss Limit hit (broker P/L ${pnl:.2f}) - account safety ke liye trading band"
    if consec >= getattr(cfg, "MAX_CONSECUTIVE_LOSSES", 3):
        return f"{consec} lagataar losses (broker history) - aaj mazeed trades blocked"
    return None


def audit_trade_setup(source, side, now=None, ignore_time=False, calendar_path=None, update_outcomes=False, defer_diag=False, state_path=None, production_config=None):
    if update_outcomes:
        update_journal_outcomes(source)
    rep1 = run_agent_1(now, ignore_time, calendar_path)
    in_kz = bool(rep1.get("session", {}).get("in_killzone"))
    sess_name = rep1.get("session", {}).get("name")
    rep2 = run_agent_2(source, side)
    rep3 = run_agent_3(source, side, in_killzone=in_kz, session_name=sess_name)
    rep4 = run_agent_4(source, side, rep3) if rep3.get("data_ok") else {"risk_pass": False, "status_reason": "Risk skip: data nahi"}

    # Multi-Agent Institutional Syndicate: Scout, Inspector, Liquidity, Flow, Correlation, Sniper, ICT Strategist
    rep_liq, rep_flow, rep_corr, rep_sniper, rep_ict = {}, {}, {}, {}, {}
    try:
        from agent_scout import scout
        from agent_inspector import inspector
        from agent_liquidity import liquidity_mapper
        from agent_flow import flow_master
        from agent_correlation import correlation_bot
        from agent_sniper import sniper_exec
        from agent_ict_strategy import ict_strategist

        m15_rates = source.get_rates("M15", getattr(cfg, "M15_BARS", 50))
        h1_rates = source.get_rates("H1", getattr(cfg, "H1_BARS", 50))
        if m15_rates and h1_rates:
            atr_1h = rep3.get("atr_1h", 15.0)
            cur_p = m15_rates["close"][-1]
            entry_px = rep4.get("entry", cur_p)
            sl_px = rep4.get("sl", cur_p - 15.0 if side == "BUY" else cur_p + 15.0)

            # 1. Scout & Inspector Maker-Checker
            proposals = scout.scout_patterns(source, side, m15_rates, h1_rates, atr_1h, rep3=rep3)
            inspection = inspector.audit_proposals(source, side, proposals, m15_rates, h1_rates, atr_1h)
            rep3["maker_proposals"] = proposals
            rep3["checker_inspection"] = inspection

            # 2. Liquidity Mapper (Major Pools, IDM w/ real mss_idx & Runway to Liquidity)
            sw_payload = proposals.get("sweep") or proposals.get("continuation")
            rep_liq = liquidity_mapper.audit_liquidity(
                source, side, m15_rates, sw_payload, entry_px, sl_px, atr_1h, mss_idx=rep3.get("mss_idx")
            )
            rep3["liquidity_audit"] = rep_liq

            # 3. Flow Master (CVD Delta & Volume Profile)
            sw_idx = sw_payload["idx"] if sw_payload else None
            sw_ext = sw_payload["extreme"] if sw_payload else None
            rep_flow = flow_master.audit_flow(source, side, m15_rates, sw_idx, sw_ext, entry_px, atr_1h)
            rep3["flow_audit"] = rep_flow

            # 4. Correlation Bot (Gold vs Silver SMT Divergence & DXY)
            rep_corr = correlation_bot.audit_correlation(source, side, m15_rates, rep2)
            rep3["correlation_audit"] = rep_corr

            # 5. Sniper Exec (5M Micro Structure Refinement)
            rep_sniper = sniper_exec.audit_sniper(source, side, m15_rates, proposals.get("ob"), proposals.get("fvg"))
            rep3["sniper_audit"] = rep_sniper

            # 6. ICT Strategist (Silver Bullet / Judas / Continuation / Reversal + 0-100 Score)
            rep_ict = ict_strategist.evaluate(side, rep1, rep3, rep4, rep_liq, rep_corr, rep_flow, rep_sniper)
            rep3["ict_strategy"] = rep_ict
    except Exception as e:
        print(f"[SYNDICATE WARN] {e.__class__.__name__}: {e}")

    hard, confirm = [], []
    allowed_sess = getattr(cfg, "ALLOWED_SESSIONS", None)   # v8.5 research knob (default None = sab sessions)
    if allowed_sess and sess_name not in allowed_sess and sess_name != "DEMO":
        confirm.append(f"Session {sess_name} allowed list {list(allowed_sess)} mein nahi")
    if not rep1.get("passed"):
        if rep1["session"]["blocked"]:
            hard.append(rep1["session"]["reason"])
        if rep1["macro_news"]["blocked"]:
            hard.append(rep1["macro_news"]["reason"])
    if not rep2.get("usd_gate_pass"):
        if getattr(cfg, "USD_GATE_STRICT_BLOCK", False):
            hard.append(rep2["status_reason"])
        else:
            confirm.append(rep2["status_reason"])
    if not rep3.get("data_ok"):
        hard.append(rep3.get("data_reason", "Data nahi"))
    else:
        if not rep3["trend_ok"]:
            confirm.append(f"4H trend {rep3['trend_4h']} - {side} ke mutabiq nahi")
        if not rep3["zone_ok"]:
            confirm.append(f"1H range position {rep3['range_pos_1h_pct']}% - {side} ke liye {'discount' if side == 'BUY' else 'premium'} nahi")
        if not rep3["sweep_reclaimed"]:
            confirm.append(rep3["sweep_reason"])
        elif not rep3["mss_confirmed"]:
            confirm.append(rep3["mss_reason"])
        if rep3["sweep_reclaimed"] and not rep3["rvol_pass"]:
            confirm.append(f"RVOL kam ({rep3['rvol_15m']}x < {cfg.RVOL_MIN}x)")
        for f in rep3.get("of_fails") or []:
            confirm.append(f)
        if rep3.get("bias_block"):
            confirm.append(rep3["bias_block"])
        from research_filters import research_confirm_failures  # v7 optional filters (default off)
        confirm.extend(research_confirm_failures(source, side))
        if getattr(cfg, "REQUIRE_MAJOR_LIQUIDITY", True) and not rep3.get("major_liquidity"):
            confirm.append("Major Institutional Liquidity Sweep (Asian High/Low ya PDH/PDL) nahi mila")
        is_cont_setup = bool(rep3.get("is_continuation"))
        enforce_runway_here = getattr(cfg, "ENFORCE_LIQUIDITY_RUNWAY", False) and not (
            is_cont_setup and not getattr(cfg, "LIQUIDITY_RUNWAY_ON_CONTINUATION", False)
        )
        if (enforce_runway_here and rep3.get("tradable")
                and rep_liq.get("runway_r") is not None and not rep_liq.get("runway_pass")):
            confirm.append(
                f"Liquidity Runway kam ({rep_liq['runway_r']}R < {getattr(cfg, 'MIN_RUNWAY_R', 1.2)}R @ ${rep_liq.get('nearest_target_px')})"
            )
        if getattr(cfg, "ENFORCE_MIN_SCORE", False) and rep_ict and not rep_ict.get("score_pass", True):
            confirm.append(f"Confluence Score {rep_ict.get('score')}/100 < {getattr(cfg, 'SIGNAL_SCORE_MIN', 75)}")
        if getattr(cfg, "ADX_HARD_GATE", False) and rep3.get("adx_1h") is not None and rep3["adx_1h"] < float(getattr(cfg, "ADX_TREND_MIN", 20.0)):
            confirm.append(f"ADX {rep3['adx_1h']:.1f} < {getattr(cfg, 'ADX_TREND_MIN', 20.0)} (choppy regime)")
        if getattr(cfg, "VWAP_HARD_GATE", False) and rep3.get("vwap_15m") is not None and rep3.get("last_close_15m") is not None:
            if (side == "BUY" and rep3["last_close_15m"] < rep3["vwap_15m"]) or (side == "SELL" and rep3["last_close_15m"] > rep3["vwap_15m"]):
                confirm.append(f"VWAP alignment failed (${rep3['last_close_15m']:.2f} vs VWAP ${rep3['vwap_15m']:.2f})")
    if rep3.get("data_ok") and rep3["tradable"] and not rep4.get("risk_pass"):
        hard.append(rep4["status_reason"])

    setup_key = f"{side}:{rep3.get('sweep_bar_time')}"
    is_demo = bool(getattr(source, "is_demo", False))
    j_path = journal_for(source)
    if rep3.get("tradable"):
        limit_msg = _journal_limits(
            now, setup_key=setup_key, journal_path=j_path,
            side=side, entry_px=rep4.get("entry"), atr_1h=rep3.get("atr_1h")
        )
        if limit_msg:
            hard.append(limit_msg)
        broker_msg = broker_limit_check(source)
        if broker_msg:
            hard.append(broker_msg)

    # Max open positions check (stacking prevention) - error par fail closed
    max_open = getattr(cfg, "MAX_OPEN_POSITIONS", 1)
    if hasattr(source, "get_open_positions") and rep3.get("tradable"):
        try:
            positions = list(source.get_open_positions() or [])
            if hasattr(source, "get_pending_orders"):
                positions += list(source.get_pending_orders() or [])  # pending limit bhi ek trade hai
            if positions and len(positions) >= max_open:
                hard.append(f"Max open positions/pending orders reached ({len(positions)}/{max_open}) - stacking trades block hai")
        except Exception as e:
            hard.append(f"Open positions check nahi hua ({e}) - fail closed")

    lessons = {"block": [], "warn": [], "flip": [], "features": {}}
    if rep3.get("data_ok") and getattr(cfg, "USE_LESSONS_GUARD", True):
        try:
            import lessons_guard
            lessons = lessons_guard.guard(source, side, rep3, now)
        except Exception as e:
            lessons["warn"].append(f"Lessons guard error ({e})")
        if rep3.get("tradable"):
            hard.extend(lessons["block"])
    approved = not hard and not confirm and rep3.get("tradable", False) and rep4.get("risk_pass", False)
    if approved:
        tag = f"APPROVED {rep3['grade']}"
        if lessons["warn"] or lessons["flip"]:
            tag += " | WARN: " + "; ".join(lessons["warn"] + lessons["flip"])
    elif not hard:
        tag = "WAIT: " + "; ".join(confirm)
    else:
        tag = "BLOCKED: " + "; ".join(hard + confirm)

    # Multi-Agent Institutional Confluence Score (0 - 100%)
    score = int(rep_ict.get("score")) if rep_ict and rep_ict.get("score") is not None else 0
    if score == 0:
        if rep3.get("sweep_reclaimed"): score += 20
        if rep3.get("mss_confirmed"): score += 20
        if rep1.get("passed"): score += 15
        if rep4.get("risk_pass"): score += 10
        if rep_liq.get("major_sweep_found"): score += 10
        if rep_liq.get("runway_pass"): score += 10
        elif (rep_liq.get("runway_r") or 0) >= 1.0: score += 5
        if rep_corr.get("smt_found"): score += 10
        elif rep_corr.get("correlation_score", 50) >= 80: score += 5
        if rep_flow.get("cvd_pass"): score += 5
        if rep_sniper.get("sniper_found"): score += 5
        score = min(score, 100)

    # Multi-Agent Voting & Consensus Telemetry
    insp = rep3.get("checker_inspection") or {}
    votes = {
        "SENTINEL": "PASS" if rep1.get("passed") else "VETO",
        "MACRO_YIELD": "PASS" if (rep2.get("usd_gate_pass") and not (rep2.get("yield_info") or {}).get("yield_opposed")) else "WARN",
        "SMC_STRUCTURE": "PASS" if rep3.get("tradable") else "VETO",
        "QUANT_RISK": "PASS" if rep4.get("risk_pass") else "VETO",
        "INSPECTOR": "PASS" if insp.get("patterns_valid") else "WARN",
        "LIQUIDITY": "PASS" if rep_liq.get("runway_pass", True) else "VETO",
        "FLOW_MASTER": "PASS" if rep_flow.get("cvd_pass") else ("WARN" if rep_flow.get("flow_available") else "NEUTRAL"),
        "ICT_STRATEGIST": "PASS" if rep_ict.get("score_pass") else "VETO",
    }
    veto_agents = [k for k, v in votes.items() if v == "VETO"]
    pass_count = sum(1 for v in votes.values() if v == "PASS")
    agent_votes = {
        "votes": votes,
        "pass_count": pass_count,
        "total_agents": len(votes),
        "veto_count": len(veto_agents),
        "veto_agents": veto_agents,
        "consensus_pct": round(100.0 * pass_count / len(votes)),
    }

    # --- MANDATORY FAIL-CLOSED STRATEGY SELECTOR & PERSISTENT STATE MACHINE GATE (Items 1, 2, 4) ---
    real_regime = "UNKNOWN"
    sel_res = None
    sm10 = None
    pref_id = "SWEEP_MSS_FVG_RETEST"
    sym_name = getattr(source, "symbol", None) or "XAUUSD"
    active_prod_cfg = pp.DEFAULT_PRODUCTION_CONFIG
    policy_blocked = False
    track_a_analysis_approved = False
    try:
        import advanced_desk_engine as ade
        import strategy_registry as sr
        active_prod_cfg = pp.get_production_config(production_config)
        reg_obj = ade.detect_market_regime(source)
        real_regime = reg_obj.get("regime") or "UNKNOWN"

        sel_ctx = {
            "regime": real_regime,
            "htf_bias": rep3.get("trend_4h", "NEUTRAL"),
            "news_blocked": bool((rep1.get("macro_news") or {}).get("blocked")),
            "data_quality_ok": bool(rep3.get("data_ok")),
            "spread": rep4.get("spread"),
            "preferred_strategy_id": pref_id,
            "production_config": active_prod_cfg,
        }
        sel_res = sr.select_production_strategy(sel_ctx)

        # Load prior persisted confirmation state BEFORE evaluating chronological transitions
        st_file = state_file_for(source, state_path)
        prev_rec = _load_confirmation_state(sym_name, side, pref_id, path=st_file)
        anchor_id = rep3.get("sweep_bar_time") or rep3.get("mss_idx") or "NONE"
        setup_id = f"{sym_name}:{side}:{pref_id}:{anchor_id}"
        is_cont = bool(rep3.get("is_continuation"))
        disp_ok = bool(rep3.get("disp_confirmed") or (rep3.get("mss_confirmed") and rep3.get("fvg_found")))

        import time as _time
        now_epoch = int(now.timestamp()) if hasattr(now, "timestamp") else int(_time.time())
        sm10 = sr.evaluate_10_state_machine(
            category="continuation" if is_cont else "reversal",
            bias_aligned=bool(rep3.get("trend_ok")),
            sweep_confirmed=bool(rep3.get("sweep_reclaimed")),
            reclaim_confirmed=bool(rep3.get("sweep_reclaimed")),
            structure_confirmed=bool(rep3.get("mss_confirmed")),
            displacement_confirmed=disp_ok,
            fvg_or_ob_valid=bool(rep3.get("fvg_found") or rep3.get("ob_found") or rep3.get("candidate_zones")),
            retest_touched=bool(rep3.get("zone_retested")),
            continuation_confirmed=bool(is_cont and rep3.get("mss_confirmed") and disp_ok),
            risk_gates_passed=bool(rep4.get("risk_pass") and not hard),
            net_rr_ok=bool(rep4.get("risk_pass")),
            runway_ok=bool(rep_liq.get("runway_pass", True)),
            news_ok=not bool((rep1.get("macro_news") or {}).get("blocked")),
            signal_active=False,
            setup_id=setup_id,
            prev_record=prev_rec,
            now_ts=now_epoch,
            expiry_sec=int(getattr(cfg, "SETUP_EXPIRY_SEC", 5400)),
        )
        sm10["previous_state"] = (prev_rec or {}).get("state", "IDLE")
        sm10["scan_count"] = int((prev_rec or {}).get("scan_count", 0)) + 1

        sm10_ok = (
            sm10.get("state") in ("ENTRY_CONFIRMED", "SIGNAL_ACTIVE")
            and bool(sm10.get("entry_allowed", True))
            and not sm10.get("duplicate_blocked")
        )
        track_a_analysis_approved = bool(approved and sm10_ok)

        # Gate 0: Centralized Production Configuration Policy (Track A non-actionable in SCALPER_ONLY)
        if not pp.is_coordinator_actionable(active_prod_cfg):
            policy_blocked = True
            policy_msg = f"Track A ({pref_id}) non-actionable under production_config={active_prod_cfg} (analysis/diagnostics only)"
            if approved:
                approved = False
                confirm.append(policy_msg)
                tag = f"WAIT: {policy_msg}"
            elif not hard:
                confirm.append(policy_msg)
                tag = f"WAIT: {'; '.join(confirm)}"

        # Gate 1: Mandatory Production Strategy Selector (if WAIT -> final decision MUST be WAIT)
        elif not sel_res or sel_res.get("decision") != "SELECT":
            blk_rsns = list((sel_res or {}).get("blocking_reasons") or ["Strategy selector returned WAIT"])
            if approved:
                approved = False
                confirm.append(blk_rsns[0])
                tag = f"WAIT: {'; '.join(blk_rsns)}"
            elif not hard:
                tag = f"WAIT: {'; '.join(confirm + blk_rsns)}"

        # Gate 2: Confirmation State Machine must be ENTRY_CONFIRMED / SIGNAL_ACTIVE & entry_allowed & non-duplicate
        elif not sm10_ok:
            blk_sm = "; ".join(sm10.get("blockers") or [f"State={sm10.get('state')}"])
            if approved:
                approved = False
                confirm.append(f"Confirmation state {sm10.get('state')} ({blk_sm})")
                tag = f"WAIT: Confirmation state {sm10.get('state')} ({blk_sm})"

        if approved:
            sm10["state"] = "SIGNAL_ACTIVE"
            sm10["confirmed_at_ts"] = sm10.get("confirmed_at_ts") or now_epoch
            if "SIGNAL_ACTIVE" not in sm10["stages_completed"]:
                sm10["stages_completed"].append("SIGNAL_ACTIVE")

        # Persist updated state cleanly across consecutive scans
        if state_path is not None or not getattr(source, "diag_disabled", False):
            _persist_confirmation_state(sym_name, side, pref_id, sm10, prev_rec=prev_rec, path=st_file)

    except Exception as e_gate:
        # Fail Closed (Item 2): NEVER silently swallow mandatory gate failures!
        approved = False
        err_msg = f"FAIL_CLOSED: Mandatory strategy/state gate error ({e_gate})"
        hard.append(err_msg)
        tag = f"BLOCKED: {err_msg}"
        sm10 = {"state": "INVALIDATED", "stages_completed": [], "blockers": [err_msg], "previous_state": "UNKNOWN", "scan_count": 1}
        sel_res = {"decision": "WAIT", "selected": None, "blocking_reasons": [err_msg], "ranked_candidates": []}

    # --- APPROVAL NOTIFICATION ORDERING (Item 3: emit ONLY AFTER every mandatory gate passes) ---
    try:
        from agent_bus import bus
        kz_status = "Killzone Active" if in_kz else "Off-Killzone"
        news_status = "News Safe" if not rep1.get("macro_news", {}).get("blocked") else f"News Blackout ({rep1.get('macro_news', {}).get('reason')})"
        bus.post("SENTINEL", "COMMANDER", "MACRO_STATUS", rep1, f"Sentinel: Session {sess_name} ({kz_status}) | {news_status}.")

        if rep4.get("risk_pass"):
            bus.post("GUARDIAN", "COMMANDER", "RISK_AUDIT_PASS", rep4,
                     f"Guardian Risk Check: SL ${rep4.get('sl')} ({rep4.get('sl_distance')} pts) | Lot: {rep4.get('lot')} ({rep4.get('units')} oz) | Risk: ${rep4.get('risk_usd')} - PASS OK!")
        elif rep3.get("tradable"):
            bus.post("GUARDIAN", "COMMANDER", "RISK_AUDIT_FAIL", rep4,
                     f"Guardian Risk Warning: {rep4.get('status_reason')}.")

        veto_txt = f" | Veto: {', '.join(veto_agents)}" if veto_agents else ""
        bus.post("COMMANDER", "BROADCAST", "AGENT_VOTES", agent_votes,
                 f"Desk Votes ({side}): {pass_count}/{len(votes)} PASS ({agent_votes['consensus_pct']}%){veto_txt}.")

        if approved:
            bus.post("COMMANDER", "BROADCAST", "TRADE_APPROVED",
                     {"side": side, "entry": rep4.get("entry"), "sl": rep4.get('sl'), "tp1": rep4.get('tp1'), "tp3": rep4.get('tp3'), "score": score, "strategy": (sel_res.get("selected") or {}).get("id")},
                     f"🔥 ALL AGENTS CONSENSUS APPROVED! Score: {score}% ({rep3.get('grade')}) | Side: {side} @ ${rep4.get('entry')} | SL: ${rep4.get('sl')} | TP1: ${rep4.get('tp1')} (R:R {rep4.get('net_rr_tp1')}x)")
        elif not hard and confirm:
            bus.post("COMMANDER", "BROADCAST", "CONSENSUS_WAIT",
                     {"confirm": confirm, "score": score, "state": (sm10 or {}).get("state")},
                     f"Commander State: WAIT (Confluence Score: {score}% | {'; '.join(confirm[:2])}). Tamam agents trigger level ka intezar kar rahe hain.")
    except Exception as e:
        print(f"[AGENT BUS WARN] {e}")

    result = {"symbol": getattr(source, "symbol", None), "side": side, "approved": approved, "decision": tag,
              "actionable": bool(approved), "policy_blocked": bool(policy_blocked),
              "track_a_analysis_approved": bool(track_a_analysis_approved),
              "production_config": active_prod_cfg, "strategy_id": pref_id,
              "grade": rep3.get("grade") if approved else "GRADE B", "hard_failures": hard, "confirm_failures": confirm,
              "agent_1": rep1, "agent_2": rep2, "agent_3": rep3, "agent_4": rep4,
              "liquidity_audit": rep_liq, "flow_audit": rep_flow, "correlation_audit": rep_corr, "sniper_audit": rep_sniper,
              "ict_strategy": rep_ict, "agent_votes": agent_votes, "confluence_score": score,
              "market_regime": real_regime, "strategy_selection": sel_res, "state_machine_10": sm10,
              "key": setup_key, "is_demo": is_demo, "lessons": lessons}
    try:
        import strategy_registry as sr
        result["signal_explanation"] = sr.build_signal_explanation(result, source=source, regime_info={"regime": real_regime})
    except Exception:
        result["signal_explanation"] = {"decision": "WAIT", "wait_blocking_reasons": hard + confirm}
    if not defer_diag:
        try:
            import signal_diagnostics
            signal_diagnostics.record_audit(result, source, now=now)
        except Exception as e:
            print(f"[DIAG WARN] {e}")
    return result


_in_memory_keys = set()


def state_file_for(source=None, state_path=None):
    """Isolate confirmation_state per explicit path, monkeypatched test JOURNAL, or demo vs live."""
    if state_path:
        return state_path
    default_j = os.path.join(HERE, cfg.JOURNAL_FILE)
    if JOURNAL != default_j:
        base = os.path.splitext(JOURNAL)[0]
        return base + "_confirmation_state.json"
    if bool(getattr(source, "is_demo", False)):
        return os.path.join(HERE, "confirmation_state_demo.json")
    return os.path.join(HERE, "confirmation_state.json")


def _load_confirmation_state(symbol, side, strategy_id, path=None):
    """Load prior persisted confirmation state for chronological transition enforcement (fail-closed on corrupt file)."""
    import json
    p = path or os.path.join(HERE, "confirmation_state.json")
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("confirmation_state.json must contain a JSON object")
    key = f"{symbol}:{side}:{strategy_id}"
    return data.get(key)


def _persist_confirmation_state(symbol, side, strategy_id, sm10, prev_rec=None, path=None):
    """Persist multi-scan confirmation state transitions cleanly across scans."""
    import json
    p = path or os.path.join(HERE, "confirmation_state.json")
    st = {}
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    st = loaded
        except Exception:
            st = {}
    key = f"{symbol}:{side}:{strategy_id}"
    hist = list((prev_rec or {}).get("transition_history") or [])
    cur_state = sm10.get("state")
    if not hist or hist[-1] != cur_state:
        hist.append(cur_state)
    st[key] = {
        "setup_id": sm10.get("setup_id"),
        "state": cur_state,
        "previous_state": sm10.get("previous_state"),
        "scan_count": int(sm10.get("scan_count", 1)),
        "created_at_ts": sm10.get("created_at_ts"),
        "retest_at_ts": sm10.get("retest_at_ts"),
        "confirmed_at_ts": sm10.get("confirmed_at_ts"),
        "transition_legal": sm10.get("transition_legal", True),
        "duplicate_blocked": sm10.get("duplicate_blocked", False),
        "transition_history": hist[-12:],
        "stages_completed": sm10.get("stages_completed", []),
        "blockers": sm10.get("blockers", []),
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, p)


def _read_journal(journal_path=None):
    """Journal padhta hai. Padh na sake (Excel lock waghera) to JournalReadError - caller fail closed kare."""
    path = journal_path or JOURNAL
    if not os.path.exists(path):
        return []
    try:
        with _journal_lock, open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception as e:
        raise JournalReadError(f"{os.path.basename(path)} padh nahi saka ({e.__class__.__name__}: {e})")
    for r in rows:
        if r.get("key"):
            _in_memory_keys.add(r["key"])
    return rows


def _journal_limits(now=None, setup_key=None, journal_path=None, side=None, entry_px=None, atr_1h=None):
    now = now or datetime.now(timezone.utc)
    try:
        rows = _read_journal(journal_path)
    except JournalReadError as e:
        return f"{e} - Excel band karein. Limits check nahi ho sakti, isliye trading band (fail closed)"
    today = [r for r in rows if r.get("ts_utc", "")[:10] == now.strftime("%Y-%m-%d")]
    signal_rows = [r for r in today if _signal_key_of(r.get("key", "")) is None]
    if len(signal_rows) >= cfg.MAX_SIGNALS_PER_DAY:
        return f"Aaj ke {cfg.MAX_SIGNALS_PER_DAY} signals poore (overtrading se bachao)"

    # Executed trade (asli risk ke saath) apne signal row ki jagah count hota hai - double count nahi
    executed_sig_keys = {_signal_key_of(r.get("key", "")) for r in today} - {None}
    daily_loss_limit = getattr(cfg, "MAX_DAILY_LOSS_USD", 60.0)
    max_consec_losses = getattr(cfg, "MAX_CONSECUTIVE_LOSSES", 3)
    max_daily_loss_r = float(getattr(cfg, "MAX_DAILY_LOSS_R", 3.0))
    total_lost = 0.0
    total_r = 0.0
    consec_losses = 0
    last_loss_ts = None
    tp1_r = float(getattr(cfg, "TP1_R", 2.5))
    tp2_r = float(getattr(cfg, "TP2_R", 4.0))

    for r in today:
        if _signal_key_of(r.get("key", "")) is None and r.get("key") in executed_sig_keys:
            continue
        status = str(r.get("status", "")).upper()
        try:
            risk = float(r.get("risk_usd", 0.0) or 0.0)
        except ValueError:
            risk = 0.0
        if "LOSS" in status:
            consec_losses += 1
            total_lost += risk
            total_r -= 1.0
            try:
                ts_c = str(r.get("ts_utc", "")).replace(" UTC", "").strip()
                last_loss_ts = datetime.strptime(ts_c, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            except Exception:
                pass
        elif status == "WIN_TP2":
            consec_losses = 0
            total_r += tp2_r
        elif "WIN" in status or "TP" in status:
            consec_losses = 0
            total_r += tp1_r * 0.5

    if total_lost >= daily_loss_limit:
        return f"Daily Loss Limit hit (${total_lost:.1f} >= ${daily_loss_limit:.1f}) - account safety ke liye trading band"
    if total_r <= -max_daily_loss_r:
        return f"Daily R Loss Limit hit ({total_r:.1f}R <= -{max_daily_loss_r:.1f}R) - aaj trading band"
    if consec_losses >= max_consec_losses:
        return f"{consec_losses} lagataar losses - aaj mazeed trades blocked"

    if getattr(cfg, "ENFORCE_LOSS_COOLDOWN", False) and last_loss_ts is not None:
        loss_cd = int(getattr(cfg, "LOSS_COOLDOWN_MIN", 60))
        since_loss = now - last_loss_ts
        if timedelta(0) <= since_loss < timedelta(minutes=loss_cd):
            return f"Post-Loss Cooldown: SL ko {int(since_loss.total_seconds() // 60)}m pehle hua (min {loss_cd}m)"

    sig_all = [r for r in rows if _signal_key_of(r.get("key", "")) is None]
    if sig_all:
        try:
            ts_clean = sig_all[-1]["ts_utc"].replace(" UTC", "").strip()
            last = datetime.strptime(ts_clean, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            diff = now - last
            last_key = sig_all[-1].get("key", "")
            # Cooldown sirf NAYE setup (different key) par; wahi setup re-evaluate ho to block nahi
            if not (setup_key and last_key and setup_key == last_key):
                if timedelta(0) <= diff < timedelta(minutes=cfg.SIGNAL_COOLDOWN_MIN):
                    return f"Cooldown: pichla signal {int(diff.total_seconds() // 60)} min pehle aaya (min {cfg.SIGNAL_COOLDOWN_MIN})"
        except Exception:
            pass

    if getattr(cfg, "ZONE_DUP_OVERLAP_ENABLED", True) and side and entry_px and atr_1h and atr_1h > 0:
        for r in today:
            if r.get("key") == setup_key or str(r.get("status", "")).upper() not in OPEN_STATUSES:
                continue
            if r.get("side") == side:
                try:
                    prev_entry = float(r.get("entry") or 0)
                    if prev_entry > 0 and abs(float(entry_px) - prev_entry) < 0.30 * float(atr_1h):
                        return f"Duplicate Zone Guard: active {side} setup @ {prev_entry:.2f} se < 0.3x ATR par hai"
                except ValueError:
                    pass
    return None


def already_logged(key, journal_path=None):
    if key in _in_memory_keys:
        return True
    try:
        return any(r.get("key") == key for r in _read_journal(journal_path))
    except JournalReadError:
        return True  # fail closed: shak ho to dobara signal/order nahi


def log_signal(res, journal_path=None, source=None):
    if journal_path:
        path = journal_path
    else:
        path = journal_for(res.get("source"), is_demo=bool(res.get("is_demo")))
    if "agent_4" in res:
        a4 = res["agent_4"]
        row = {"ts_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "symbol": res.get("symbol"),
               "side": res.get("side"), "grade": res.get("grade"), "entry": a4.get("entry", 0.0), "sl": a4.get("sl", 0.0),
               "tp1": a4.get("tp1", 0.0), "tp2": a4.get("tp2", 0.0), "lot": a4.get("lot", 0.01), "risk_usd": a4.get("risk_usd", 0.0),
               "key": res.get("key"), "status": "SIGNAL"}
    else:
        # Executed order record (auto/manual) - pehle se flat format mein
        row = {k: res.get(k) for k in FIELDS}
        row["ts_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if row.get("key"):
        _in_memory_keys.add(row["key"])
    src = source or res.get("source")
    in_desk_dir = os.path.dirname(os.path.abspath(path)) == HERE
    is_real_desk_feed = (
        in_desk_dir
        and not bool(res.get("is_demo"))
        and not getattr(src, "diag_disabled", False)
        and not getattr(src, "is_replay", False)
    )
    if res.get("lessons") and is_real_desk_feed:
        try:
            import lesson_learning
            lesson_learning.save_signal_features(row.get("key"), row.get("side"), res["lessons"])
        except Exception as e:
            print(f"[WARN] signal features save nahi hue: {e}")
    if is_real_desk_feed and "agent_4" in res:
        try:
            import db_store
            exp_sec = getattr(cfg, "SIGNAL_EXPIRY_BARS", 12) * 15 * 60
            exp_ts = int(datetime.now(timezone.utc).timestamp()) + exp_sec
            db_store.record_signal(res, expiry_ts=exp_ts)
        except Exception as e:
            print(f"[WARN] db_store.record_signal failed: {e}")
    try:
        with _journal_lock:
            new = not os.path.exists(path)
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
    except PermissionError:
        print(f"[WARN] {path} mein signal write nahi hua (Excel mein khula hai?). Signal terminal par print ho chuka hai.")


def _resolve_outcome(side, entry, sl, tp1, tp2, sig_ts, m5, pending_expiry_ts=None):
    """M5 candles par trade ka nateeja. Desk ke BE rule (+AUTO_BREAKEVEN_R) ko bhi follow karta hai."""
    R = abs(entry - sl)
    if R <= 0:
        return None
    sgn = 1 if side == "BUY" else -1
    be_on = getattr(cfg, "AUTO_BREAKEVEN_ENABLED", True)
    be_px = entry + sgn * getattr(cfg, "AUTO_BREAKEVEN_R", 1.0) * R
    stop = sl
    reached_tp1 = moved_be = False
    status = None
    filled = pending_expiry_ts is None
    for t, h, l in zip(m5["time"], m5["high"], m5["low"]):
        if t < sig_ts:
            continue
        if not filled:
            if t > pending_expiry_ts:
                return "EXPIRED"
            if (side == "BUY" and l <= entry) or (side == "SELL" and h >= entry):
                filled = True  # limit fill; isi bar se SL/TP check (conservative)
            else:
                continue
        fav, adv = (h, l) if side == "BUY" else (l, h)
        hit_stop = (adv <= stop) if side == "BUY" else (adv >= stop)
        if hit_stop:  # stop pehle (conservative)
            if reached_tp1:
                return "WIN_TP1_BE" if moved_be else "WIN_TP1_SL"
            return "BREAKEVEN" if moved_be else "LOSS_SL"
        if (fav >= tp2) if side == "BUY" else (fav <= tp2):
            return "WIN_TP2"
        if (fav >= tp1) if side == "BUY" else (fav <= tp1):
            reached_tp1 = True
            status = "WIN_TP1"
        if be_on and not moved_be and ((fav >= be_px) if side == "BUY" else (fav <= be_px)):
            moved_be = True
            stop = entry
    return status


def update_journal_outcomes(source, journal_path=None):
    """
    Journal ke open rows (signals + executed trades) ko M5 candles se check karta hai:
    WIN_TP1 (abhi chal raha), WIN_TP2, WIN_TP1_BE, BREAKEVEN, LOSS_SL. File lock ke saath.
    """
    path = journal_path or journal_for(source)
    if not os.path.exists(path):
        return 0
    try:
        m5 = source.get_rates("M5", getattr(cfg, "OUTCOME_LOOKBACK_M5", 2000)) if hasattr(source, "get_rates") else None
        if not m5 or not m5.get("time"):
            return 0
        with _journal_lock:
            with open(path, newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            updated_count = 0
            for r in rows:
                if str(r.get("status", "")).upper() not in OPEN_STATUSES:
                    continue
                try:
                    entry, sl = float(r.get("entry", 0)), float(r.get("sl", 0))
                    tp1, tp2 = float(r.get("tp1", 0)), float(r.get("tp2", 0) or 0)
                    if tp2 <= 0:
                        tp2 = tp1
                    sig_ts = datetime.strptime(r["ts_utc"].replace(" UTC", "").strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
                except Exception:
                    continue
                is_pending = str(r.get("status", "")).upper() == "PENDING"
                exp = sig_ts + getattr(cfg, "SNIPER_LIMIT_EXPIRY_MIN", 45) * 60 if is_pending else None
                new_status = _resolve_outcome(r.get("side"), entry, sl, tp1, tp2, sig_ts, m5, pending_expiry_ts=exp)
                if new_status and new_status != r["status"]:
                    r["status"] = new_status
                    updated_count += 1
                    if os.path.dirname(os.path.abspath(path)) == HERE and not getattr(source, "diag_disabled", False):
                        try:
                            import db_store
                            import alerts_telegram
                            r_map = {"WIN_TP2": float(getattr(cfg, "TP2_R", 3.5)), "WIN_TP1": float(getattr(cfg, "TP1_R", 1.8)),
                                     "WIN_TP1_BE": 0.9, "WIN_TP1_SL": 0.5, "BREAKEVEN": 0.0, "LOSS_SL": -1.0, "EXPIRED": 0.0}
                            r_val = r_map.get(new_status)
                            db_store.record_signal_update(r.get("key"), new_status, price=entry, r_at_event=r_val)
                            if not getattr(source, "is_replay", False):
                                alerts_telegram.notify_outcome(r.get("key"), new_status, price=entry, r_mult=r_val)
                        except Exception as e:
                            print(f"[WARN] db/tg signal update failed: {e}")
                    if new_status.upper() not in OPEN_STATUSES:
                        try:
                            import lesson_learning
                            lesson_learning.record_outcome(r, new_status)
                        except Exception as e:
                            print(f"[WARN] loss_log update fail: {e}")
            if updated_count > 0:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(rows)
        return updated_count
    except Exception as e:
        print(f"[WARN] Journal outcome update fail: {e.__class__.__name__}: {e}")
        return 0


def format_signal(res):
    a3, a4 = res["agent_3"], res["agent_4"]
    ict = res.get("ict_strategy") or {}
    dual = tu.format_dual_time()
    arrow = "BUY" if res["side"] == "BUY" else "SELL"
    div_str = f" | RSI Divergence: {a3.get('rsi_val')}" if a3.get("rsi_divergence") else ""
    maj_str = f" | {a3.get('major_liquidity')}" if a3.get("major_liquidity") else ""
    htf_str = f" | HTF: {a3.get('htf_fvg_desc')}" if a3.get("htf_fvg_desc") else ""
    fvg_str = f" (Opt FVG Entry: {a4.get('fvg_limit_entry')})" if a4.get("fvg_limit_entry") != a4["entry"] else ""
    ob_str = f"\n Order Block   : {a3.get('ob_desc')} | Sniper Limit: {a4.get('ob_entry')} (SL: {a4.get('ob_sl')}, R:R: {a4.get('ob_rr')}R)" if a3.get("ob_found") and a4.get("ob_entry") else ""
    be_str = f"\n Breakeven Alert : {a4.get('be_rule')}" if a4.get("be_rule") else ""
    dol_str = f"\n Objective     : {a4.get('dol_desc')}" if a4.get("dol_desc") else ""
    tp3_str = f"\n Target 3     : {a4.get('tp3')}   ({cfg.TP3_R}R)   -> runner target" if a4.get("tp3") else ""
    units_val = a4.get("units", int(round(a4.get("lot", 0.01) * 100)))
    score_val = ict.get("score", res.get("confluence_score", 0))
    strat_val = ict.get("primary_strategy", a3.get("setup_type", "SMC"))
    adx_val = a3.get("adx_1h")
    adx_str = f" | ADX: {adx_val}" if adx_val is not None else ""

    return (f"\n{'=' * 56}\n GOLD SIGNAL  {arrow}  {res['symbol']}   [{res['grade']}] | {strat_val} ({score_val}/100)\n{'=' * 56}\n"
            f" Time         : {dual['pkt']} | {dual['ny']}\n"
            f" Market Entry : {a4['entry']}{fvg_str}\n"
            f" Stop Loss    : {a4['sl']}   (distance ${a4['sl_distance']})\n"
            f" Target 1     : {a4['tp1']}   ({cfg.TP1_R}R)   -> 50% exit, move SL to breakeven\n"
            f" Target 2     : {a4['tp2']}   ({cfg.TP2_R}R){tp3_str}\n"
            f" Size         : {units_val} oz ({a4['lot']} lot)   Risk: ${a4['risk_usd']}  Margin: ${a4['margin_usd']}  Net R:R: {a4['net_rr_tp1']}{be_str}{dol_str}{ob_str}\n"
            f" Structure    : 4H Trend {a3['trend_4h']} | Range: {a3['range_pos_1h_pct']}% | RVOL: {a3['rvol_15m']}x{adx_str}{div_str}{maj_str}{htf_str}\n"
            f" Triggers     : {a3['sweep_reason']}\n"
            f" Shift        : {a3['mss_reason']}\n"
            f" Session      : {res['agent_1']['session']['name']}\n{'=' * 56}\n"
            f" Yeh signal hai, financial advice nahi. Pehle demo account par chalayein.\n")
