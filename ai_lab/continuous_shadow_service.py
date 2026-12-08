"""
Continuous Zero-Blocking 6-Track Comparative Shadow Monitoring & Async Task Queue Service
(`ai_lab/continuous_shadow_service.py`).
Phase 4 Upgrades:
- Maintains ALL 6 comparable paper-trading tracks under identical live Biquote stream, Bid/Ask + $0.37 cost, and risk rules:
    A. TRACK_A_FROZEN_BASELINE  (Frozen v4.1 S1_M5_DISP_ACTIVE)
    B. TRACK_B_DET_CORRECTED    (Deterministic rules + safety without LLM)
    C. TRACK_C_LLM_ADVISORY     (Deterministic rules + local Ollama cached advisory gate)
    D. TRACK_D_AUTONOMOUS_SHADOW(Adversarial 11-dim + deterministic cross-check verified shadow)
    E. TRACK_E_V2_RESEARCH      (V2_M5_DISP_CONT_STRUCTURAL experimental track)
    F. TRACK_F_QUALIFIED_PORTFOLIO (S1 + V2 combined portfolio, conc=2)
- Tracks P50, P95, P99 latencies across E2E decision-to-order, deterministic scanner, and async LLM enrichment.
- Tracks setup pre-analysis coverage (prepared, completed before trigger, expired/invalidated).
- Archives timestamped Bid/Ask ticks to `ai_lab/logs/biquote_ticks.jsonl`.
- Reports Wilson 95% confidence intervals & strict `insufficient_live_sample` (`closed_trades < 30`) gating.
"""
from __future__ import annotations

import csv
import json
import signal
import sys
import threading
import time
from datetime import datetime, timezone

from final_quant_core import FINAL_RESULTS_DIR, policy_for_mode
from paths import FORWARD_TEST_STATE_JSON, GOLD_FIX_DIR, LOGS_DIR, SHADOW_CACHE_JSON, SHADOW_TEMP_DB, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
import biquote_client as bqc
import production_policy as pp
from adversarial_analyzer import analyze_candidate_adversarial
from deterministic_math_tools import wilson_ci
from llm_client import LLMClient
from memory_store import MemoryStore
from metrics_engine import compute_track_metrics
from orchestrator import AutonomousSupervisor
from paper_execution_engine import ShadowPaperEngine, build_immutable_snapshot
from pre_signal_engine import PreSignalEngine
from research_v2_structural_deep import detect_v2_structural_candidate
from runtime_context import build_verified_runtime_context
from shadow_agents import investigate_incident, run_shadow_committee

_STOP = False
TICKS_ARCHIVE_JSONL = LOGS_DIR / "biquote_ticks.jsonl"
DECISIONS_LOG_CSV = FINAL_RESULTS_DIR / "live_signal_decisions.csv"
DECISION_FIELDS = [
    "cycle_utc", "bar_time_utc", "quote_utc", "bid", "ask", "spread_usd",
    "tick_age_sec", "market_state", "data_quality_ok", "track", "strategy_id",
    "decision", "side", "entry", "sl", "tp", "exact_reason",
]


def _append_decision_rows(rows: list[dict]) -> None:
    if not rows:
        return
    FINAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    need_hdr = not DECISIONS_LOG_CSV.exists() or DECISIONS_LOG_CSV.stat().st_size == 0
    with DECISIONS_LOG_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=DECISION_FIELDS, extrasaction="ignore")
        if need_hdr:
            w.writeheader()
        for r in rows:
            w.writerow(r)


def _base_wait_reason(ctx: dict) -> str:
    if bool(ctx.get("emergency_stop")):
        return f"EMERGENCY_STOP:{ctx.get('emergency_reason') or 'ACTIVE'}"
    if not bool(ctx.get("data_quality_ok")):
        return f"DATA_QUALITY_BLOCK:{ctx.get('data_quality_block_reason') or ctx.get('data_quality_state') or 'STALE_OR_CLOSED'}"
    if bool(ctx.get("news_blocked")):
        return f"NEWS_BLOCK:{ctx.get('calendar_status') or 'BLACKOUT'}"
    if not bool(ctx.get("is_active_session")):
        return f"SESSION_BLOCK:{ctx.get('session_name') or 'OFF_SESSION'}"
    return "NO_S1_TRIGGER"

