"""
strategy_families.py - Canonical Executable Multi-Strategy Implementations (Families A-G).

Single source of truth shared identically across:
  - Live Dashboard Strategy Diagnostics (`/api/strategy_diagnostics`)
  - Research, Walk-Forward, Frozen OOS, and Cost-Stress Validation
  - Production & Forward Testing Evaluation

Strict Rules:
  - Independent entry routes: Continuation, Breakout, Transition, OB/FVG, Range Reversal,
    and Scalper do NOT require reversal liquidity sweeps.
  - Every strategy evaluates causal completed candles only (`m5`, `m15`, `h1`, `h4`).
  - Qualification status (`PRODUCTION`, `RESEARCH`, `DISABLED_NO_DATA`) lives in
    `strategy_registry.py`; no strategy enters production without passing OOS validation.
"""

import agent_3_smc_structure as a3
import agent_scalper as scap
import gold_config as cfg
import indicators as ind

STRATEGY_FAMILIES = (
    "LIQUIDITY_REVERSAL",
    "MOMENTUM_CONTINUATION",
    "BREAKOUT_RETEST",
    "INTRADAY_TRANSITION",
    "OB_FVG_CONTINUATION",
    "RANGE_REVERSAL",
    "S1_M5_DISP_ACTIVE",
)

FAMILY_META = {
    "LIQUIDITY_REVERSAL": {
        "name": "Liquidity Sweep + Reclaim + MSS Reversal",
        "version": "2.0",
        "category": "reversal",
        "expiry_bars": 6,
    },
    "MOMENTUM_CONTINUATION": {
        "name": "Momentum BOS + HL/LH Pullback Continuation",
        "version": "2.0",
        "category": "continuation",
        "expiry_bars": 4,
    },
    "BREAKOUT_RETEST": {
        "name": "Range Breakout + Retest Confirmation",
        "version": "2.0",
        "category": "breakout",
        "expiry_bars": 6,
    },
    "INTRADAY_TRANSITION": {
        "name": "Intraday H4-Neutral/Emerging Structure Transition",
        "version": "2.0",
        "category": "continuation",
        "expiry_bars": 6,
    },
    "OB_FVG_CONTINUATION": {
        "name": "Order Block / FVG Mitigated Pullback Continuation",
        "version": "2.0",
        "category": "continuation",
        "expiry_bars": 6,
    },
    "RANGE_REVERSAL": {
        "name": "Range Boundary Rejection / Failed Breakout Reversal",
        "version": "2.0",
        "category": "mean_reversion",
        "expiry_bars": 4,
    },
    "S1_M5_DISP_ACTIVE": {
        "name": "Scalper M5 Displacement Impulse (S1)",
        "version": "4.0",
        "category": "scalper",
        "expiry_bars": 4,
    },
}


def _make_out(
    sid,
    detected=False,
    status="WAITING FOR CONFIRMATION",
    side=None,
    stage="IDLE",
    reasons=None,
    entry=None,
    sl=None,
    tp1=None,
    tp2=None,
    order_type="LIMIT",
    expiry_bars=None,
    limit_bars=None,
    meta=None,
):
    fm = FAMILY_META[sid]
    sl_dist = round(abs(float(entry) - float(sl)), 2) if (entry is not None and sl is not None) else None
    net_rr = None
    if sl_dist and sl_dist > 0 and tp1 is not None and entry is not None:
        reward = abs(float(tp1) - float(entry))
        net_rr = round(max(0.0, reward - 0.52) / sl_dist, 2)
    return {
        "strategy_id": sid,
        "name": fm["name"],
        "version": fm["version"],
        "category": fm["category"],
        "executable": True,
        "detected": bool(detected),
        "status": status,
        "side": side,
        "stage": stage,
        "rejection_reasons": list(reasons or []),
        "entry": round(float(entry), 2) if entry is not None else None,
        "sl": round(float(sl), 2) if sl is not None else None,
        "tp1": round(float(tp1), 2) if tp1 is not None else None,
        "tp2": round(float(tp2), 2) if tp2 is not None else None,
        "sl_dist": sl_dist,
        "net_rr": net_rr,
        "order_type": order_type,
        "expiry_bars": int(expiry_bars or fm["expiry_bars"]),
        "limit_bars": int(limit_bars if limit_bars is not None else fm["expiry_bars"]),
        "meta": meta or {},
    }


