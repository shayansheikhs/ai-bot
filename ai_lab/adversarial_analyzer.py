"""
Deep Adversarial Signal Analyzer (`ai_lab/adversarial_analyzer.py`) with Deterministic Verification.
Evaluates all 11 required dimensions (bullish case, bearish case, market structure, liquidity/stop-hunt,
momentum/displacement, RVOL, entry timing, structural SL placement, news/volatility, execution quality,
risk exposure) backed by supporting calculations + timestamped evidence + deterministic cross-checking.
Never cuts valid early momentum purely on unvalidated heuristics; mandatory safety failures ALWAYS block.
"""
from __future__ import annotations

from datetime import datetime, timezone
from llm_client import LLMClient


def verify_ai_claim_against_facts(ai_text: str, facts: dict) -> dict:
    """Independent deterministic checker detecting numeric contradictions/hallucinations in LLM prose."""
    low = str(ai_text or "").lower()
    contradictions = []
    side = str(facts.get("side") or "").upper()
    entry = float(facts.get("entry") or 0.0)
    sl = float(facts.get("sl") or 0.0)

    if side == "BUY" and sl < entry and ("software defect" in low or "sl should be above" in low):
        contradictions.append("LLM erroneously claimed BUY stop-loss below entry is a defect.")
    if side == "SELL" and sl > entry and ("software defect" in low or "sl should be below" in low):
        contradictions.append("LLM erroneously claimed SELL stop-loss above entry is a defect.")
    if bool(facts.get("news_blocked")) and "no news" in low:
        contradictions.append("LLM claimed no news while verified calendar reported active blackout/fail-closed.")
    if not bool(facts.get("news_blocked")) and "news blackout" in low and "no news blackout" not in low:
        contradictions.append("LLM claimed active news blackout when calendar was CLEAR.")

    return {
        "deterministic_cross_check_passed": len(contradictions) == 0,
        "contradictions_detected": contradictions,
    }