SIX_TRACKS = (
    ("A_FROZEN_BASELINE", "BASELINE"),
    ("B_DET_CORRECTED", "TRACK_B_DET"),
    ("C_LLM_ADVISORY", "TRACK_C_LLM"),
    ("D_AUTONOMOUS_SHADOW", "SHADOW_AI"),
    ("E_V2_STRUCTURAL_RESEARCH", "TRACK_E_V2"),
    ("F_QUALIFIED_PORTFOLIO", "TRACK_F_PORT"),
)


def _pct(vals: list[float], p: float):
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _handle_sig(_signum, _frame):
    global _STOP
    _STOP = True


def _bg_task_worker(store: MemoryStore):
    """Dedicated background worker draining persistent SQLite task_queue without EVER blocking scanner loop."""
    sup = AutonomousSupervisor(store=store, model="qwen2.5:1.5b", allow_network=True)
    while not _STOP:
        try:
            res = sup.dispatch_next()
            if res is None:
                time.sleep(2.0)
        except Exception:
            time.sleep(3.0)


def _live_m5_indicators(m5: dict) -> tuple[float | None, float | None, float | None]:
    closes = [float(x) for x in ((m5 or {}).get("close") or [])]
    highs = [float(x) for x in ((m5 or {}).get("high") or [])]
    lows = [float(x) for x in ((m5 or {}).get("low") or [])]
    if len(closes) < 22:
        return None, None, None
    # EMA20
    k = 2.0 / 21.0
    e20 = sum(closes[:20]) / 20.0
    for v in closes[20:]:
        e20 = v * k + e20 * (1.0 - k)
    # ATR14 (simple recent 14 TR average matching fast causal live check)
    trs = [max(highs[j] - lows[j], abs(highs[j] - closes[j - 1]), abs(lows[j] - closes[j - 1])) for j in range(max(1, len(closes) - 14), len(closes))]
    atr5 = sum(trs) / max(1, len(trs))
    # RSI14
    diffs = [closes[j] - closes[j - 1] for j in range(max(1, len(closes) - 14), len(closes))]
    ag = sum(max(0.0, d) for d in diffs) / max(1, len(diffs))
    al = sum(max(0.0, -d) for d in diffs) / max(1, len(diffs))
    rsi5 = 100.0 if al <= 1e-12 else 100.0 - (100.0 / (1.0 + ag / al))
    return e20, atr5, rsi5


def _passes_live_r5_and_role10(cand: dict, ctx: dict, *, strict_role10: bool = False) -> tuple[bool, dict]:
    m5 = ctx.get("m5") or {}
    closes = m5.get("close") or []
    highs = m5.get("high") or []
    lows = m5.get("low") or []
    if len(closes) < 22:
        return False, {"reason": "INSUFFICIENT_M5"}
    e20, atr5, rsi5 = _live_m5_indicators(m5)
    if e20 is None or atr5 is None or rsi5 is None or atr5 <= 0:
        return False, {"reason": "INDICATOR_NA"}
    c = float(closes[-1])
    h = float(highs[-1])
    l = float(lows[-1])
    side = str(cand["side"]).upper()
    entry = float(cand["entry"])
    sl = float(cand["sl"])
    risk = max(0.5, abs(entry - sl))
    ema_dist_atr = ((c - e20) / atr5) if side == "BUY" else ((e20 - c) / atr5)
    rng_atr = (h - l) / max(0.2, atr5)
    if ema_dist_atr > 2.2 or rng_atr > 2.6:
        return False, {"reason": "R5_EXTENDED_OR_NEWS_SPIKE"}
    if (side == "BUY" and rsi5 >= 74.0) or (side == "SELL" and rsi5 <= 26.0):
        return False, {"reason": "R5_RSI_EXHAUSTION"}
    look_sw = highs[-21:-1] if side == "BUY" else lows[-21:-1]
    if look_sw:
        opp_px = float(max(look_sw) if side == "BUY" else min(look_sw))
        if (side == "BUY" and opp_px > entry) or (side == "SELL" and opp_px < entry):
            if abs(opp_px - entry) / risk < 0.55:
                return False, {"reason": "R5_LIQ_TRAP_PROXIMITY"}
    if strict_role10:
        adx_1h = float(ctx.get("adx_1h") or 22.0)
        atr_1h = float(ctx.get("atr_1h") or 15.0)
        rvol15 = float(ctx.get("rvol15") or 1.0)
        hr = datetime.now(timezone.utc).hour
        if not (7 <= hr <= 17) or rvol15 < 1.10 or (18.0 <= adx_1h < 23.0):
            return False, {"reason": "ROLE10_REGIME_SESSION_RVOL"}
        risk_atr = risk / max(1.0, atr_1h)
        if not (0.65 <= risk_atr <= 1.45):
            return False, {"reason": "ROLE10_SL_ATR_FIT"}
    return True, {"ema_dist_atr": round(ema_dist_atr, 2), "rsi5": round(rsi5, 2), "atr5": round(atr5, 2)}