def _check_common_guards(sid, spread, news_blocked, max_spread=None):
    if news_blocked:
        return _make_out(sid, False, "REJECTED", stage="NEWS_BLOCKED", reasons=["High-impact news / calendar fail-closed block"])
    msp = float(max_spread if max_spread is not None else getattr(cfg, "MAX_SPREAD_USD", 1.50))
    if float(spread or 0.0) > msp:
        return _make_out(sid, False, "REJECTED", stage="SPREAD_BLOCKED", reasons=[f"Spread ${float(spread):.2f} > max ${msp:.2f}"])
    return None


def _eval_liquidity_reversal(h4_tier, h1, m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "LIQUIDITY_REVERSAL"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if not m15 or len(m15.get("close") or []) < 25 or not m5 or len(m5.get("close") or []) < 8:
        return _make_out(sid, False, "REJECTED", reasons=["Insufficient M15/M5 candles"])

    hi15, lo15, op15, cl15 = m15["high"], m15["low"], m15["open"], m15["close"]
    atr_v = max(float(atr_1h or 15.0), 5.0)
    prev_hi = max(hi15[-18:-2])
    prev_lo = min(lo15[-18:-2])

    ev15 = a3.detect_structure_events(m15, atr_val=atr_v, timeframe="M15")
    best_fail = None
    for side in ("BUY", "SELL"):
        # Allow reversal when not battling runaway opposite strong trend
        if side == "BUY" and h4_tier == "STRONG_BEAR":
            best_fail = best_fail or (side, "HTF STRONG_BEAR opposes reversal BUY")
            continue
        if side == "SELL" and h4_tier == "STRONG_BULL":
            best_fail = best_fail or (side, "HTF STRONG_BULL opposes reversal SELL")
            continue

        if side == "BUY":
            swept = any(lo15[-k] < prev_lo and cl15[-k] > prev_lo for k in (1, 2, 3))
            sw_ext = min(lo15[-4:])
        else:
            swept = any(hi15[-k] > prev_hi and cl15[-k] < prev_hi for k in (1, 2, 3))
            sw_ext = max(hi15[-4:])

        if not swept:
            continue

        mss = any(e.get("direction") == side and (e.get("type") or e.get("event")) in ("MSS", "CHoCH", "BOS") for e in ev15[-6:])
        if not mss:
            best_fail = (side, "Sweep+reclaim found; awaiting M15 MSS/CHoCH")
            continue

        body15 = abs(cl15[-1] - op15[-1])
        c5, o5 = m5["close"][-1], m5["open"][-1]
        disp_ok = body15 >= 0.25 * atr_v or abs(c5 - o5) >= 0.18 * atr_v
        if not disp_ok:
            best_fail = (side, "MSS confirmed; awaiting displacement impulse")
            continue

        za = a3.audit_candidate_zones(m15, side, atr_v, cl15[-1])
        cz = za.get("candidate_zones") or []
        if not cz:
            best_fail = (side, "Displacement confirmed; no valid FVG/OB zone")
            continue

        top_z = cz[-1]
        entry = round(0.5 * (float(top_z["top"]) + float(top_z["bottom"])), 2)
        sl = round(sw_ext - max(1.5, 0.15 * atr_v), 2) if side == "BUY" else round(sw_ext + max(1.5, 0.15 * atr_v), 2)
        sl_dist = abs(entry - sl)
        if sl_dist < max(3.0, 0.45 * atr_v) or sl_dist > max(24.0, 1.80 * atr_v):
            best_fail = (side, f"SL distance ${sl_dist:.2f} outside ATR bounds")
            continue

        tp1 = round(entry + (1.8 * sl_dist if side == "BUY" else -1.8 * sl_dist), 2)
        tp2 = round(entry + (2.8 * sl_dist if side == "BUY" else -2.8 * sl_dist), 2)
        return _make_out(
            sid, True, "DETECTED", side=side, stage="ENTRY_CONFIRMED",
            entry=entry, sl=sl, tp1=tp1, tp2=tp2, order_type="LIMIT",
            meta={"sweep_extreme": round(sw_ext, 2), "zone_count": len(cz)},
        )

    if best_fail:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=best_fail[0], stage="SETUP_DETECTED", reasons=[best_fail[1]])
    return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=["No recent 16-bar M15 liquidity sweep + reclaim"])


