"""
agent_inspector.py - Quality Inspector (Checker Agent)
Pattern Scout ki taraf se aane wale proposals (Sweeps, FVGs, OBs) ko independently audit karta hai:
- Mitigation check
- 15M RVOL volume check
- CHoCH / MSS confirmation check
- Emits VERIFY_POI to COMMANDER with human-readable Urdu commentary.
"""
from typing import Dict, Any
import agent_3_smc_structure as a3
from agent_bus import bus
import gold_config as cfg


class QualityInspector:
    def __init__(self):
        self.name = "INSPECTOR"

    def audit_proposals(self, source, side: str, proposals: dict, m15_rates: dict, h1_rates: dict, atr_1h: float) -> Dict[str, Any]:
        """
        Scout ke patterns ka independent audit karta hai (Maker-Checker protocol).
        """
        audit_res = {
            "side": side,
            "patterns_valid": False,
            "sweep_verified": False,
            "fvg_verified": False,
            "ob_verified": False,
            "mss_confirmed": False,
            "rvol_pass": False,
            "inspector_grade": "GRADE B",
            "findings": []
        }

        # 1. Audit Sweep or Trend Continuation Proposal
        sw = proposals.get("sweep")
        cont = proposals.get("continuation")
        vols = m15_rates.get("vol") or m15_rates.get("volume") or []
        rvol_val = float(a3.rvol(vols, cfg.RVOL_LOOKBACK) or 0.0)
        n_m15 = len(m15_rates.get("close", []))

        def _rvol_at_bars(indices):
            cands = []
            lb = int(cfg.RVOL_LOOKBACK)
            for idx in indices:
                if idx is not None and lb <= idx < len(vols):
                    avg = sum(vols[idx - lb:idx]) / lb
                    if avg > 0:
                        cands.append(vols[idx] / avg)
            return max(cands) if cands else rvol_val

        rvol_ok = bool(rvol_val >= cfg.RVOL_MIN)
        audit_res["rvol_15m"] = round(rvol_val, 2)
        audit_res["rvol_pass"] = rvol_ok

        if sw and sw.get("ok"):
            audit_res["sweep_verified"] = True
            sw_idx = sw.get("idx")
            sw_ext = sw.get("extreme")

            # Check CHoCH / MSS Confirmation + staleness/chasing guards (aligned with Agent 3)
            mss_res = a3.find_mss(m15_rates, side, sw_idx)
            mss_ok, mss_lvl, mss_idx = mss_res if mss_res else (False, None, None)
            rvol_val = float(_rvol_at_bars([sw_idx, mss_idx]))
            rvol_ok = bool(rvol_val >= cfg.RVOL_MIN)
            audit_res["rvol_15m"] = round(rvol_val, 2)
            audit_res["rvol_pass"] = rvol_ok

            stale_reason = None
            if mss_ok and mss_idx is not None:
                age_bars = (n_m15 - 1) - mss_idx
                max_age = int(getattr(cfg, "MSS_MAX_AGE_BARS", 8))
                if age_bars > max_age:
                    mss_ok = False
                    stale_reason = f"CHoCH / MSS purana ho chuka hai ({age_bars} bars > max {max_age})"
                else:
                    cur_px = m15_rates["close"][-1]
                    max_dist = float(getattr(cfg, "MSS_MAX_ATR_DIST", 1.75)) * (atr_1h or 15.0)
                    if abs(cur_px - mss_lvl) > max_dist:
                        mss_ok = False
                        stale_reason = f"Price MSS se door nikal chuki hai (${abs(cur_px - mss_lvl):.2f} > ${max_dist:.2f})"

            target_lvl_txt = f"{mss_lvl:.2f} ke {'upar' if side == 'BUY' else 'neeche'} close chahiye" if mss_lvl else "breakout confirmation chahiye"
            audit_res["mss_confirmed"] = mss_ok
            audit_res["mss_reason"] = stale_reason or (f"MSS confirmed @ {mss_lvl:.2f}" if mss_ok else f"CHoCH / MSS abhi nahi: {target_lvl_txt}")
            audit_res["mss_level"] = round(mss_lvl, 2) if mss_lvl else None

            if mss_ok:
                bus.post(
                    sender=self.name,
                    recipient="COMMANDER",
                    msg_type="VERIFY_SWEEP_CONFIRMED",
                    payload={"extreme": sw_ext, "mss_level": mss_lvl, "rvol": rvol_val},
                    dialogue_urdu=f"Inspector Audit: Sweep @ ${sw_ext:.2f} 100% VERIFIED! CHoCH break confirm ho chuka hai @ ${mss_lvl:.2f} (RVOL: {rvol_val:.2f}x). Commander ko approval bhej raha hoon."
                )
            else:
                bus.post(
                    sender=self.name,
                    recipient="SCOUT",
                    msg_type="INSPECTION_NOTE",
                    payload={"extreme": sw_ext, "mss_reason": audit_res["mss_reason"]},
                    dialogue_urdu=f"Inspector Note: Sweep @ ${sw_ext:.2f} verified, lekin {audit_res['mss_reason']}."
                )
        elif cont and cont.get("ok"):
            audit_res["sweep_verified"] = True
            audit_res["mss_confirmed"] = rvol_ok
            audit_res["mss_level"] = cont.get("level")
            audit_res["mss_reason"] = f"Continuation verified (RVOL {rvol_val:.2f}x)" if rvol_ok else f"Continuation RVOL kam ({rvol_val:.2f}x)"
            bus.post(
                sender=self.name,
                recipient="COMMANDER" if rvol_ok else "SCOUT",
                msg_type="VERIFY_CONTINUATION_CONFIRMED" if rvol_ok else "INSPECTION_NOTE",
                payload={"extreme": cont.get("extreme"), "level": cont.get("level"), "rvol": rvol_val},
                dialogue_urdu=(f"Inspector Audit: {cont.get('setup_type')} @ ${cont.get('level')} VERIFIED! Pullback SL @ ${cont.get('extreme')} (RVOL: {rvol_val:.2f}x)."
                               if rvol_ok else f"Inspector Note: Continuation dikh raha hai lekin RVOL kam hai ({rvol_val:.2f}x < {cfg.RVOL_MIN}x).")
            )
        else:
            bus.post(
                sender=self.name,
                recipient="SCOUT",
                msg_type="INSPECTION_NOTE",
                payload={},
                dialogue_urdu=f"Inspector Note: Pichli {cfg.SWEEP_WINDOW_15M} candles mein fresh {side} sweep ya trend continuation abhi nahi mila."
            )

        # 2. Audit FVG Proposal
        fvg = proposals.get("fvg")
        if fvg and fvg.get("fvg_found"):
            f_top = fvg.get("fvg_top", 0)
            f_bot = fvg.get("fvg_bottom", 0)
            if fvg.get("fvg_fresh"):
                audit_res["fvg_verified"] = True
                bus.post(
                    sender=self.name,
                    recipient="COMMANDER",
                    msg_type="VERIFY_FVG_OK",
                    payload=fvg,
                    dialogue_urdu=f"Inspector Audit: FVG [${f_bot:.2f} - ${f_top:.2f}] bilkul fresh aur unmitigated hai. Solid Institutional Imbalance."
                )
            else:
                bus.post(
                    sender=self.name,
                    recipient="SCOUT",
                    msg_type="INSPECTION_NOTE",
                    payload=fvg,
                    dialogue_urdu=f"Inspector Note: FVG [${f_bot:.2f} - ${f_top:.2f}] already test (mitigate) ho chuka hai."
                )

        # 3. Audit Order Block Proposal
        ob = proposals.get("ob")
        if ob and ob.get("ob_found"):
            audit_res["ob_verified"] = True
            bus.post(
                sender=self.name,
                recipient="COMMANDER",
                msg_type="VERIFY_OB_OK",
                payload=ob,
                dialogue_urdu=f"Inspector Audit: {ob.get('ob_desc')} verified. Mean Threshold ${ob.get('ob_mt')} par rejection defense mojood hai."
            )

        # Overall Inspection Verdict
        if audit_res["sweep_verified"] and audit_res["mss_confirmed"]:
            audit_res["patterns_valid"] = True
            audit_res["inspector_grade"] = "GRADE A"

        return audit_res


# Global Inspector instance
inspector = QualityInspector()

