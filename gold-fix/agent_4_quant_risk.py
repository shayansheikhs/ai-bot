"""
Agent 4: Quant Risk (ATR SL, lot size, spread, margin, net R:R)
Lot size MT5 ke symbol_info (tick_value/tick_size) se nikalta hai, isliye har broker par sahi.
Koi bhi cheez missing ho to risk_pass False (fail closed).
"""
import math

import gold_config as cfg


def _floor_step(x, step):
    return math.floor(x / step + 1e-9) * step


def run_agent_4(source, side, rep3):
    out = {"risk_pass": False, "status_reason": "", "side": side}
    if not rep3.get("data_ok") or rep3.get("sweep_extreme") is None:
        out["status_reason"] = "Agent 3 se structure levels nahi mile"
        return out
    tick, info, acct = source.get_tick(), source.get_symbol_info(), source.get_account()
    if not tick or not info or not acct:
        out["status_reason"] = "Tick/symbol info/account MT5 se nahi mile (fail closed)"
        return out
    if not info["trade_allowed"]:
        out["status_reason"] = "Broker ne is symbol par trading disable ki hai"
        return out
    age = tick.get("age_sec")
    if age is None or age > cfg.MAX_TICK_AGE_SEC:
        out["status_reason"] = f"Tick purana hai ({age if age is None else int(age)}s) - market band ya feed ruki hui"
        return out

    spread = tick["ask"] - tick["bid"]
    if spread > cfg.MAX_SPREAD_USD:
        out["status_reason"] = f"Spread ${spread:.2f} > limit ${cfg.MAX_SPREAD_USD:.2f}"
        out["spread"] = round(spread, 2)
        return out
    try:
        m5_sp = source.get_rates("M5", 30) if hasattr(source, "get_rates") else None
        sp_hist = [float(x) for x in ((m5_sp or {}).get("spread") or []) if x is not None and x > 0]
        if len(sp_hist) >= 10:
            s_sorted = sorted(sp_hist)
            med_sp = s_sorted[len(s_sorted) // 2]
            sp_mult = float(getattr(cfg, "SPREAD_MEDIAN_MULT", 2.0))
            if med_sp > 0 and spread > sp_mult * med_sp:
                out["status_reason"] = f"Spread anomaly ${spread:.2f} > {sp_mult:.1f}x median (${med_sp:.2f})"
                out["spread"] = round(spread, 2)
                return out
    except Exception:
        pass

    entry = tick["ask"] if side == "BUY" else tick["bid"]
    atr1h = rep3["atr_1h"]
    ext = rep3["sweep_extreme"]
    # Spread Spike Protection Buffer: broker ki artificial wick hunt se bachein
    spread_buf = max(cfg.SL_STRUCT_BUFFER_ATR * atr1h, spread * 1.5)
    struct_dist = (entry - ext + spread_buf) if side == "BUY" else (ext - entry + spread_buf)
    swing_sl_dist = max(cfg.SL_ATR_MULT * atr1h, struct_dist)
    sgn = 1 if side == "BUY" else -1

    # Primary plan selection: 5M Sniper tabhi use hota hai jab ABHI ki market price se
    # sniper SL level tak ka fasla valid tight range mein ho. Warna 1H swing plan.
    sl_dist = swing_sl_dist
    plan_type = "SWING_1H"
    if getattr(cfg, "SWING_15M_PLAN", False):
        # v7.3: 15m swing - SL sirf 15m sweep extreme ke peeche (+buffer), 1x ATR floor nahi; min 0.35x ATR
        sl_dist = max(getattr(cfg, "SWING_15M_MIN_SL_ATR", 0.35) * atr1h, struct_dist)
        plan_type = "SWING_15M"
    order_type = "MARKET"
    sniper_note = None
    sn = rep3.get("sniper_info") or {}
    if sn.get("sniper_found") and sn.get("sniper_sl"):
        s_entry, s_sl = float(sn["sniper_entry"]), float(sn["sniper_sl"])
        if getattr(cfg, "SNIPER_SL_BEYOND_SWEEP", False):
            s_sl = (min(s_sl, ext - spread_buf) if side == "BUY" else max(s_sl, ext + spread_buf))
        floor = max(2.0, spread * 2.0, getattr(cfg, "SNIPER_MIN_SL_ATR", 0.35) * atr1h)
        cap = max(cfg.SNIPER_MAX_SL_USD, floor) if not getattr(cfg, "SNIPER_SL_BEYOND_SWEEP", False) else max(cfg.SNIPER_MAX_SL_USD, swing_sl_dist)
        # Price sniper entry se aage (SL ki taraf) nikal chuki? to market fill, warna apni entry par LIMIT
        past_entry = (entry <= s_entry) if side == "BUY" else (entry >= s_entry)
        use_limit = getattr(cfg, "SNIPER_LIMIT_ORDERS", True) and not past_entry
        cand_entry = s_entry if use_limit else entry
        cand_dist = (cand_entry - s_sl) if side == "BUY" else (s_sl - cand_entry)
        if floor <= cand_dist <= cap:
            sl_dist = cand_dist
            plan_type = "SNIPER_5M"
            if use_limit:
                order_type = "LIMIT"
                entry = cand_entry
        else:
            sniper_note = (f"Sniper skip: SL ${cand_dist:.2f} allowed range ${floor:.2f}-${cap:.2f} se bahar "
                           f"(min {getattr(cfg, 'SNIPER_MIN_SL_ATR', 0.35)}x ATR) - 1H swing plan use hua")
    if sl_dist <= 0:
        out["status_reason"] = "SL distance invalid"
        return out
    sl = entry - sgn * sl_dist
    tp1 = entry + sgn * cfg.TP1_R * sl_dist
    tp2 = entry + sgn * cfg.TP2_R * sl_dist
    tp3 = entry + sgn * float(getattr(cfg, "TP3_R", 6.0)) * sl_dist
    net_rr = (cfg.TP1_R * sl_dist - spread) / (sl_dist + spread)

    # Session realism: Asian session mein wide 1H swing SL/TP nahi chalte (range compression)
    offsession_block = None
    sess_name = rep3.get("session_name", "")
    # FIX: sirf asli ASIAN session; London/NY ka off-killzone neeche wali off-session branch mein jata hai
    is_asian = (sess_name == "ASIAN")
    if is_asian and getattr(cfg, "ASIAN_MODE_SNIPER_ONLY", True):
        # Asian session mein SWING_1H with wide SL (> 1.0 ATR) strictly blocked
        if plan_type in ("SWING_1H", "SWING_15M") and sl_dist > 1.0 * atr1h:
            offsession_block = (f"Asian Session: Wide 1H Swing SL (${sl_dist:.2f} > 1.0x ATR ${atr1h:.2f}) disallowed. "
                                f"Asian low volatility mein sirf tight SNIPER_5M / Scalp allow hai.")
        elif plan_type in ("SWING_1H", "SWING_15M"):
            tp1_dist = cfg.TP1_R * sl_dist
            cap = cfg.OFFSESSION_TP1_MAX_ATR * atr1h
            if tp1_dist > cap:
                min_off_rr = getattr(cfg, "MIN_NET_RR_OFFSESSION", 1.3)
                adapted_tp1_dist = min(tp1_dist, max(cap, min_off_rr * (sl_dist + spread) + spread))
                adapted_net_rr = (adapted_tp1_dist - spread) / (sl_dist + spread)
                if adapted_net_rr >= min_off_rr and adapted_tp1_dist <= tp1_dist:
                    tp1 = entry + sgn * adapted_tp1_dist
                    net_rr = adapted_net_rr
                    out["session_adapted_tp"] = True
                else:
                    offsession_block = f"Asian Session: TP1 ${tp1_dist:.0f} exceeds session capacity (${cap:.0f}). Requires 5M Sniper."
    elif plan_type in ("SWING_1H", "SWING_15M") and not rep3.get("in_killzone", True):
        tp1_dist = cfg.TP1_R * sl_dist
        cap = cfg.OFFSESSION_TP1_MAX_ATR * atr1h
        if tp1_dist > cap:
            min_off_rr = getattr(cfg, "MIN_NET_RR_OFFSESSION", 1.3)
            adapted_tp1_dist = min(tp1_dist, max(cap, min_off_rr * (sl_dist + spread) + spread))
            adapted_net_rr = (adapted_tp1_dist - spread) / (sl_dist + spread)
            if adapted_net_rr >= min_off_rr and adapted_tp1_dist <= tp1_dist:
                tp1 = entry + sgn * adapted_tp1_dist
                net_rr = adapted_net_rr
                out["session_adapted_tp"] = True
            else:
                offsession_block = (f"Off-session: TP1 ${tp1_dist:.0f} door hai (limit ${cap:.0f} = "
                                    f"{cfg.OFFSESSION_TP1_MAX_ATR}x 1H ATR). Is session mein sirf tight 5M Sniper setup chalega")

    # Early Breakeven Trigger (Zero Loss Rule: +1.0R instead of +1.5R)
    be_mult = getattr(cfg, "AUTO_BREAKEVEN_R", 1.0)
    be_price = entry + sgn * (be_mult * sl_dist)
    be_instruction = f"Jab price {be_price:.2f} (+{be_mult:.1f}R) pohnche to SL ko entry ({entry:.2f}) par shift karein (Zero Loss)"

    # Dynamic Structural Trailing Stop Engine (+2.0R Trigger -> +1.0R Profit Lock)
    trail_trigger_r = getattr(cfg, "TRAILING_TRIGGER_R", 2.0)
    trail_trigger_price = entry + sgn * (trail_trigger_r * sl_dist)
    trail_sl_target = round(entry + sgn * (1.0 * sl_dist), info["digits"])
    trail_instruction = (f"Jab price {trail_trigger_price:.2f} (+{trail_trigger_r:.1f}R) pohnche to "
                         f"SL ko {trail_sl_target:.2f} (+1.0R Guaranteed Profit Lock) par trail karein")

    # FVG / 50% Equilibrium Limit Entry (Chasing breakout se bachein)
    ideal_entry = rep3.get("ideal_entry", entry)
    fvg_sl_dist = max(atr1h * 0.8, (ideal_entry - ext + spread_buf) if side == "BUY" else (ext - ideal_entry + spread_buf))
    fvg_tp1 = ideal_entry + sgn * cfg.TP1_R * fvg_sl_dist
    fvg_tp2 = ideal_entry + sgn * cfg.TP2_R * fvg_sl_dist

    value_per_unit_lot = info["tick_value"] / info["tick_size"]      # $ per $1 price move per 1 lot
    risk_per_lot = sl_dist * value_per_unit_lot
    # FIX: open losing trade ho to equity balance se kam - risk dono mein se chhote par
    risk_base = acct["balance"]
    if getattr(cfg, "RISK_ON_MIN_BALANCE_EQUITY", True) and acct.get("equity") is not None:
        risk_base = min(float(acct["balance"]), float(acct["equity"]))
    pct_risk = risk_base * cfg.MAX_RISK_PCT_OF_BALANCE / 100.0
    allowed = pct_risk if cfg.MAX_RISK_USD is None else min(cfg.MAX_RISK_USD, pct_risk)
    lot = _floor_step(allowed / risk_per_lot, info["volume_step"])
    if lot < info["volume_min"]:
        lot = info["volume_min"]
    lot = min(lot, info["volume_max"])
    max_lot_cap = getattr(cfg, "MAX_LOT_CAP", None)
    if max_lot_cap is not None and float(max_lot_cap) > 0:
        lot = max(info["volume_min"], min(lot, float(max_lot_cap)))
    risk_usd = lot * risk_per_lot

    margin = source.calc_margin(side, lot, entry)
    unit_prec = int(info.get("trade_units_precision", 0) or 0)
    min_trade_units = float(info.get("minimum_trade_size", 1) or 1)
    # On OANDA XAU_USD, 1 unit = 1 troy ounce ($1 move = $1 P/L); on standard 100oz FX/Gold CFD, 0.01 lot = 1 oz
    units_raw = allowed / sl_dist if sl_dist > 0 else 1.0
    units = max(min_trade_units, round(units_raw, unit_prec) if unit_prec > 0 else float(int(units_raw)))
    if unit_prec == 0:
        units = int(units)
    lot_ounces = int(round(lot * 100))
    out.update({
        "plan_type": plan_type, "order_type": order_type, "sniper_note": sniper_note,
        "limit_expiry_min": getattr(cfg, "SNIPER_LIMIT_EXPIRY_MIN", 45) if order_type == "LIMIT" else None,
        "swing_sl": round(entry - sgn * swing_sl_dist, info["digits"]),
        "swing_tp1": round(entry + sgn * cfg.TP1_R * swing_sl_dist, info["digits"]),
        "entry": round(entry, info["digits"]), "sl": round(sl, info["digits"]),
        "tp1": round(tp1, info["digits"]), "tp2": round(tp2, info["digits"]), "tp3": round(tp3, info["digits"]),
        "sl_distance": round(sl_dist, 2), "spread": round(spread, 2), "net_rr_tp1": round(net_rr, 2),
        "lot": round(lot, 2), "units": units, "lot_ounces": lot_ounces,
        "partial_weights": list(getattr(cfg, "PARTIAL_WEIGHTS", (0.4, 0.4, 0.2))),
        "risk_usd": round(risk_usd, 2), "allowed_risk_usd": round(allowed, 2),
        "margin_usd": round(margin, 2) if margin is not None else None,
        "balance": acct["balance"], "atr_1h": round(atr1h, 2),
        "be_trigger": round(be_price, info["digits"]),
        "be_rule": be_instruction,
        "trail_trigger": round(trail_trigger_price, info["digits"]),
        "trail_sl": trail_sl_target,
        "trail_rule": trail_instruction,
        "fvg_limit_entry": round(ideal_entry, info["digits"]),
        "fvg_limit_sl": round(ideal_entry - sgn * fvg_sl_dist, info["digits"]),
        "fvg_limit_tp1": round(fvg_tp1, info["digits"]),
        "fvg_limit_tp2": round(fvg_tp2, info["digits"])
    })

    # ICT Draw on Liquidity (DoL) Objective
    dol_target = None
    dol_label = None
    if side == "BUY":
        targets = [("Asian High", rep3.get("asia_high")), ("PDH", rep3.get("pdh")), ("PWH", rep3.get("pwh"))]
        valid_t = [(lbl, lvl) for lbl, lvl in targets if lvl and lvl > entry]
        if valid_t:
            valid_t.sort(key=lambda x: x[1])
            dol_label, dol_target = valid_t[0]
    else:
        targets = [("Asian Low", rep3.get("asia_low")), ("PDL", rep3.get("pdl")), ("PWL", rep3.get("pwl"))]
        valid_t = [(lbl, lvl) for lbl, lvl in targets if lvl and lvl < entry]
        if valid_t:
            valid_t.sort(key=lambda x: x[1], reverse=True)
            dol_label, dol_target = valid_t[0]

    if dol_target:
        dol_dist = abs(dol_target - entry)
        dol_rr = round((dol_dist - spread) / (sl_dist + spread), 2)
        out["dol_target"] = round(dol_target, info["digits"])
        out["dol_desc"] = f"Draw on Liquidity: {dol_label} @ {dol_target:.2f} ({dol_rr}R)"

    # Order Block Sniper Limit Setup (1:5+ R:R Target)
    ob_info = rep3.get("ob_info", {})
    if ob_info and ob_info.get("ob_found"):
        ob_entry = ob_info.get("ob_mt") or (ob_info.get("ob_top") if side == "BUY" else ob_info.get("ob_bottom"))
        if side == "BUY":
            ob_sl = round(ob_info["ob_bottom"] - spread_buf, info["digits"])
            ob_sl_dist = max(spread * 2.0, ob_entry - ob_sl)
        else:
            ob_sl = round(ob_info["ob_top"] + spread_buf, info["digits"])
            ob_sl_dist = max(spread * 2.0, ob_sl - ob_entry)

        ob_tp1 = round(ob_entry + sgn * 2.5 * ob_sl_dist, info["digits"])
        ob_tp2 = round(ob_entry + sgn * 5.0 * ob_sl_dist, info["digits"])
        ob_rr = round((5.0 * ob_sl_dist - spread) / (ob_sl_dist + spread), 2)

        out.update({
            "ob_entry": round(ob_entry, info["digits"]),
            "ob_sl": ob_sl,
            "ob_tp1": ob_tp1,
            "ob_tp2": ob_tp2,
            "ob_rr": ob_rr,
            "ob_confluence": ob_info.get("ob_confluence", False),
            "ob_desc": ob_info.get("ob_desc")
        })

    # 5M Sniper Re-Entry Quant Setup
    sniper_info = rep3.get("sniper_info")
    if sniper_info and sniper_info.get("sniper_found"):
        s_entry = sniper_info["sniper_entry"]
        s_sl = sniper_info["sniper_sl"]
        # FIX: jab plan khud SNIPER_5M ho to wahi SL distance (sweep-adjusted) use karo jo order par lagega
        s_sl_dist = sl_dist if plan_type == "SNIPER_5M" else sniper_info["sniper_sl_dist"]
        s_risk_per_lot = s_sl_dist * value_per_unit_lot
        s_lot = _floor_step(allowed / s_risk_per_lot, info["volume_step"]) if s_risk_per_lot > 0 else info["volume_min"]
        s_lot = max(info["volume_min"], min(s_lot, info["volume_max"]))
        if max_lot_cap is not None and float(max_lot_cap) > 0:
            s_lot = max(info["volume_min"], min(s_lot, float(max_lot_cap)))
        out.update({
            "sniper_entry": s_entry,
            "sniper_sl": s_sl,
            "sniper_tp1": sniper_info["sniper_tp1"],
            "sniper_tp2": sniper_info["sniper_tp2"],
            "sniper_lot": round(s_lot, 2),
            "sniper_rr": sniper_info["sniper_rr"],
            "sniper_desc": sniper_info["sniper_desc"]
        })
    max_mult = 1.0 if getattr(cfg, "STRICT_MIN_LOT_RISK_REJECT", False) else cfg.MAX_LOT_RISK_OVERSHOOT
    if risk_usd > allowed * max_mult + 1e-9:
        out["status_reason"] = (
            f"Minimum broker lot ({lot}) risk ${risk_usd:.2f} exceeds permitted risk ${allowed:.2f}. "
            f"Trade rejected for strict risk compliance."
        )
        return out
    if margin is None:
        out["status_reason"] = "Margin calculate nahi hua (fail closed)"
        return out
    if margin > acct["balance"] * cfg.MAX_MARGIN_PCT_OF_BALANCE / 100.0:
        out["status_reason"] = f"Margin ${margin:.2f} > balance ka {cfg.MAX_MARGIN_PCT_OF_BALANCE:.0f}% (risk control)"
        return out
    min_rr_thresh = getattr(cfg, "MIN_NET_RR_OFFSESSION", 1.3) if out.get("session_adapted_tp") else cfg.MIN_NET_RR
    if net_rr < min_rr_thresh:
        out["status_reason"] = f"Net R:R {net_rr:.2f} < {min_rr_thresh}"
        return out
    if offsession_block:
        out["status_reason"] = offsession_block
        return out
    out["risk_pass"] = True
    out["status_reason"] = "Risk OK"
    return out