def _eval_momentum_continuation(h4_tier, h1_trend, h1, m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "MOMENTUM_CONTINUATION"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if not m15 or len(m15.get("close") or []) < 25 or not m5 or len(m5.get("close") or []) < 8:
        return _make_out(sid, False, "REJECTED", reasons=["Insufficient M15/M5 candles"])

    atr_v = max(float(atr_1h or 15.0), 5.0)
    side = None
    if h4_tier in ("BULL", "STRONG_BULL", "EMERGING_BULL") and h1_trend == "BULL":
        side = "BUY"
    elif h4_tier in ("BEAR", "STRONG_BEAR", "EMERGING_BEAR") and h1_trend == "BEAR":
        side = "SELL"
    if side is None:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"4H ({h4_tier}) and 1H ({h1_trend}) directional momentum not aligned"])

    ev15 = a3.detect_structure_events(m15, atr_val=atr_v, timeframe="M15")
    bos_ok = any(e.get("direction") == side and (e.get("type") or e.get("event")) in ("BOS", "MSS", "CHoCH") for e in ev15[-6:])
    if not bos_ok:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=side, stage="BIAS_ALIGNED", reasons=[f"Awaiting M15 {side} BOS confirmation"])

    sw15 = a3.detect_swings(m15, n_left=2, n_right=2, timeframe="M15")
    same_sw = [s["price"] for s in sw15 if s.get("kind") == ("low" if side == "BUY" else "high")]
    hl_lh_ok = len(same_sw) >= 2 and ((same_sw[-1] > same_sw[-2]) if side == "BUY" else (same_sw[-1] < same_sw[-2]))
    if not hl_lh_ok:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=side, stage="STRUCTURE_CONFIRMED", reasons=[f"Awaiting M15 {'HL' if side=='BUY' else 'LH'} swing sequence"])

    o5, h5, l5, c5 = m5["open"][-1], m5["high"][-1], m5["low"][-1], m5["close"][-1]
    rng5 = max(h5 - l5, 0.01)
    body5 = abs(c5 - o5)
    eff5 = body5 / rng5
    m5_disp = ((c5 > o5) if side == "BUY" else (c5 < o5)) and body5 >= max(2.5, 0.16 * atr_v) and eff5 >= 0.45
    if not m5_disp:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=side, stage="RETEST_PENDING", reasons=["Awaiting M5 continuation displacement candle"])

    if side == "BUY":
        entry = round(c5 - 0.35 * (c5 - l5), 2)
        sl = round(min(m5["low"][-6:]) - max(1.2, 0.10 * atr_v), 2)
    else:
        entry = round(c5 + 0.35 * (h5 - c5), 2)
        sl = round(max(m5["high"][-6:]) + max(1.2, 0.10 * atr_v), 2)

    sl_dist = abs(entry - sl)
    if sl_dist < max(3.0, 0.45 * atr_v) or sl_dist > max(22.0, 1.65 * atr_v):
        return _make_out(sid, False, "REJECTED", side=side, stage="RISK_REJECTED", reasons=[f"SL distance ${sl_dist:.2f} outside ATR bounds"])

    # Check structural runway toward recent 48-bar H1 swing extreme
    if h1 and len(h1.get("high") or []) >= 20:
        tgt_lvl = max(h1["high"][-48:]) if side == "BUY" else min(h1["low"][-48:])
        runway_r = ((tgt_lvl - entry) / sl_dist) if side == "BUY" else ((entry - tgt_lvl) / sl_dist)
        if runway_r < 0.8:
            return _make_out(sid, False, "REJECTED", side=side, stage="RUNWAY_BLOCKED", reasons=[f"Liquidity runway {runway_r:.2f}R < 0.80R to prior H1 extreme"])

    tp1 = round(entry + (1.6 * sl_dist if side == "BUY" else -1.6 * sl_dist), 2)
    tp2 = round(entry + (2.5 * sl_dist if side == "BUY" else -2.5 * sl_dist), 2)
    return _make_out(
        sid, True, "DETECTED", side=side, stage="ENTRY_CONFIRMED",
        entry=entry, sl=sl, tp1=tp1, tp2=tp2, order_type="LIMIT",
        meta={"h4_tier": h4_tier, "h1_trend": h1_trend, "body5": round(body5, 2)},
    )


