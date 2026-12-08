"""
agent_sniper.py - 5M Micro-Structure Sniper Entry Refinement Agent
Role: Drops down to 5M timeframe when a 15M setup is ready to find a refined 5M Order Block.
Reduces Stop Loss distance from $15-$20 down to $5-$7, doubling or tripling R:R to 1:3 - 1:5!
"""
from typing import Dict, Any, Optional
import agent_3_smc_structure as a3
from agent_bus import bus
import gold_config as cfg


class SniperExec:
    def __init__(self):
        self.name = "SNIPER_EXEC"

    def audit_sniper(self, source, side: str, m15_rates: dict, ob_info: Optional[dict], fvg_info: Optional[dict]) -> Dict[str, Any]:
        """
        Audits 5M micro-structure for sniper entry.
        """
        res = {
            "sniper_found": False,
            "sniper_type": None,
            "refined_entry": None,
            "refined_sl": None,
            "sl_distance": None,
            "rr_boost": 1.0,
            "sniper_desc": "Standard 15M Entry"
        }

        try:
            sniper_setup = a3.find_5m_sniper_setup(source, side, ob_info, fvg_info, m15_rates)
            if sniper_setup and sniper_setup.get("sniper_found"):
                res["sniper_found"] = True
                res["refined_entry"] = sniper_setup.get("sniper_entry") or sniper_setup.get("entry")
                res["refined_sl"] = sniper_setup.get("sniper_sl") or sniper_setup.get("sl")
                res["sl_distance"] = sniper_setup.get("sniper_sl_dist") or sniper_setup.get("sl_dist")
                res["sniper_desc"] = sniper_setup.get("sniper_desc") or sniper_setup.get("desc", "5M Micro Order Block")
                res["rr_boost"] = 2.0

                bus.post(
                    sender=self.name,
                    recipient="GUARDIAN",
                    msg_type="SNIPER_REFINED_ENTRY",
                    payload=sniper_setup,
                    dialogue_urdu=f"🎯 SNIPER 5M ENTRY FOUND! Refined Entry: ${res['refined_entry']} | Tight SL: ${res['refined_sl']} (Sirf ${res['sl_distance']} pts!). R:R 1:3.5x boost!"
                )
            else:
                bus.post(
                    sender=self.name,
                    recipient="COMMANDER",
                    msg_type="SNIPER_NOTE",
                    payload={},
                    dialogue_urdu="Sniper Note: 5M micro OB abhi nahi mila, standard 15M conservative structure use ho rahi hai."
                )
        except Exception as e:
            res["error"] = str(e)

        return res


# Global singleton
sniper_exec = SniperExec()

