"""
agent_scout.py - Pattern Scout (Maker Agent)
1H aur 15M charts scan karke raw SMC patterns (Sweeps, FVGs, Order Blocks) dhoondta hai
aur Inspector ko verification ke liye propose karta hai.
"""
from typing import Dict, Any, Optional
import agent_3_smc_structure as a3
from agent_bus import bus
import gold_config as cfg


class PatternScout:
    def __init__(self):
        self.name = "SCOUT"

    def scout_patterns(self, source, side: str, m15_rates: dict, h1_rates: dict, atr_1h: float, rep3: Optional[dict] = None) -> Dict[str, Any]:
        """
        1H & 15M candles se potential patterns scout karta hai aur Inspector ko propose karta hai.
        """
        proposals = {
            "side": side,
            "sweep": None,
            "continuation": None,
            "fvg": None,
            "ob": None,
            "htf_fvg": None
        }

        # 1. Scout 15M Liquidity Sweep (ya 4H-aligned Trend Continuation fallback)
        try:
            sw = a3.find_sweep(m15_rates, side)
            if sw:
                sw_idx, sw_ext, sw_lvl = sw
                sw_reason = f"{'Sell-side' if side == 'BUY' else 'Buy-side'} liquidity {sw_lvl:.2f} sweep + reclaim (extreme {sw_ext:.2f})"
                proposals["sweep"] = {
                    "ok": True,
                    "reason": sw_reason,
                    "extreme": round(sw_ext, 2),
                    "level": round(sw_lvl, 2),
                    "idx": sw_idx
                }
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="PROPOSE_SWEEP",
                    payload=proposals["sweep"],
                    dialogue_urdu=f"Scout Proposal: 15M chart par {side} liquidity sweep mili @ ${sw_ext:.2f} (Level: ${sw_lvl:.2f}). Inspector audit darqar hai."
                )
            elif rep3 and rep3.get("is_continuation"):
                ext = rep3.get("sweep_extreme")
                lvl = rep3.get("mss_level")
                stype = rep3.get("setup_type", "CONTINUATION")
                proposals["continuation"] = {
                    "ok": True,
                    "setup_type": stype,
                    "reason": rep3.get("sweep_reason"),
                    "extreme": round(ext, 2) if ext else None,
                    "level": round(lvl, 2) if lvl else None,
                    "idx": len(m15_rates.get("close", [])) - 1,
                }
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="PROPOSE_CONTINUATION",
                    payload=proposals["continuation"],
                    dialogue_urdu=f"Scout Proposal: {rep3.get('trend_4h')} {stype} setup @ ${lvl:.2f} (Pullback SL anchor: ${ext:.2f}). Inspector verification darqar hai."
                )
            else:
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="SCOUT_SEARCH",
                    payload={"side": side},
                    dialogue_urdu=f"Scout Search: 15M chart par fresh {side} sweep ya trend continuation abhi nahi mila."
                )
        except Exception as e:
            proposals["sweep_error"] = str(e)

        # 2. Scout 15M & 1H Fair Value Gaps (FVG)
        try:
            sw_idx_val = proposals["sweep"]["idx"] if proposals.get("sweep") else None
            fvg_dict = a3.find_fvg_and_retest(m15_rates, side, sw_idx_val, None, atr_1h)
            if fvg_dict and fvg_dict.get("fvg_found"):
                proposals["fvg"] = fvg_dict
                f_top = fvg_dict.get("fvg_top", 0)
                f_bot = fvg_dict.get("fvg_bottom", 0)
                f_fresh = fvg_dict.get("fvg_fresh", False)
                status_txt = "Fresh / Unmitigated" if f_fresh else "Mitigated"
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="PROPOSE_FVG",
                    payload=fvg_dict,
                    dialogue_urdu=f"Scout Proposal: 15M {side} FVG [${f_bot:.2f} - ${f_top:.2f}] mila ({status_txt}). Inspector check karein."
                )
        except Exception as e:
            proposals["fvg_error"] = str(e)

        # 3. Scout Order Block (OB)
        try:
            sw_idx_val = proposals["sweep"]["idx"] if proposals.get("sweep") else None
            fvg_val = proposals.get("fvg")
            ob_info = a3.find_order_block(m15_rates, side, sw_idx_val, None, fvg_info=fvg_val)
            if ob_info and ob_info.get("ob_found"):
                proposals["ob"] = ob_info
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="PROPOSE_OB",
                    payload=ob_info,
                    dialogue_urdu=f"Scout Proposal: {ob_info.get('ob_desc', 'Order Block')} mila. Inspector verification bhej raha hoon."
                )
        except Exception as e:
            proposals["ob_error"] = str(e)

        # 4. Scout HTF 4H/1H FVG
        try:
            h4_rates = source.get_rates("H4", 60)
            cur_p = m15_rates["close"][-1]
            htf_fvg_info = a3.find_htf_fvg(h4_rates, h1_rates, side, cur_p, atr_1h)
            if htf_fvg_info and htf_fvg_info.get("htf_fvg_found"):
                proposals["htf_fvg"] = htf_fvg_info
                bus.post(
                    sender=self.name,
                    recipient="INSPECTOR",
                    msg_type="PROPOSE_HTF_FVG",
                    payload=htf_fvg_info,
                    dialogue_urdu=f"Scout HTF Alert: {htf_fvg_info.get('htf_tf', 'HTF')} POI detect hua: {htf_fvg_info.get('htf_fvg_desc')}."
                )
        except Exception as e:
            proposals["htf_fvg_error"] = str(e)

        return proposals


# Global Scout instance
scout = PatternScout()