def _eval_breakout_retest(m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "BREAKOUT_RETEST"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if not m15 or len(m15.get("close") or []) < 30 or not m5 or len(m5.get("close") or []) < 6:
        return _make_out(sid, False, "REJECTED", reasons=["Insufficient M15/M5 candles"])

    atr_v = max(float(atr_1h or 15.0), 5.0)
    hi15, lo15, cl15, op15 = m15["high"], m15["low"], m15["close"], m15["open"]
    # Prior consolidation box [-28:-8] (20 bars ending 8 bars ago)
    box_hi = max(hi15[-28:-8])
    box_lo = min(lo15[-28:-8])
    box_w = box_hi - box_lo
    if box_w <= 0 or box_w > 2.6 * atr_v:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"No compact consolidation box ({box_w:.1f} vs {2.6*atr_v:.1f})"])

    # Look for confirmed breakout candle in [-8:-1] followed by retest touch in last 2 M15 bars
    c5, o5 = m5["close"][-1], m5["open"][-1]
    tol = 0.30 * atr_v
    for side in ("BUY", "SELL"):
        bo_idx = None
        for idx in range(len(cl15) - 8, len(cl15) - 1):
            body_k = abs(cl15[idx] - op15[idx])
            if side == "BUY" and cl15[idx] > box_hi + 0.10 * atr_v and body_k >= 0.25 * atr_v:
                bo_idx = idx
                break
            if side == "SELL" and cl15[idx] < box_lo - 0.10 * atr_v and body_k >= 0.25 * atr_v:
                bo_idx = idx
                break
        if bo_idx is None:
            continue

        if side == "BUY":
            retested = min(lo15[bo_idx + 1 :]) <= box_hi + tol and cl15[-1] >= box_hi - 0.10 * atr_v
            conf = c5 > o5 and cl15[-1] > box_hi
            if retested and conf:
                entry = round(c5, 2)
                sl = round(min(box_hi - 0.55 * atr_v, min(lo15[bo_idx + 1 :]) - 1.5), 2)
                sl_dist = abs(entry - sl)
                if max(3.0, 0.45 * atr_v) <= sl_dist <= max(24.0, 1.75 * atr_v):
                    return _make_out(
                        sid, True, "DETECTED", side="BUY", stage="ENTRY_CONFIRMED",
                        entry=entry, sl=sl, tp1=round(entry + 1.8 * sl_dist, 2), tp2=round(entry + 2.8 * sl_dist, 2),
                        order_type="MARKET", meta={"box_hi": round(box_hi, 2), "box_lo": round(box_lo, 2)},
                    )
        else:
            retested = max(hi15[bo_idx + 1 :]) >= box_lo - tol and cl15[-1] <= box_lo + 0.10 * atr_v
            conf = c5 < o5 and cl15[-1] < box_lo
            if retested and conf:
                entry = round(c5, 2)
                sl = round(max(box_lo + 0.55 * atr_v, max(hi15[bo_idx + 1 :]) + 1.5), 2)
                sl_dist = abs(entry - sl)
                if max(3.0, 0.45 * atr_v) <= sl_dist <= max(24.0, 1.75 * atr_v):
                    return _make_out(
                        sid, True, "DETECTED", side="SELL", stage="ENTRY_CONFIRMED",
                        entry=entry, sl=sl, tp1=round(entry - 1.8 * sl_dist, 2), tp2=round(entry - 2.8 * sl_dist, 2),
                        order_type="MARKET", meta={"box_hi": round(box_hi, 2), "box_lo": round(box_lo, 2)},
                    )
        return _make_out(sid, False, "WAITING FOR RETEST", side=side, stage="RETEST_PENDING", reasons=[f"{side} breakout detected; awaiting retest/hold at {'$' + str(round(box_hi if side=='BUY' else box_lo, 2))}"])

    return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="SETUP_DETECTED", reasons=["Consolidation box active; awaiting breakout with displacement"])


