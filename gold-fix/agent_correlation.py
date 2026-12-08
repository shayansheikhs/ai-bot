"""
agent_correlation.py - Cross-Asset SMT Divergence & Macro Correlation Agent
Role: Monitors Gold vs Silver (XAUUSD vs XAGUSD) SMT Divergence and DXY Dollar Index correlation.
SMT Divergence occurs when banks aggressively accumulate Gold while leaving Silver behind (85%+ accuracy).
"""
from typing import Dict, Any, Optional
import agent_3_smc_structure as a3
from agent_bus import bus
import gold_config as cfg


class CorrelationBot:
    def __init__(self):
        self.name = "CORRELATION_BOT"

    def audit_correlation(self, source, side: str, m15_rates: dict, rep2_usd_gate: Optional[dict] = None) -> Dict[str, Any]:
        """
        Audits SMT Divergence between Gold and Silver, and DXY trend alignment.
        """
        res = {
            "smt_found": False,
            "smt_type": None,
            "smt_desc": None,
            "dxy_trend": None,
            "correlation_score": 50
        }

        if not m15_rates or len(m15_rates.get("close", [])) < 15:
            return res

        # 1. Gold vs Silver SMT Divergence
        try:
            smt = a3.check_smt_divergence(source, side, m15_rates)
            if smt and smt.get("smt_found"):
                res["smt_found"] = True
                res["smt_type"] = smt.get("smt_type")
                res["smt_desc"] = smt.get("smt_desc")
                res["correlation_score"] = 90

                bus.post(
                    sender=self.name,
                    recipient="COMMANDER",
                    msg_type="SMT_DIVERGENCE_CONFIRMED",
                    payload=smt,
                    dialogue_urdu=f"⚡ SMART MONEY TOOL (SMT) DIVERGENCE! {smt.get('smt_desc')}. Institutional divergence 85%+ win-rate edge!"
                )
        except Exception as e:
            print(f"[CORRELATION_BOT SMT WARN] {e}")

        # 2. DXY Dollar Gate Alignment
        try:
            if rep2_usd_gate:
                dxy_trend = rep2_usd_gate.get("dxy_trend_1h") or rep2_usd_gate.get("dxy_bias")
                res["dxy_trend"] = dxy_trend
                if rep2_usd_gate.get("score") is not None and not res["smt_found"]:
                    res["correlation_score"] = int(rep2_usd_gate["score"])
                if (side == "BUY" and dxy_trend == "BEAR") or (side == "SELL" and dxy_trend == "BULL"):
                    res["correlation_score"] = max(res["correlation_score"], 80)
                    bus.post(
                        sender=self.name,
                        recipient="COMMANDER",
                        msg_type="DXY_ALIGNMENT_PASS",
                        payload={"dxy_trend": dxy_trend},
                        dialogue_urdu=f"Correlation Pass: DXY 1H Trend is {dxy_trend} - Gold {side} ke inverse bilkul perfectly aligned!"
                    )
        except Exception as e:
            print(f"[CORRELATION_BOT DXY WARN] {e}")

        return res


# Global singleton
correlation_bot = CorrelationBot()

