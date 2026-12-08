"""
agent_flow.py - Order Flow & Volume Profile Specialist Agent
Role: Analyzes Cumulative Volume Delta (CVD), volume absorption, and Volume Profile (POC, VAH, VAL).
Confirms whether institutional market orders actually back the price displacement.
"""
from typing import Dict, Any, Optional
import orderflow
from agent_bus import bus
import gold_config as cfg


class FlowMaster:
    def __init__(self):
        self.name = "FLOW_MASTER"

    def audit_flow(self, source, side: str, m15_rates: dict, sweep_idx: Optional[int], sweep_extreme: Optional[float], entry_px: float, atr_1h: float) -> Dict[str, Any]:
        """
        Audits order flow proxy, CVD, and Volume Profile.
        """
        res = {
            "flow_available": False,
            "cvd_pass": False,
            "cvd_desc": "Normal",
            "poc": None,
            "vah": None,
            "val": None,
            "absorption_detected": False,
            "fails": []
        }

        if not m15_rates or len(m15_rates.get("close", [])) < 15:
            return res

        try:
            of_info = orderflow.analyze(source, m15_rates, side, sweep_idx, sweep_extreme, entry_px, None, atr_1h)
            if of_info and of_info.get("available"):
                res["flow_available"] = True
                p_ui = of_info.get("profile_ui") or {}
                res["poc"] = p_ui.get("poc")
                res["vah"] = p_ui.get("vah")
                res["val"] = p_ui.get("val")

                # CVD slope and divergence
                s = of_info.get("cvd_series") or []
                if len(s) >= 3:
                    delta_change = s[-1] - s[-3]
                    if side == "BUY" and delta_change > 0:
                        res["cvd_desc"] = "Aggressive Institutional Buyers Active (CVD Rising)"
                    elif side == "SELL" and delta_change < 0:
                        res["cvd_desc"] = "Aggressive Institutional Sellers Active (CVD Falling)"
                    elif side == "BUY" and delta_change < 0:
                        res["cvd_desc"] = "Warning: Delta Divergence (Price up, CVD down - Absorption)"
                        res["absorption_detected"] = True
                    elif side == "SELL" and delta_change > 0:
                        res["cvd_desc"] = "Warning: Delta Divergence (Price down, CVD up - Absorption)"
                        res["absorption_detected"] = True

                fails = orderflow.filter_failures(of_info)
                res["fails"] = fails
                res["cvd_pass"] = (len(fails) == 0 and not res["absorption_detected"])

                poc_txt = f"${res['poc']:.2f}" if res.get("poc") is not None else "N/A"
                if res["cvd_pass"]:
                    bus.post(
                        sender=self.name,
                        recipient="COMMANDER",
                        msg_type="FLOW_AUDIT_PASS",
                        payload={"poc": res["poc"], "vah": res["vah"], "val": res["val"], "desc": res["cvd_desc"]},
                        dialogue_urdu=f"Flow Master Report: {res['cvd_desc']}. POC @ {poc_txt}. Volume delta trade ke mutabiq hai - PASS OK!"
                    )
                else:
                    bus.post(
                        sender=self.name,
                        recipient="COMMANDER",
                        msg_type="FLOW_AUDIT_NOTE",
                        payload={"desc": res["cvd_desc"], "fails": fails},
                        dialogue_urdu=f"Flow Master Note: {res['cvd_desc']}. Caution on volume follow-through."
                    )
        except Exception as e:
            res["error"] = str(e)

        return res


# Global singleton
flow_master = FlowMaster()