def _eval_intraday_transition(h4_tier, h1_trend, h1, m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "INTRADAY_TRANSITION"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if h4_tier in ("STRONG_BULL", "STRONG_BEAR"):
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"H4 already strong trend ({h4_tier}); transition route applies to neutral/emerging"])

    # Evaluate preferred side(s) using fixed canonical function in agent_3_smc_structure
    sides = ("BUY", "SELL")
    if h4_tier in ("BULL", "EMERGING_BULL") or h1_trend == "BULL":
        sides = ("BUY", "SELL")
    elif h4_tier in ("BEAR", "EMERGING_BEAR") or h1_trend == "BEAR":
        sides = ("SELL", "BUY")

    last_out = None
    for side in sides:
        res = a3.evaluate_intraday_transition_setup(h4_tier, h1, m15, m5, side, atr_1h, spread=spread, news_blocked=news_blocked)
        if res.get("detected") and res.get("plan"):
            pl = res["plan"]
            return _make_out(
                sid, True, "DETECTED", side=side, stage="ENTRY_CONFIRMED",
                entry=pl["entry"], sl=pl["sl"], tp1=pl["tp1"], tp2=pl["tp2"],
                order_type="MARKET", meta={"h4_tier": h4_tier},
            )
        last_out = (side, res.get("status") or "WAITING FOR CONFIRMATION", res.get("reasons") or [])
    s_side, s_st, s_rsn = last_out if last_out else (None, "WAITING FOR CONFIRMATION", ["No transition"])
    return _make_out(sid, False, s_st, side=s_side, stage="STRUCTURE_CONFIRMED", reasons=s_rsn)


def _eval_ob_fvg_continuation(h4_tier, h1_trend, m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "OB_FVG_CONTINUATION"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if not m15 or len(m15.get("close") or []) < 25 or not m5 or len(m5.get("close") or []) < 6:
        return _make_out(sid, False, "REJECTED", reasons=["Insufficient M15/M5 candles"])

    atr_v = max(float(atr_1h or 15.0), 5.0)
    side = None
    if h1_trend == "BULL" and h4_tier not in ("STRONG_BEAR", "BEAR"):
        side = "BUY"
    elif h1_trend == "BEAR" and h4_tier not in ("STRONG_BULL", "BULL"):
        side = "SELL"
    if side is None:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"H1 trend ({h1_trend}) / H4 ({h4_tier}) not continuation-aligned"])

    cpx = float(m5["close"][-1])
    za = a3.audit_candidate_zones(m15, side, atr_v, cpx)
    if not za.get("candidate_zones"):
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=side, stage="STRUCTURE_CONFIRMED", reasons=[za.get("summary_reason") or "No valid unmitigated FVG/OB zone"])
    if not za.get("zone_retested"):
        return _make_out(sid, False, "WAITING FOR RETEST", side=side, stage="RETEST_PENDING", reasons=[za.get("summary_reason") or "Zone found; awaiting price interaction"])

    o5, c5 = m5["open"][-1], m5["close"][-1]
    m5_ok = ((c5 > o5) if side == "BUY" else (c5 < o5)) and abs(c5 - o5) >= max(1.8, 0.12 * atr_v)
    if not m5_ok:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", side=side, stage="RETEST_PENDING", reasons=["Price interacting with FVG/OB zone; awaiting M5 rejection close"])

    z = za["candidate_zones"][-1]
    entry = round(c5, 2)
    sl = round(float(z["bottom"]) - max(1.5, 0.15 * atr_v), 2) if side == "BUY" else round(float(z["top"]) + max(1.5, 0.15 * atr_v), 2)
    sl_dist = abs(entry - sl)
    if sl_dist < max(3.0, 0.45 * atr_v) or sl_dist > max(24.0, 1.75 * atr_v):
        return _make_out(sid, False, "REJECTED", side=side, stage="RISK_REJECTED", reasons=[f"SL distance ${sl_dist:.2f} outside ATR bounds"])

    tp1 = round(entry + (1.8 * sl_dist if side == "BUY" else -1.8 * sl_dist), 2)
    tp2 = round(entry + (2.8 * sl_dist if side == "BUY" else -2.8 * sl_dist), 2)
    return _make_out(
        sid, True, "DETECTED", side=side, stage="ENTRY_CONFIRMED",
        entry=entry, sl=sl, tp1=tp1, tp2=tp2, order_type="MARKET",
        meta={"zone_type": z.get("type"), "zone_top": z.get("top"), "zone_bottom": z.get("bottom")},
    )