def analyze_candidate_adversarial(
    candidate: dict,
    ctx: dict,
    *,
    llm_client: LLMClient | None = None,
    allow_llm: bool = False,
) -> dict:
    """Produce structured 11-dimension adversarial dossier with timestamped evidence & deterministic checks."""
    now_iso = datetime.now(timezone.utc).isoformat()
    side = str(candidate["side"]).upper()
    entry = float(candidate["entry"])
    sl = float(candidate["sl"])
    tp = float(candidate.get("tp2") or candidate.get("tp1") or candidate.get("tp"))
    risk_usd = round(abs(entry - sl), 3)
    reward_usd = round(abs(tp - entry), 3)
    gross_rr = round(reward_usd / max(0.01, risk_usd), 3)

    atr_1h = max(4.0, float(ctx.get("atr_1h") or 15.0))
    adx_1h = float(ctx.get("adx_1h") or 22.0)
    h1_tr = str(ctx.get("h1_trend") or "NEUTRAL")
    h4_tr = str(ctx.get("h4_trend") or "NEUTRAL")
    rvol15 = float(candidate.get("rvol15") or ctx.get("rvol15") or 1.0)
    eff5 = float(candidate.get("eff5") or 0.6)
    body5 = float(candidate.get("body5") or 2.0)
    spread = float(ctx.get("spread") if ctx.get("spread") is not None else 0.14)
    tick_age = float(ctx.get("tick_age_sec") if ctx.get("tick_age_sec") is not None else 0.5)
    news_blocked = bool(ctx.get("news_blocked", False))
    emergency_stop = bool(ctx.get("emergency_stop", False))
    dq_ok = bool(ctx.get("data_quality_ok", True))

    m5 = ctx.get("m5") or {}
    highs = m5.get("high") or []
    lows = m5.get("low") or []
    swing_hi = round(max(float(x) for x in highs[-12:]), 2) if highs else round(entry + 5.0, 2)
    swing_lo = round(min(float(x) for x in lows[-12:]), 2) if lows else round(entry - 5.0, 2)

    stop_hunt_dist = round(abs(sl - (swing_lo if side == "BUY" else swing_hi)), 2)
    sl_atr_ratio = round(risk_usd / atr_1h, 3)
    friction_pct_of_r = round((0.37 / max(0.5, risk_usd)) * 100.0, 2)  # Extra slippage+comm; spread in Bid/Ask

    mandatory_safety_ok = (
        not news_blocked
        and not emergency_stop
        and dq_ok
        and spread <= 0.80
        and tick_age <= 20.0
        and ((side == "BUY" and sl < entry < tp) or (side == "SELL" and tp < entry < sl))
        and risk_usd >= 1.50
    )

    dimensions = {
        "timestamp_utc": now_iso,
        "bullish_case": f"H1={h1_tr}, H4={h4_tr}, M5 displacement body=${body5:.2f} (eff={eff5:.2f}), target upside=${reward_usd:.2f}.",
        "bearish_case": f"Immediate swing liquidity at [${swing_lo:.2f}..${swing_hi:.2f}]; spread=${spread:.2f}, H4={h4_tr}, SL/ATR={sl_atr_ratio:.2f}x.",
        "market_structure": {"h4_trend": h4_tr, "h1_trend": h1_tr, "aligned": (side == "BUY" and (h4_tr == "BULL" or (h4_tr == "NEUTRAL" and h1_tr == "BULL"))) or (side == "SELL" and (h4_tr == "BEAR" or (h4_tr == "NEUTRAL" and h1_tr == "BEAR")))},
        "liquidity_and_stop_hunt_risk": {"swing_low": swing_lo, "swing_high": swing_hi, "sl_buffer_beyond_swing_usd": stop_hunt_dist},
        "momentum_and_displacement": {"body5_usd": round(body5, 2), "eff5": round(eff5, 3), "adx_1h_advisory": round(adx_1h, 2)},
        "relative_volume": {"rvol15": round(rvol15, 2), "passes_1x": rvol15 >= 1.0},
        "entry_timing": {"order_type": "LIMIT", "entry": round(entry, 2), "trigger_distance_usd": round(abs(entry - float(ctx.get("mid") or entry)), 2)},
        "structural_sl_placement": {"sl": round(sl, 2), "risk_usd": risk_usd, "sl_atr_ratio": sl_atr_ratio, "gross_rr": gross_rr},
        "news_and_volatility": {"news_blocked": news_blocked, "calendar_status": ctx.get("calendar_status"), "atr_1h": round(atr_1h, 2)},
        "execution_quality": {"spread_usd": spread, "tick_age_sec": tick_age, "data_quality_ok": dq_ok, "extra_friction_pct_of_r": friction_pct_of_r},
        "risk_exposure": {"mandatory_safety_ok": mandatory_safety_ok, "emergency_stop": emergency_stop},
    }

    ai_synthesis = None
    cross_check = {"deterministic_cross_check_passed": True, "contradictions_detected": []}
    engine_mode = "DETERMINISTIC_VERIFIED"
    if allow_llm and llm_client is not None:
        res = llm_client.chat_with_tools(
            [
                {
                    "role": "user",
                    "content": (
                        f"Adversarial review XAU/USD {side}: Entry={entry:.2f}, SL={sl:.2f}, TP={tp:.2f}, "
                        f"H4={h4_tr}, H1={h1_tr}, RVOL={rvol15:.2f}, SL/ATR={sl_atr_ratio:.2f}, NewsBlocked={news_blocked}. "
                        "State top bullish point and top invalidation risk concisely."
                    ),
                }
            ],
            allow_network=True,
            num_predict=90,
        )
        engine_mode = str(res.get("engine_mode") or "DETERMINISTIC_VERIFIED")
        ai_synthesis = str(res.get("content") or "")[:280]
        cross_check = verify_ai_claim_against_facts(
            ai_synthesis,
            {"side": side, "entry": entry, "sl": sl, "news_blocked": news_blocked},
        )

    return {
        "decision": "APPROVED" if mandatory_safety_ok else "BLOCKED_SAFETY",
        "mandatory_safety_ok": mandatory_safety_ok,
        "dimensions": dimensions,
        "engine_mode": engine_mode,
        "ai_synthesis": ai_synthesis,
        "deterministic_verification": cross_check,
    }
