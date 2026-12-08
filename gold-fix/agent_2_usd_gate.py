"""
Agent 2: USD Macro Confluence Engine
Gold aur US Dollar (DXY) ka correlation advisory check karta hai.
Intraday Gold apne SMC price action par trade hota hai, is liye USD Gate default mein
kisi bhi genuine SMC trade ko HARD BLOCK nahi karta (sirf advisory confluence deta hai).
"""
import math
import gold_config as cfg
from indicators import ema


def _pearson_corr(xs, ys):
    n = min(len(xs), len(ys))
    if n < 10:
        return None
    mx = sum(xs[-n:]) / float(n)
    my = sum(ys[-n:]) / float(n)
    num = sum((xs[-n + i] - mx) * (ys[-n + i] - my) for i in range(n))
    dx = math.sqrt(sum((xs[-n + i] - mx) ** 2 for i in range(n)))
    dy = math.sqrt(sum((ys[-n + i] - my) ** 2 for i in range(n)))
    if dx <= 1e-12 or dy <= 1e-12:
        return None
    return round(num / (dx * dy), 3)


def compute_rolling_macro_context(source, window=24):
    """
    Honest rolling macro correlation across legitimate available feeds (DXY, US10Y,
    US Real Yield, Silver, VIX, Gold Futures). Never assumes constant correlations and
    explicitly marks missing instruments UNAVAILABLE.
    """
    gold_h1 = (source.get_rates("H1", max(40, window + 10)) if source and hasattr(source, "get_rates") else None) or {}
    g_closes = gold_h1.get("close") or []
    g_ret = [g_closes[i] - g_closes[i - 1] for i in range(1, len(g_closes))] if len(g_closes) > window else []

    specs = [
        ("DXY", getattr(cfg, "USD_SYMBOL_CANDIDATES", ["USDX", "DXY", "DX-Y.NYB", "DX=F"])),
        ("US10Y", getattr(cfg, "YIELD_SYMBOL_CANDIDATES", ["US10Y", "TNX", "^TNX"])),
        ("US_REAL_YIELD", ["DFII10", "TIP", "US10YR_REAL"]),
        ("SILVER", getattr(cfg, "SILVER_SYMBOL_CANDIDATES", ["XAGUSD", "SI=F"])),
        ("VIX", ["VIX", "^VIX"]),
        ("GOLD_FUTURES", ["GC=F", "XAU_GC"]),
    ]
    factors = {}
    for label, cands in specs:
        sym = source.find_optional(cands) if (source and hasattr(source, "find_optional")) else None
        if not sym:
            factors[label] = {"available": False, "status": "UNAVAILABLE", "symbol": None, "rolling_corr_h1": None}
            continue
        r = source.get_rates("H1", max(40, window + 10), symbol=sym) or {}
        cl = r.get("close") or []
        if len(cl) <= window or not g_ret:
            factors[label] = {"available": False, "status": "INSUFFICIENT_SYNCHRONIZED_DATA", "symbol": sym, "rolling_corr_h1": None}
            continue
        m_ret = [cl[i] - cl[i - 1] for i in range(1, len(cl))]
        corr = _pearson_corr(g_ret[-window:], m_ret[-window:])
        factors[label] = {
            "available": True,
            "status": "AVAILABLE",
            "symbol": sym,
            "last": round(float(cl[-1]), 3),
            "rolling_corr_h1": corr,
            "window_bars": window,
        }
    return {
        "rolling_window_bars": window,
        "constant_correlation_assumed": False,
        "factors": factors,
    }


def check_us10y_yield(source, side):
    """
    US 10-Year Treasury Yield Macro Engine:
    Higher yields = capital flows out of non-yielding Gold into Treasuries (Bearish Gold).
    Lower yields = capital flows into Gold (Bullish Gold).
    """
    if not getattr(cfg, "USE_YIELD_GATE", True):
        return {"yield_checked": False, "yield_confluence": False, "yield_desc": None}
    sym = source.find_optional(getattr(cfg, "YIELD_SYMBOL_CANDIDATES", []))
    if not sym:
        return {"yield_checked": False, "yield_confluence": False, "yield_desc": "US10Y symbol broker mein nahi mila (neutral)"}
    r = source.get_rates("H1", 60, symbol=sym)
    if not r or len(r["close"]) < 20:
        return {"yield_checked": False, "yield_confluence": False, "yield_desc": "US10Y rates unavailable"}

    c = r["close"]
    y_fast = ema(c, 10)
    y_slow = ema(c, 30)
    if y_fast is None or y_slow is None:
        return {"yield_checked": False, "yield_confluence": False, "yield_desc": "US10Y EMA insufficient"}

    y_rising = c[-1] > y_fast and y_fast > y_slow
    y_falling = c[-1] < y_fast and y_fast < y_slow

    # Rising yields favor SELL on Gold; Falling yields favor BUY on Gold
    aligned = (side == "SELL" and y_rising) or (side == "BUY" and y_falling)
    opposed = (side == "BUY" and y_rising) or (side == "SELL" and y_falling)

    desc = f"US10Y Yield ({sym}) {'RISING (Macro Bearish Gold Pressure)' if y_rising else 'FALLING (Macro Bullish Gold Tailwind)' if y_falling else 'FLAT'}"
    return {
        "yield_checked": True,
        "yield_symbol": sym,
        "yield_val": round(c[-1], 3),
        "yield_rising": y_rising,
        "yield_falling": y_falling,
        "yield_confluence": aligned,
        "yield_opposed": opposed,
        "yield_desc": desc
    }