def _eval_range_reversal(adx_1h, m15, m5, atr_1h, spread=0.30, news_blocked=False):
    sid = "RANGE_REVERSAL"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if not m15 or len(m15.get("close") or []) < 28 or not m5 or len(m5.get("close") or []) < 6:
        return _make_out(sid, False, "REJECTED", reasons=["Insufficient M15/M5 candles"])
    if adx_1h is not None and float(adx_1h) > 22.0:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"ADX {float(adx_1h):.1f} > 22.0 (trending regime, range fade disabled)"])

    atr_v = max(float(atr_1h or 15.0), 5.0)
    hi15, lo15, cl15 = m15["high"], m15["low"], m15["close"]
    r_hi = max(hi15[-26:-2])
    r_lo = min(lo15[-26:-2])
    r_w = r_hi - r_lo
    if r_w < 1.2 * atr_v or r_w > 3.5 * atr_v:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"Range width ${r_w:.1f} not inside [1.2x-3.5x ATR]"])

    c5, o5 = m5["close"][-1], m5["open"][-1]
    # Failed breakout / rejection back inside range boundary
    if lo15[-1] < r_lo and cl15[-1] > r_lo and c5 > o5:
        entry = round(c5, 2)
        sl = round(min(lo15[-2:]) - max(1.2, 0.12 * atr_v), 2)
        sl_dist = abs(entry - sl)
        target_room = r_hi - entry
        if max(3.0, 0.40 * atr_v) <= sl_dist <= max(20.0, 1.50 * atr_v) and target_room >= 1.5 * sl_dist:
            return _make_out(
                sid, True, "DETECTED", side="BUY", stage="ENTRY_CONFIRMED",
                entry=entry, sl=sl, tp1=round(entry + 1.5 * sl_dist, 2), tp2=round(min(r_hi - 1.0, entry + 2.2 * sl_dist), 2),
                order_type="MARKET", meta={"range_lo": round(r_lo, 2), "range_hi": round(r_hi, 2)},
            )
    if hi15[-1] > r_hi and cl15[-1] < r_hi and c5 < o5:
        entry = round(c5, 2)
        sl = round(max(hi15[-2:]) + max(1.2, 0.12 * atr_v), 2)
        sl_dist = abs(entry - sl)
        target_room = entry - r_lo
        if max(3.0, 0.40 * atr_v) <= sl_dist <= max(20.0, 1.50 * atr_v) and target_room >= 1.5 * sl_dist:
            return _make_out(
                sid, True, "DETECTED", side="SELL", stage="ENTRY_CONFIRMED",
                entry=entry, sl=sl, tp1=round(entry - 1.5 * sl_dist, 2), tp2=round(max(r_lo + 1.0, entry - 2.2 * sl_dist), 2),
                order_type="MARKET", meta={"range_lo": round(r_lo, 2), "range_hi": round(r_hi, 2)},
            )

    return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="SETUP_DETECTED", reasons=[f"Ranging [{r_lo:.2f}..{r_hi:.2f}]; awaiting boundary rejection / failed breakout"])


def _eval_s1_scalper(m5, rvol15, h1_trend, h4_legacy, atr_1h, spread=0.30, news_blocked=False):
    sid = "S1_M5_DISP_ACTIVE"
    guard = _check_common_guards(sid, spread, news_blocked)
    if guard:
        return guard
    if rvol15 is not None and float(rvol15) < 1.0:
        return _make_out(sid, False, "REJECTED", stage="VOLUME_FILTER", reasons=[f"RVOL15 {float(rvol15):.2f}x < 1.0x required"])
    cand = scap.detect_s1_m5_disp_candidate(m5, rvol15, h1_trend, h4_legacy, atr_1h)
    if not cand:
        return _make_out(sid, False, "WAITING FOR CONFIRMATION", stage="IDLE", reasons=[f"Awaiting M5 displacement breaking 6-bar extreme aligned with 4H={h4_legacy}/1H={h1_trend}"])
    return _make_out(
        sid, True, "DETECTED", side=cand["side"], stage="ENTRY_CONFIRMED",
        entry=cand["entry"], sl=cand["sl"], tp1=cand["tp1"], tp2=cand["tp2"],
        order_type="LIMIT", expiry_bars=cand["limit_bars"], limit_bars=cand["limit_bars"],
        meta={"rvol15": cand["rvol15"], "body5": cand["body5"], "eff5": cand["eff5"]},
    )