def _compute_e4_entry(cand: dict, ctx: dict) -> float:
    m5 = ctx.get("m5") or {}
    closes = m5.get("close") or []
    opens = m5.get("open") or []
    if len(closes) < 22 or not opens:
        return float(cand["entry"])
    _, atr5, _ = _live_m5_indicators(m5)
    c = float(closes[-1])
    o = float(opens[-1])
    body = abs(c - o)
    pull = min(0.30 * float(atr5 or 2.0), 0.25 * body)
    return round(c - pull, 2) if str(cand["side"]).upper() == "BUY" else round(c + pull, 2)


def _with_uncertainty(m: dict) -> dict:
    n = int(m.get("closed_trades") or 0)
    wins = round((float(m["win_rate_pct"]) / 100.0) * n) if (n > 0 and m.get("win_rate_pct") is not None) else 0
    ci_lo, ci_hi = wilson_ci(wins, n)
    out = dict(m)
    out["win_rate_ci95_pct"] = [ci_lo, ci_hi] if ci_lo is not None else None
    out["insufficient_live_sample"] = n < 30
    return out


def run_service(poll_interval_sec: float = 15.0, max_cycles: int | None = None):
    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    store = MemoryStore()
    recovered = store.recover_interrupted_tasks()

    worker = threading.Thread(target=_bg_task_worker, args=(store,), daemon=True)
    worker.start()

    src = bqc.BiquoteSource(
        enable_stream=True,
        cache_path=str(SHADOW_CACHE_JSON),
        db_path=str(SHADOW_TEMP_DB),
        archive_dir=None,
    )
    llm = LLMClient(model="qwen2.5:1.5b")
    pre = PreSignalEngine(store=store, llm_client=llm)
    paper_single = ShadowPaperEngine(store=store, max_open_positions=1, cooldown_sec=600)
    paper_port = ShadowPaperEngine(store=store, max_open_positions=2, cooldown_sec=600)

    started = datetime.now(timezone.utc)
    cycles = 0
    verified_active_min = 0.0
    last_loop_t = time.perf_counter()
    tick_ring: list[dict] = []
    e2e_latencies_ms: list[float] = []
    det_only_latencies_ms: list[float] = []
    async_llm_latencies_ms: list[float] = []
    missed_entries_actual = 0

    coverage_stats = {
        "pre_signal_cycles": 0,
        "setups_prepared": 0,
        "expired_or_invalidated_analyses": 0,
        "actionable_candidates_seen": 0,
        "candidates_with_completed_ai_before_trigger": 0,
    }

    def _on_sl_hit(ev: dict):
        meta = ev["meta"]
        tr = ev["tr"]
        trade_rec = {
            "trade_ref": f"LIVE_{ev['track']}_{ev['trade_id']}",
            "strategy_id": tr["strategy_id"],
            "side": tr["side"],
            "entry": float(tr["entry"]),
            "sl": float(tr["sl"]),
            "tp": float(tr["tp"]),
            "net_r": float(ev["net_r"]),
            "dimensions": {
                "setup_snapshot": meta.get("setup_snapshot"),
                "approval_snapshot": meta.get("approval_snapshot"),
                "entry_fill_snapshot": meta.get("entry_fill_snapshot"),
                "exit_snapshot": meta.get("exit_snapshot"),
                "cost_usd": meta.get("cost_usd"),
            },
        }
        store.enqueue_task(
            task_type="INVESTIGATE_SL_TRADE",
            assigned_agent="sl_investigator",
            priority=2,
            payload={"trade_rec": trade_rec},
        )

    while not _STOP and (max_cycles is None or cycles < max_cycles):
        cycles += 1
        t_obs_start = time.perf_counter()
        dt_step_clamped = min(30.0, max(0.0, t_obs_start - last_loop_t))
        last_loop_t = t_obs_start
        try:
            ctx = build_verified_runtime_context(src=src)
            if ctx.get("bid") and ctx.get("ask"):
                tick_rec = {
                    "time_utc": ctx["observed_utc"],
                    "bid": float(ctx["bid"]),
                    "ask": float(ctx["ask"]),
                    "spread": float(ctx.get("spread") or 0.14),
                    "age_sec": ctx.get("tick_age_sec"),
                    "dq_ok": bool(ctx.get("data_quality_ok")),
                }
                tick_ring.append(tick_rec)
                if len(tick_ring) > 30:
                    tick_ring.pop(0)
                with open(TICKS_ARCHIVE_JSONL, "a", encoding="utf-8") as tf:
                    tf.write(json.dumps(tick_rec) + "\n")
                if ctx.get("data_quality_ok"):
                    verified_active_min += dt_step_clamped / 60.0

            prod_cfg = pp.get_production_config(None)

            # 1. Pre-signal setup detection + async LLM prep (off critical path)
            t_setup0 = time.perf_counter()
            setups = pre.compute_upcoming_setups(ctx)
            coverage_stats["pre_signal_cycles"] += 1
            coverage_stats["setups_prepared"] += len(setups)
            for s in setups:
                if float(s.get("preliminary_readiness_score", 0.0)) >= 0.50:
                    if pre.schedule_async_enrichment(s, allow_network=True):
                        if pre.last_async_enrichment_ms > 0:
                            async_llm_latencies_ms.append(float(pre.last_async_enrichment_ms))
                            if len(async_llm_latencies_ms) > 100:
                                async_llm_latencies_ms.pop(0)
            obs_to_setup_ms = (time.perf_counter() - t_setup0) * 1000.0

            # 2. Fast cached AI evidence lookup (NEVER calls Ollama synchronously here!)
            t_ai0 = time.perf_counter()
            cached_buy = pre.get_fresh_setup_evidence("BUY", ctx)
            cached_sell = pre.get_fresh_setup_evidence("SELL", ctx)
            ai_lookup_ms = (time.perf_counter() - t_ai0) * 1000.0

            # 3. Deterministic final trigger confirmation (S1 Baseline & V2 Experimental)
            t_det0 = time.perf_counter()
            cand_s1 = scap.evaluate_scalper_signal(
                src,
                trend_1h=ctx["h1_trend"],
                trend_4h=ctx["h4_trend"],
                atr_1h=ctx["atr_1h"],
                ignore_time=False,
                production_config=prod_cfg,
            )
            cand_v2 = None
            if (ctx.get("m5") or {}).get("close") and ctx.get("data_quality_ok") and not ctx.get("emergency_stop") and not ctx.get("news_blocked"):
                cand_v2 = detect_v2_structural_candidate(
                    ctx["m5"],
                    float(ctx.get("rvol15") or 1.0),
                    str(ctx.get("h1_trend") or "NEUTRAL"),
                    float(ctx.get("atr_1h") or 15.0),
                )
            det_confirm_ms = (time.perf_counter() - t_det0) * 1000.0
            det_only_latencies_ms.append(round(det_confirm_ms, 2))
            if len(det_only_latencies_ms) > 200:
                det_only_latencies_ms.pop(0)

            # 4. Update active paper orders across ALL 6 tracks identically
            m1_bars = src.get_rates("M1", 15) if hasattr(src, "get_rates") else None
            paper_single.step_lifecycle(ctx=ctx, tick_observations=tick_ring[-8:], m1_bars=m1_bars, on_sl_closed=_on_sl_hit)
            paper_port.step_lifecycle(ctx=ctx, tick_observations=tick_ring[-8:], m1_bars=m1_bars, on_sl_closed=_on_sl_hit)

            m5_times = (ctx.get("m5") or {}).get("time") or []
            bar_ts = int(m5_times[-1]) if m5_times else int(time.time())
            bar_iso = datetime.fromtimestamp(bar_ts, tz=timezone.utc).isoformat()
            pol_a = policy_for_mode("SINGLE_TP2").to_dict()
            pol_v4 = policy_for_mode("PARTIAL_BE_V4").to_dict()
            decision_rows = []
            base_row = {
                "cycle_utc": ctx.get("observed_utc"),
                "bar_time_utc": bar_iso,
                "quote_utc": (ctx.get("source_time_iso") or ctx.get("observed_utc")),
                "bid": ctx.get("bid"),
                "ask": ctx.get("ask"),
                "spread_usd": ctx.get("spread"),
                "tick_age_sec": ctx.get("tick_age_sec"),
                "market_state": ctx.get("market_state"),
                "data_quality_ok": ctx.get("data_quality_ok"),
            }

            if cand_s1:
                coverage_stats["actionable_candidates_seen"] += 1
                cached_side_ai = cached_buy if cand_s1["side"] == "BUY" else cached_sell
                if cached_side_ai is not None:
                    coverage_stats["candidates_with_completed_ai_before_trigger"] += 1
                else:
                    coverage_stats["expired_or_invalidated_analyses"] += 1

                t_ord0 = time.perf_counter()
                shadow_res = run_shadow_committee(
                    cand_s1,
                    ctx,
                    memory_store=store,
                    llm_client=None,
                    run_mode="CONTINUOUS_LIVE_SHADOW_FAST_PATH",
                    allow_llm_network=False,
                    advisory_mode=True,
                )
                adv_det = analyze_candidate_adversarial(cand_s1, ctx, llm_client=None, allow_llm=False)

                setup_snap = build_immutable_snapshot(ctx, phase="SETUP")
                approval_snap = build_immutable_snapshot(ctx, phase="APPROVAL")

                post_tick = src.get_tick() or {}
                live_fill_ref = float(post_tick.get("ask") if cand_s1["side"] == "BUY" else post_tick.get("bid") or cand_s1["entry"])
                entry_missed = (
                    (cand_s1["side"] == "BUY" and live_fill_ref > float(cand_s1["entry"]) + 0.50 * abs(float(cand_s1["entry"]) - float(cand_s1["sl"])))
                    or (cand_s1["side"] == "SELL" and live_fill_ref < float(cand_s1["entry"]) - 0.50 * abs(float(cand_s1["entry"]) - float(cand_s1["sl"])))
                )
                if entry_missed:
                    missed_entries_actual += 1

                order_create_ms = (time.perf_counter() - t_ord0) * 1000.0
                e2e_total_ms = (time.perf_counter() - t_obs_start) * 1000.0
                e2e_latencies_ms.append(round(e2e_total_ms, 2))
                if len(e2e_latencies_ms) > 200:
                    e2e_latencies_ms.pop(0)

                # Track A: Frozen Baseline
                res_a = paper_single.submit_signal_order(
                    track="BASELINE", strategy_id="S1_M5_DISP_ACTIVE", bar_time_sec=bar_ts,
                    side=cand_s1["side"], entry=cand_s1["entry"], sl=cand_s1["sl"], tp=cand_s1["tp2"],
                    ctx=ctx, e2e_latency_ms=e2e_total_ms, setup_snapshot=setup_snap, approval_snapshot=approval_snap,
                    policy=pol_a,
                )
                decision_rows.append({**base_row, "track": "BASELINE", "strategy_id": "S1_M5_DISP_ACTIVE",
                    "decision": "ACCEPTED" if res_a.get("accepted") else "REJECTED",
                    "side": cand_s1["side"], "entry": cand_s1["entry"], "sl": cand_s1["sl"], "tp": cand_s1["tp2"],
                    "exact_reason": "ACCEPTED_PENDING_LIMIT" if res_a.get("accepted") else str(res_a.get("reason"))})

                # Track B: Deterministic R5 Anti-Exhaustion/Trap Filter (no LLM, E1 limit)
                ok_r5, r5_meta = _passes_live_r5_and_role10(cand_s1, ctx, strict_role10=False)
                if ok_r5:
                    res_b = paper_single.submit_signal_order(
                        track="TRACK_B_DET", strategy_id="S1_M5_DISP_ACTIVE_R5", bar_time_sec=bar_ts,
                        side=cand_s1["side"], entry=cand_s1["entry"], sl=cand_s1["sl"], tp=cand_s1["tp2"],
                        ctx=ctx, e2e_latency_ms=e2e_total_ms,
                        setup_snapshot={**setup_snap, **r5_meta}, approval_snapshot=approval_snap,
                        policy=pol_v4,
                    )
                    b_dec, b_rsn = ("ACCEPTED" if res_b.get("accepted") else "REJECTED"), ("ACCEPTED_PENDING_LIMIT" if res_b.get("accepted") else str(res_b.get("reason")))
                else:
                    b_dec, b_rsn = "REJECTED", str(r5_meta.get("reason") or "R5_REJECT")
                decision_rows.append({**base_row, "track": "TRACK_B_DET", "strategy_id": "S1_M5_DISP_ACTIVE_R5",
                    "decision": b_dec, "side": cand_s1["side"], "entry": cand_s1["entry"], "sl": cand_s1["sl"], "tp": cand_s1["tp2"],
                    "exact_reason": b_rsn})

                # Track C: R5 + Improved E4_VOL_ADJUSTED_RETEST Entry (with cached AI advisory logged only)
                e4_entry = _compute_e4_entry(cand_s1, ctx)
                if ok_r5:
                    res_c = paper_single.submit_signal_order(
                        track="TRACK_C_LLM", strategy_id="S1_M5_DISP_R5_E4", bar_time_sec=bar_ts,
                        side=cand_s1["side"], entry=e4_entry, sl=cand_s1["sl"], tp=cand_s1["tp2"],
                        ctx=ctx, e2e_latency_ms=e2e_total_ms,
                        setup_snapshot={**setup_snap, "e4_entry": e4_entry, **r5_meta}, approval_snapshot=approval_snap,
                        policy=pol_v4,
                    )
                    c_dec, c_rsn = ("ACCEPTED" if res_c.get("accepted") else "REJECTED"), ("ACCEPTED_PENDING_LIMIT" if res_c.get("accepted") else str(res_c.get("reason")))
                else:
                    c_dec, c_rsn = "REJECTED", str(r5_meta.get("reason") or "R5_REJECT")
                decision_rows.append({**base_row, "track": "TRACK_C_LLM", "strategy_id": "S1_M5_DISP_R5_E4",
                    "decision": c_dec, "side": cand_s1["side"], "entry": e4_entry, "sl": cand_s1["sl"], "tp": cand_s1["tp2"],
                    "exact_reason": c_rsn})

                # Track D: 10-Role Deterministic Gate + E4 + Mandatory Safety Audit (never LLM veto)
                ok_r10, r10_meta = _passes_live_r5_and_role10(cand_s1, ctx, strict_role10=True)
                if ok_r10 and adv_det["mandatory_safety_ok"] and shadow_res["shadow_action"] == "APPROVED_SHADOW":
                    res_d = paper_single.submit_signal_order(
                        track="SHADOW_AI", strategy_id="S1_M5_DISP_ROLE10_E4", bar_time_sec=bar_ts,
                        side=cand_s1["side"], entry=e4_entry, sl=cand_s1["sl"], tp=cand_s1["tp2"],
                        ctx=ctx, e2e_latency_ms=e2e_total_ms,
                        setup_snapshot={**setup_snap, **r10_meta}, approval_snapshot=approval_snap,
                        policy=pol_v4,
                    )
                    d_dec, d_rsn = ("ACCEPTED" if res_d.get("accepted") else "REJECTED"), ("ACCEPTED_PENDING_LIMIT" if res_d.get("accepted") else str(res_d.get("reason")))
                else:
                    d_dec = "REJECTED"
                    d_rsn = str(r10_meta.get("reason") if not ok_r10 else ("ADV_SAFETY_REJECT" if not adv_det["mandatory_safety_ok"] else shadow_res.get("shadow_action")))
                decision_rows.append({**base_row, "track": "SHADOW_AI", "strategy_id": "S1_M5_DISP_ROLE10_E4",
                    "decision": d_dec, "side": cand_s1["side"], "entry": e4_entry, "sl": cand_s1["sl"], "tp": cand_s1["tp2"],
                    "exact_reason": d_rsn})

                # Track F (S1 R5+E4 leg): Portfolio conc=2
                if ok_r5:
                    paper_port.submit_signal_order(
                        track="TRACK_F_PORT", strategy_id="S1_M5_DISP_R5_E4", bar_time_sec=bar_ts,
                        side=cand_s1["side"], entry=e4_entry, sl=cand_s1["sl"], tp=cand_s1["tp2"],
                        ctx=ctx, e2e_latency_ms=e2e_total_ms, setup_snapshot=setup_snap, approval_snapshot=approval_snap,
                        policy=pol_v4,
                    )

                store.record_latency_telemetry(
                    bar_time_utc=bar_iso, side=cand_s1["side"], obs_to_setup_ms=round(obs_to_setup_ms, 2),
                    ai_lookup_ms=round(ai_lookup_ms, 2), det_confirm_ms=round(det_confirm_ms, 2),
                    order_create_ms=round(order_create_ms, 2), e2e_total_ms=round(e2e_total_ms, 2),
                    missed_due_to_delay=entry_missed, notes=f"6-track shadow={shadow_res['shadow_action']} cached_ai={bool(cached_side_ai)}",
                )
            else:
                e2e_wait_ms = round((time.perf_counter() - t_obs_start) * 1000.0, 2)
                e2e_latencies_ms.append(e2e_wait_ms)
                if len(e2e_latencies_ms) > 200:
                    e2e_latencies_ms.pop(0)
                wait_rsn = _base_wait_reason(ctx)
                for t_lbl, sid_lbl in (("BASELINE", "S1_M5_DISP_ACTIVE"), ("TRACK_B_DET", "S1_M5_DISP_ACTIVE_R5"), ("TRACK_C_LLM", "S1_M5_DISP_R5_E4"), ("SHADOW_AI", "S1_M5_DISP_ROLE10_E4")):
                    decision_rows.append({**base_row, "track": t_lbl, "strategy_id": sid_lbl,
                        "decision": "REJECTED", "side": "", "entry": "", "sl": "", "tp": "", "exact_reason": wait_rsn})
                if cycles % 8 == 1:
                    run_shadow_committee(None, ctx, memory_store=store, llm_client=None, run_mode="CONTINUOUS_LIVE_WAIT", allow_llm_network=False)

            _append_decision_rows(decision_rows)

            # Track E & Track F (V2 leg): Experimental V2_M5_DISP_CONT_STRUCTURAL with R5+E4
            if cand_v2:
                ok_v2, _ = _passes_live_r5_and_role10(cand_v2, ctx, strict_role10=False)
                if ok_v2:
                    v2_bar = int(cand_v2["bar_time"])
                    v2_e4 = _compute_e4_entry(cand_v2, ctx)
                    v2_snap = build_immutable_snapshot(ctx, phase="SETUP")
                    paper_single.submit_signal_order(
                        track="TRACK_E_V2", strategy_id="V2_M5_DISP_R5_E4", bar_time_sec=v2_bar,
                        side=cand_v2["side"], entry=v2_e4, sl=cand_v2["sl"], tp=cand_v2["tp2"],
                        ctx=ctx, e2e_latency_ms=round(det_confirm_ms, 2), setup_snapshot=v2_snap, approval_snapshot=v2_snap,
                        policy=pol_v4,
                    )
                    paper_port.submit_signal_order(
                        track="TRACK_F_PORT", strategy_id="V2_M5_DISP_R5_E4", bar_time_sec=v2_bar,
                        side=cand_v2["side"], entry=v2_e4, sl=cand_v2["sl"], tp=cand_v2["tp2"],
                        ctx=ctx, e2e_latency_ms=round(det_confirm_ms, 2), setup_snapshot=v2_snap, approval_snapshot=v2_snap,
                        policy=pol_v4,
                    )

            elapsed_min = round((datetime.now(timezone.utc) - started).total_seconds() / 60.0, 2)
            tracks_map = {}
            for disp_name, db_key in SIX_TRACKS:
                tr_rows = store.get_shadow_trades(track=db_key, limit=250)
                tracks_map[disp_name] = _with_uncertainty(compute_track_metrics(tr_rows, verified_active_min))

            ft_live = json.loads(FORWARD_TEST_STATE_JSON.read_text(encoding="utf-8")) if FORWARD_TEST_STATE_JSON.exists() else {}
            tot_cands = coverage_stats["actionable_candidates_seen"]
            cov_pct = round((coverage_stats["candidates_with_completed_ai_before_trigger"] / tot_cands) * 100.0, 2) if tot_cands > 0 else None

            status_doc = {
                "updated_utc": datetime.now(timezone.utc).isoformat(),
                "service_status": "RUNNING",
                "cycles_completed": cycles,
                "recovered_tasks_on_boot": recovered,
                "elapsed_min": elapsed_min,
                "verified_active_market_min": round(verified_active_min, 2),
                "ollama_probe": llm.probe_live_endpoint(),
                "live_tick": {"bid": ctx.get("bid"), "ask": ctx.get("ask"), "spread": ctx["spread"], "age_sec": ctx["tick_age_sec"], "regime": ctx["market_regime"], "h4_bars": ctx["h4_bars"], "h1_trend": ctx["h1_trend"], "rvol15": ctx["rvol15"]},
                "scanner_det_avg_ms": round(sum(det_only_latencies_ms) / max(1, len(det_only_latencies_ms)), 2),
                "det_percentiles_ms": {"p50": _pct(det_only_latencies_ms, 50), "p95": _pct(det_only_latencies_ms, 95), "p99": _pct(det_only_latencies_ms, 99)},
                "e2e_signal_latency_avg_ms": round(sum(e2e_latencies_ms) / max(1, len(e2e_latencies_ms)), 2),
                "e2e_signal_latency_last_ms": e2e_latencies_ms[-1] if e2e_latencies_ms else None,
                "e2e_percentiles_ms": {"p50": _pct(e2e_latencies_ms, 50), "p95": _pct(e2e_latencies_ms, 95), "p99": _pct(e2e_latencies_ms, 99)},
                "async_llm_last_ms": pre.last_async_enrichment_ms,
                "async_llm_percentiles_ms": {"p50": _pct(async_llm_latencies_ms, 50), "p95": _pct(async_llm_latencies_ms, 95), "p99": _pct(async_llm_latencies_ms, 99)},
                "pre_signal_coverage": {**coverage_stats, "coverage_pct": cov_pct, "status": "INSUFFICIENT_ACTIONABLE_EVENTS" if tot_cands == 0 else "ACTIVE"},
                "missed_entries_actual_price_runaway": missed_entries_actual,
                "six_tracks_live_paper": tracks_map,
                "baseline_live_paper": tracks_map["A_FROZEN_BASELINE"],
                "shadow_ai_live_paper": tracks_map["D_AUTONOMOUS_SHADOW"],
                "baseline_4h_forward_test": {
                    "run_id": ft_live.get("run_id"),
                    "status": ft_live.get("status"),
                    "completion_verdict": ft_live.get("completion_verdict"),
                    "wall_clock_elapsed_min": ft_live.get("wall_clock_elapsed_min"),
                    "market_active_duration_min": ft_live.get("market_active_duration_min"),
                    "verified_observation_duration_min": ft_live.get("verified_observation_duration_min"),
                    "total_scans": ft_live.get("total_scans"),
                    "active_market_min": ft_live.get("market_active_duration_min") or ft_live.get("active_market_min"),
                    "buy_signals": ft_live.get("buy_signals"),
                    "sell_signals": ft_live.get("sell_signals"),
                    "wait_decisions": ft_live.get("wait_decisions"),
                },
                "memory_stats": store.get_stats(),
            }
            (LOGS_DIR / "continuous_shadow_comparison.json").write_text(json.dumps(status_doc, indent=2, default=str), encoding="utf-8")
        except Exception as exc:
            investigate_incident("CONTINUOUS_SHADOW_LOOP_ERROR", {"error": str(exc)}, memory_store=store)

        if max_cycles is not None and cycles >= max_cycles:
            break
        spent = time.perf_counter() - t_obs_start
        sleep_s = max(1.0, poll_interval_sec - spent)
        for _ in range(int(sleep_s)):
            if _STOP:
                break
            time.sleep(1.0)


if __name__ == "__main__":
    cycles_arg = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run_service(poll_interval_sec=15.0, max_cycles=cycles_arg)
