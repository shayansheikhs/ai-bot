"""
agent_ict_strategy.py - Institutional ICT/SMC Strategy Synthesizer & Scorer Agent
Evaluates:
  1) HTF Sweep + MSS + FVG/OB Reversal
  2) Trend Continuation Pullback (BOS + FVG/OB + ADX regime)
  3) ICT Silver Bullet (03:00-04:00, 10:00-11:00, 14:00-15:00 NY) + Judas AMD + NDOG/NWOG + IFVG/Breaker
Produces an explicit 0-100 Confluence Score breakdown and checks signal validity/expiry conditions.
"""
from typing import Dict, Any
import gold_config as cfg
from agent_bus import bus


class IctStrategist:
    def __init__(self):
        self.name = "ICT_STRATEGIST"

    def evaluate(
        self,
        side: str,
        rep1: dict,
        rep3: dict,
        rep4: dict,
        rep_liq: dict = None,
        rep_corr: dict = None,
        rep_flow: dict = None,
        rep_sniper: dict = None,
    ) -> Dict[str, Any]:
        rep1 = rep1 or {}
        rep3 = rep3 or {}
        rep4 = rep4 or {}
        rep_liq = rep_liq or {}
        rep_corr = rep_corr or {}
        rep_flow = rep_flow or {}
        rep_sniper = rep_sniper or {}

        sess = rep1.get("session") or {}
        ict_win = sess.get("ict_windows") or {}
        sb = ict_win.get("silver_bullet") or rep3.get("silver_bullet")

        # 1. Identify Strategy Tags
        tags = []
        if rep3.get("is_continuation"):
            tags.append(f"TREND_CONTINUATION_{rep3.get('setup_type', 'BOS')}")
        elif rep3.get("sweep_reclaimed") and rep3.get("mss_confirmed"):
            tags.append("SWEEP_MSS_REVERSAL")

        if sb and rep3.get("fvg_found"):
            tags.append(f"SILVER_BULLET_{sb.get('name', 'WINDOW')}")
        if (rep3.get("judas_swing") or {}).get("judas_found"):
            tags.append("JUDAS_SWING_AMD")
        if rep3.get("ifvg_list"):
            ifvg_match = any(x.get("direction") == side for x in rep3["ifvg_list"])
            if ifvg_match:
                tags.append("IFVG_INVERSION")
        if (rep3.get("ndog") and rep3["ndog"].get("status") == "active") or (rep3.get("nwog") and rep3["nwog"].get("status") == "active"):
            tags.append("OPENING_GAP_POI")

        primary = tags[0] if tags else ("CONTINUATION_WATCH" if rep3.get("trend_ok") else "STRUCTURE_WATCH")

        # 2. Explicit 0-100 Institutional Confluence Scoring Breakdown
        breakdown = {
            "htf_bias": 20 if rep3.get("trend_ok") else 0,
            "liquidity_sweep": 20 if (rep_liq.get("major_sweep_found") or rep3.get("major_liquidity")) else (14 if rep3.get("sweep_reclaimed") else 0),
            "mss_displacement": 20 if (rep3.get("mss_confirmed") and rep3.get("disp_confirmed")) else (14 if rep3.get("mss_confirmed") else 0),
            "fvg_ob_overlap": 15 if (rep3.get("ob_confluence") or (rep3.get("fvg_fresh") and rep3.get("ob_found"))) else (10 if (rep3.get("fvg_found") or rep3.get("ob_found")) else 0),
            "killzone_timing": 10 if (rep1.get("passed") and (sess.get("in_killzone") or sb)) else (5 if rep1.get("passed") else 0),
            "adx_vwap_regime": 0,
            "smt_idm_bonus": 0,
        }

        adx_val = rep3.get("adx_1h")
        vwap_val = rep3.get("vwap_15m")
        last_close = rep3.get("last_close_15m")
        adx_min = float(getattr(cfg, "ADX_TREND_MIN", 20.0))
        adx_on = bool(getattr(cfg, "ADX_FILTER_ENABLED", True))
        vwap_on = bool(getattr(cfg, "VWAP_FILTER_ENABLED", True))
        # Deduplicate correlated confirmation cues:
        # 1) adx_vwap_regime caps at 10 pts total so ADX + VWAP + OrderFlow cannot exceed 10.
        # 2) smt_idm_bonus caps at 5 pts total so SMT/IDM/correlated cues cannot stack twice.
        regime_pts = 0
        if adx_on:
            if adx_val is not None and adx_val >= adx_min:
                regime_pts += 5
            elif adx_val is None:
                regime_pts += 3
        if vwap_on and vwap_val is not None and last_close is not None:
            if (side == "BUY" and last_close >= vwap_val) or (side == "SELL" and last_close <= vwap_val):
                regime_pts += 5
        if (rep_flow.get("flow_available") and rep_flow.get("cvd_pass") and not rep_flow.get("absorption_detected")) or rep_sniper.get("sniper_found"):
            regime_pts = min(10, regime_pts + 3)
        breakdown["adx_vwap_regime"] = min(10, regime_pts)

        # Anti-duplicate guard: avoid awarding FVG+OB full overlap if displacement already scored zero
        if breakdown["mss_displacement"] == 0 and breakdown["fvg_ob_overlap"] > 10:
            breakdown["fvg_ob_overlap"] = 10

        bonus = 0
        if rep_corr.get("smt_found") or rep3.get("smt_found"):
            bonus += 5
        if rep_liq.get("idm_swept") or rep3.get("idm_swept"):
            bonus += 5
        runway_pen = -5 if rep_liq.get("runway_pass") is False else 0
        breakdown["smt_idm_bonus"] = max(0, min(5, bonus))

        score = max(0, min(100, sum(breakdown.values()) + runway_pen))
        min_score = int(getattr(cfg, "SIGNAL_SCORE_MIN", 75))
        score_pass = score >= min_score

        # 3. Signal Expiry Assessment (invalidated if price ran > 0.3 * ATR away or > 6 bars elapsed)
        fill_delay = rep3.get("fill_delay")
        max_bars = int(getattr(cfg, "SIGNAL_EXPIRY_BARS", 6))
        max_atr_move = float(getattr(cfg, "SIGNAL_EXPIRY_ATR", 0.30))
        atr_1h = rep3.get("atr_1h") or 15.0
        ideal_entry = rep3.get("ideal_entry") or last_close
        expired_reason = None
        if fill_delay is not None and fill_delay > max_bars:
            expired_reason = f"Setup expired: {fill_delay} M15 bars > max {max_bars} bars"
        elif last_close is not None and ideal_entry is not None and abs(last_close - ideal_entry) > max_atr_move * atr_1h and rep3.get("mss_confirmed"):
            move_atr = round(abs(last_close - ideal_entry) / atr_1h, 2)
            # Only advisory warning when limit chased beyond threshold
            expired_reason = f"Entry drift {move_atr}x ATR > {max_atr_move}x ATR from POI ${ideal_entry:.2f}"

        sb_txt = f" | {sb['label']}" if sb else ""
        adx_txt = f"ADX {adx_val:.1f}" if adx_val is not None else "ADX --"
        vwap_txt = f"VWAP ${vwap_val:.2f}" if vwap_val is not None else "VWAP --"
        reason = (
            f"Strategy: {primary}{sb_txt} | Score: {score}/100 ({'PASS' if score_pass else f'<{min_score}'}) | "
            f"{adx_txt}, {vwap_txt}"
        )

        out = {
            "agent": self.name,
            "side": side,
            "primary_strategy": primary,
            "strategy_tags": tags,
            "score": score,
            "score_min": min_score,
            "score_pass": score_pass,
            "score_breakdown": breakdown,
            "score_is_calibrated_probability": False,
            "score_disclaimer": "Heuristic weighted confluence score (0-100), not calibrated win probability.",
            "scoring_meta": {
                "calibrated_probability": False,
                "deduplicated_families": ["adx_vwap_regime_cap_10", "smt_idm_cap_5", "fvg_requires_mss_or_capped"],
            },
            "silver_bullet": sb,
            "adx_1h": adx_val,
            "vwap_15m": vwap_val,
            "expiry_warning": expired_reason,
            "reason": reason,
        }

        if rep3.get("sweep_reclaimed"):
            bus.post(
                sender=self.name,
                recipient="COMMANDER",
                msg_type="ICT_STRATEGY_SCORED",
                payload={"side": side, "primary_strategy": primary, "score": score, "breakdown": breakdown},
                dialogue_urdu=f"ICT Strategist ({side}): {primary} | Weighted Score {score}/100 ({adx_txt} · {vwap_txt}){sb_txt}",
            )
        return out


ict_strategist = IctStrategist()