def run_agent_2(source, side):
    y_info = check_us10y_yield(source, side)
    if not getattr(cfg, "USE_USD_GATE", False):
        score = 60 if y_info.get("yield_confluence") else (40 if y_info.get("yield_opposed") else 50)
        return {
            "usd_gate_pass": True,
            "usd_confluence": bool(y_info.get("yield_confluence")),
            "yield_info": y_info,
            "enabled": False,
            "dxy_trend_1h": "BYPASSED",
            "dxy_bias": "BYPASSED",
            "score": score,
            "status_reason": f"Pure SMC mode (USD Gate bypass) | {y_info.get('yield_desc')}"
        }
    sym = source.find_optional(cfg.USD_SYMBOL_CANDIDATES)
    if not sym:
        return {
            "usd_gate_pass": True,
            "usd_confluence": False,
            "yield_info": y_info,
            "enabled": False,
            "dxy_trend_1h": "UNAVAILABLE",
            "dxy_bias": "N/A",
            "score": 50,
            "status_reason": "USD index symbol broker mein nahi mila (SMC trade unimpeded)"
        }
    r = source.get_rates("H1", 260, symbol=sym)
    if not r:
        return {
            "usd_gate_pass": True,
            "usd_confluence": False,
            "yield_info": y_info,
            "enabled": False,
            "dxy_trend_1h": "UNAVAILABLE",
            "dxy_bias": "N/A",
            "score": 50,
            "status_reason": "USD index data nahi mila (SMC trade unimpeded)"
        }
    c = r["close"]
    e50, e200 = ema(c, cfg.EMA_FAST), ema(c, cfg.EMA_SLOW)
    if e50 is None or e200 is None:
        return {
            "usd_gate_pass": True,
            "usd_confluence": False,
            "yield_info": y_info,
            "enabled": False,
            "dxy_trend_1h": "NEUTRAL",
            "dxy_bias": "NEUTRAL",
            "score": 50,
            "status_reason": "USD index candles insufficient"
        }
    usd_bull = c[-1] > e50 and e50 > e200
    usd_bear = c[-1] < e50 and e50 < e200
    dxy_trend = "BULL" if usd_bull else ("BEAR" if usd_bear else "NEUTRAL")

    is_aligned = (side == "SELL" and usd_bull) or (side == "BUY" and usd_bear)
    is_opposed = (side == "BUY" and usd_bull) or (side == "SELL" and usd_bear)
    base_score = 80 if is_aligned else (20 if is_opposed else 50)
    if y_info.get("yield_confluence"):
        base_score = min(100, base_score + 10)

    strict_block = getattr(cfg, "USD_GATE_STRICT_BLOCK", False)
    if is_opposed:
        if strict_block:
            return {
                "usd_gate_pass": False,
                "usd_confluence": False,
                "yield_info": y_info,
                "enabled": True,
                "dxy_symbol": sym,
                "dxy_trend_1h": dxy_trend,
                "dxy_bias": dxy_trend,
                "score": base_score,
                "status_reason": f"USD ({sym}) 1H {'bullish' if usd_bull else 'bearish'} - strict USD gate block | {y_info.get('yield_desc')}"
            }
        else:
            return {
                "usd_gate_pass": True,
                "usd_confluence": False,
                "yield_info": y_info,
                "enabled": True,
                "dxy_symbol": sym,
                "dxy_trend_1h": dxy_trend,
                "dxy_bias": dxy_trend,
                "score": base_score,
                "status_reason": f"USD ({sym}) diverged (Advisory: Gold SMC independent move) | {y_info.get('yield_desc')}"
            }
    elif is_aligned:
        return {
            "usd_gate_pass": True,
            "usd_confluence": True,
            "yield_info": y_info,
            "enabled": True,
            "dxy_symbol": sym,
            "dxy_trend_1h": dxy_trend,
            "dxy_bias": dxy_trend,
            "score": base_score,
            "status_reason": f"USD ({sym}) 1H aligned ({dxy_trend}) - Macro Confluence +1 | {y_info.get('yield_desc')}"
        }
    else:
        return {
            "usd_gate_pass": True,
            "usd_confluence": False,
            "yield_info": y_info,
            "enabled": True,
            "dxy_symbol": sym,
            "dxy_trend_1h": dxy_trend,
            "dxy_bias": dxy_trend,
            "score": base_score,
            "status_reason": f"USD ({sym}) 1H neutral | {y_info.get('yield_desc')}"
        }
