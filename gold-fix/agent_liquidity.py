"""
agent_liquidity.py - Major Institutional Liquidity & Runway Guard Agent
Role: Specializes in tracking Asian High/Low, PDH/PDL, Equal Highs/Lows (EQH/EQL),
and ensures there is open "Run to Liquidity" (Runway >= 1.5R) before any trade is approved.
"""
from typing import Dict, Any, Optional
import agent_3_smc_structure as a3
from agent_bus import bus
import gold_config as cfg


class LiquidityMapper:
    def __init__(self):
        self.name = "LIQUIDITY_MAPPER"

    def audit_liquidity(self, source, side: str, m15_rates: dict, sweep_info: Optional[dict], entry_px: float, sl_px: float, atr_1h: float, mss_idx: Optional[int] = None) -> Dict[str, Any]:
        """
        Audits major institutional liquidity pools (Asian H/L, PDH/PDL, PWH/PWL),
        inducement (IDM), and Runway to Liquidity.
        """
        res = {
            "major_sweep_found": False,
            "major_sweep_type": None,
            "eqh": None,
            "eql": None,
            "idm_swept": False,
            "runway_r": None,
            "runway_pass": True,
            "nearest_target_px": None,
            "liquidity_status": "NORMAL"
        }

        if not m15_rates or len(m15_rates.get("close", [])) < 15:
            return res

        major_levels = {}
        weekly_levels = {}
        try:
            major_levels = a3.get_major_liquidity_levels(m15_rates)
            weekly_levels = a3.get_weekly_levels(source)
            sw_ext = sweep_info.get("extreme") if sweep_info else None
            sw_idx = sweep_info.get("idx") if sweep_info else None
            rc = m15_rates["close"][sw_idx] if (sw_idx is not None and 0 <= sw_idx < len(m15_rates["close"])) else None

            if sw_ext and (major_levels or weekly_levels):
                tol = float(getattr(cfg, "MAJOR_SWEEP_TOLERANCE_USD", 1.5))
                strict_major = bool(getattr(cfg, "MAJOR_SWEEP_STRICT", True))
                ash = major_levels.get("asia_high") or major_levels.get("prev_asia_high")
                asl = major_levels.get("asia_low") or major_levels.get("prev_asia_low")
                pdh, pdl = major_levels.get("pdh"), major_levels.get("pdl")
                pwh, pwl = weekly_levels.get("pwh"), weekly_levels.get("pwl")

                def _matched(level, buy_side):
                    if not level:
                        return False
                    if strict_major and rc is not None:
                        return (sw_ext <= level < rc) if buy_side else (rc < level <= sw_ext)
                    return abs(sw_ext - level) <= tol

                if side == "SELL":
                    cands = [("Asian High", ash), ("Previous Day High", pdh), ("Previous Week High", pwh)]
                    for lbl, lvl in cands:
                        if _matched(lvl, buy_side=False):
                            res["major_sweep_found"] = True
                            res["major_sweep_type"] = f"{lbl} (${lvl:.2f})"
                            break
                elif side == "BUY":
                    cands = [("Asian Low", asl), ("Previous Day Low", pdl), ("Previous Week Low", pwl)]
                    for lbl, lvl in cands:
                        if _matched(lvl, buy_side=True):
                            res["major_sweep_found"] = True
                            res["major_sweep_type"] = f"{lbl} (${lvl:.2f})"
                            break

            if res["major_sweep_found"]:
                bus.post(
                    sender=self.name,
                    recipient="COMMANDER",
                    msg_type="MAJOR_LIQUIDITY_SWEPT",
                    payload=res,
                    dialogue_urdu=f"🎯 MAJOR INSTITUTIONAL LIQUIDITY SWEPT! Market ne {res['major_sweep_type']} ko grab kiya hai. High Probability Pool!"
                )
        except Exception as e:
            print(f"[LIQUIDITY_MAPPER WARN] major pool check: {e}")

        # 2. Equal Highs (EQH) / Equal Lows (EQL) Liquidity Magnets
        try:
            pools = a3.find_equal_highs_lows(m15_rates)
            res["eqh"] = pools.get("eqh")
            res["eql"] = pools.get("eql")
        except Exception as e:
            print(f"[LIQUIDITY_MAPPER WARN] eq pools: {e}")

        # 3. Inducement (IDM) Check — requires actual mss_idx (no lookahead to end of array)
        try:
            sw_idx = sweep_info.get("idx") if sweep_info else None
            if sw_idx is not None and mss_idx is not None and mss_idx > sw_idx + 1:
                idm = a3.find_inducement(m15_rates, side, sw_idx, mss_idx)
                res["idm_swept"] = bool(idm.get("idm_swept", False))
                if res["idm_swept"]:
                    bus.post(
                        sender=self.name,
                        recipient="COMMANDER",
                        msg_type="INDUCEMENT_CONFIRMED",
                        payload=idm,
                        dialogue_urdu=f"Trap Guard: Retail Inducement (IDM) level ${idm.get('idm_level')} successfully swept. Smart money trap cleared!"
                    )
        except Exception as e:
            print(f"[LIQUIDITY_MAPPER WARN] idm: {e}")

        # 4. Runway to Liquidity (no fake synthetic target if open air above/below)
        min_runway = float(getattr(cfg, "MIN_RUNWAY_R", 1.2))
        try:
            if entry_px and sl_px:
                sl_dist = abs(entry_px - sl_px)
                if sl_dist > 0:
                    include_m15_swings = bool(getattr(cfg, "RUNWAY_INCLUDE_M15_SWINGS", False))
                    swings_ext = a3.detect_swings(m15_rates, n_left=int(getattr(cfg, "SWING_EXTERNAL_N", 5)), timeframe="M15") if include_m15_swings else []
                    m15_hi = m15_rates.get("high") or []
                    m15_lo = m15_rates.get("low") or []
                    if side == "BUY":
                        ext_targets = [
                            s["price"] for s in swings_ext
                            if s["kind"] == "high" and s["price"] > entry_px
                            and (s["idx"] + 1 >= len(m15_hi) or max(m15_hi[s["idx"] + 1:]) <= s["price"])
                        ]
                        pwh_val = weekly_levels.get("pwh")
                        pdh_val = major_levels.get("pdh")
                        pool_targets = [
                            res.get("eqh"), major_levels.get("asia_high"), major_levels.get("prev_asia_high"),
                            pdh_val, pwh_val if (pwh_val and (not pdh_val or pwh_val >= pdh_val)) else None,
                        ]
                        targets = [p for p in (pool_targets + ext_targets) if p and p > entry_px]
                        nearest = min(targets) if targets else None
                    else:
                        ext_targets = [
                            s["price"] for s in swings_ext
                            if s["kind"] == "low" and s["price"] < entry_px
                            and (s["idx"] + 1 >= len(m15_lo) or min(m15_lo[s["idx"] + 1:]) >= s["price"])
                        ]
                        pwl_val = weekly_levels.get("pwl")
                        pdl_val = major_levels.get("pdl")
                        pool_targets = [
                            res.get("eql"), major_levels.get("asia_low"), major_levels.get("prev_asia_low"),
                            pdl_val, pwl_val if (pwl_val and (not pdl_val or pwl_val <= pdl_val)) else None,
                        ]
                        targets = [p for p in (pool_targets + ext_targets) if p and p < entry_px]
                        nearest = max(targets) if targets else None

                    if nearest is None:
                        res["runway_r"] = None
                        res["nearest_target_px"] = None
                        res["runway_pass"] = True
                        res["liquidity_status"] = "OPEN_AIR"
                    else:
                        runway_dist = abs(nearest - entry_px)
                        res["runway_r"] = round(runway_dist / sl_dist, 2)
                        res["nearest_target_px"] = round(nearest, 2)
                        res["runway_pass"] = res["runway_r"] >= min_runway
                        res["liquidity_status"] = "CLEAR" if res["runway_pass"] else "OBSTRUCTED"

                        if res["runway_pass"]:
                            bus.post(
                                sender=self.name,
                                recipient="COMMANDER",
                                msg_type="RUNWAY_AUDIT_PASS",
                                payload=res,
                                dialogue_urdu=f"Liquidity Runway PASS: Agla major pool ${nearest:.2f} par hai ({res['runway_r']}R free space). Rasta bilkul saaf hai!"
                            )
                        else:
                            bus.post(
                                sender=self.name,
                                recipient="COMMANDER",
                                msg_type="RUNWAY_WARNING",
                                payload=res,
                                dialogue_urdu=f"⚠️ Liquidity Runway Warning: Agla opposing level ${nearest:.2f} sirf {res['runway_r']}R door hai (Kam az kam {min_runway:.1f}R chahiye)."
                            )
        except Exception as e:
            print(f"[LIQUIDITY_MAPPER WARN] runway: {e}")

        return res


# Global singleton
liquidity_mapper = LiquidityMapper()