def evaluate_family_on_bars(
    strategy_id,
    h4,
    h1,
    m15,
    m5,
    atr_1h=15.0,
    adx_1h=None,
    rvol15=1.0,
    h4_tier="NEUTRAL_RANGE",
    h1_trend="NEUTRAL",
    h4_legacy="NEUTRAL",
    spread=0.30,
    news_blocked=False,
):
    """Unified single-bar/live evaluation dispatcher across all 7 canonical strategy families."""
    if strategy_id == "LIQUIDITY_REVERSAL":
        return _eval_liquidity_reversal(h4_tier, h1, m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "MOMENTUM_CONTINUATION":
        return _eval_momentum_continuation(h4_tier, h1_trend, h1, m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "BREAKOUT_RETEST":
        return _eval_breakout_retest(m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "INTRADAY_TRANSITION":
        return _eval_intraday_transition(h4_tier, h1_trend, h1, m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "OB_FVG_CONTINUATION":
        return _eval_ob_fvg_continuation(h4_tier, h1_trend, m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "RANGE_REVERSAL":
        return _eval_range_reversal(adx_1h, m15, m5, atr_1h, spread=spread, news_blocked=news_blocked)
    if strategy_id == "S1_M5_DISP_ACTIVE":
        return _eval_s1_scalper(m5, rvol15, h1_trend, h4_legacy, atr_1h, spread=spread, news_blocked=news_blocked)
    raise ValueError(f"Unknown strategy family: {strategy_id}")


def evaluate_all_executable_strategies(source, rep1=None, rep3_buy=None, rep3_sell=None, spread=None):
    """Evaluate all 7 canonical executable strategies on a MarketData source cleanly."""
    if not source:
        return {}
    m5 = source.get_rates("M5", 60) if hasattr(source, "get_rates") else None
    m15 = source.get_rates("M15", 80) if hasattr(source, "get_rates") else None
    h1 = source.get_rates("H1", 80) if hasattr(source, "get_rates") else None
    h4 = source.get_rates("H4", 240) if hasattr(source, "get_rates") else None

    if spread is None and hasattr(source, "get_tick"):
        tk = source.get_tick() or {}
        if tk.get("bid") is not None and tk.get("ask") is not None:
            spread = float(tk["ask"]) - float(tk["bid"])
    spread = float(spread if spread is not None else 0.30)

    news_blocked = bool((rep1 or {}).get("macro_news", {}).get("blocked", False))
    atr_1h = float((rep3_buy or {}).get("atr_1h") or (ind.atr(h1["high"], h1["low"], h1["close"], 14) if h1 and len(h1.get("close") or []) >= 20 else 15.0) or 15.0)
    adx_1h = (rep3_buy or {}).get("adx_1h")
    if isinstance(adx_1h, dict):
        adx_1h = adx_1h.get("adx")
    if adx_1h is None and h1 and len(h1.get("close") or []) >= 30:
        try:
            adx_res = ind.adx(h1["high"], h1["low"], h1["close"], 14)
            adx_1h = adx_res.get("adx") if isinstance(adx_res, dict) else adx_res
        except Exception:
            adx_1h = None

    h1_trend = scap.compute_h1_trend(h1) if h1 else "NEUTRAL"
    h4_legacy = scap.compute_h4_trend(h4) if h4 else "NEUTRAL"
    h4_info = a3.classify_h4_trend_7tier(h4, h1) if h4 and len(h4.get("close") or []) >= 205 else {"tier": "NEUTRAL_RANGE"}
    h4_tier = (rep3_buy or {}).get("trend_4h_detailed") or h4_info.get("tier") or "NEUTRAL_RANGE"
    rvol15 = scap._compute_rvol_15m(m15) if m15 else None

    results = {}
    for sid in STRATEGY_FAMILIES:
        results[sid] = evaluate_family_on_bars(
            sid,
            h4=h4,
            h1=h1,
            m15=m15,
            m5=m5,
            atr_1h=atr_1h,
            adx_1h=adx_1h,
            rvol15=rvol15,
            h4_tier=h4_tier,
            h1_trend=h1_trend,
            h4_legacy=h4_legacy,
            spread=spread,
            news_blocked=news_blocked,
        )
    return results
