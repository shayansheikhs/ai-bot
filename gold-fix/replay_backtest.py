#!/usr/bin/env python3
"""
Replay backtest / paper-trade simulator for the Gold desk.

Desk ke asli agents (agent_1..4 + gold_coordinator) ko purane candles par har 15 minute step par
dobara chalata hai, approved signals ko paper trade ki tarah M5 candles par simulate karta hai
(desk ke apne rules: BE @ +AUTO_BREAKEVEN_R, partial @ TP1 sirf lot >= 0.02 par, trail @ +TRAILING_TRIGGER_R).

LIMITATIONS (report mein bhi likhi hain):
  * Data Yahoo GC=F (futures) hai, OANDA spot nahi - price/volume thora alag ho sakta hai.
  * Silver (SMT) aur DXY replay mein nahi hain. News sirf calendar.json ke events tak.
  * Same candle mein SL aur TP dono aayen to SL pehle maana jata hai (conservative).
  * Spread har exit par cfg-style 0.30 USD lagaya jata hai.
Usage:
  python replay_backtest.py --days 15 --profiles current,current_risk110,baseline
"""
import argparse
import csv
import json
import os
import sys
import tempfile
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import gold_config as cfg
import gold_coordinator as coord
from agent_1_session_news import check_session
from mt5_client import LiveWebSource

HERE = os.path.dirname(os.path.abspath(__file__))
TFM = {"M5": 5, "M15": 15, "H1": 60, "H4": 240, "D1": 1440}
KEYS = ("time", "open", "high", "low", "close", "vol")
SPREAD = 0.30
SLIPPAGE_USD = 0.15
COMMISSION_USD = 0.07


def modeled_spread_for_ts(ts_utc, fallback=SPREAD):
    """Session-aware modeled XAU/USD spread when historical bid/ask quotes are unavailable."""
    try:
        sess = check_session(datetime.fromtimestamp(int(ts_utc), tz=timezone.utc)).get("name", "")
        if "ASIAN" in str(sess).upper():
            return 0.60
    except Exception:
        pass
    return float(fallback)


def _resample(m5, minutes):
    sec = minutes * 60; out = {k: [] for k in KEYS}; cur = None
    for i, t in enumerate(m5["time"]):
        b = (t // sec) * sec
        if b != cur:
            cur = b
            for k, v in (("time", b), ("open", m5["open"][i]), ("high", m5["high"][i]), ("low", m5["low"][i]),
                         ("close", m5["close"][i]), ("vol", m5["vol"][i])):
                out[k].append(v)
        else:
            out["high"][-1] = max(out["high"][-1], m5["high"][i]); out["low"][-1] = min(out["low"][-1], m5["low"][i])
            out["close"][-1] = m5["close"][i]; out["vol"][-1] += m5["vol"][i]
    return out


def load_dukascopy_csv(path):
    """Dukascopy XAUUSD M5 CSV (timestamp ms UTC,open,high,low,close[,volume]) -> dict of lists (UTC)."""
    d = {k: [] for k in KEYS}
    with open(path, encoding="utf-8") as f:
        rd = csv.reader(f)
        for row in rd:
            if not row or not row[0].strip().lstrip("-").isdigit():
                continue
            o, h, l, c = map(float, row[1:5])
            if h <= 0:
                continue
            # FIX: Dukascopy "flat" filler candles (o=h=l=c, volume 0; weekend/market band) skip - asli trading nahi
            if o == h == l == c and (len(row) <= 5 or not row[5] or float(row[5]) == 0.0):
                continue
            d["time"].append(int(row[0]) // 1000); d["open"].append(o); d["high"].append(h)
            d["low"].append(l); d["close"].append(c); d["vol"].append(float(row[5]) if len(row) > 5 and row[5] else 0.0)
    return d

# Config overrides. "session_aware" = jo abhi updated gold_config.py mein hai.
PROFILES = {
    "of_sweep_rvol": {"OF_REQUIRE_SWEEP_RVOL": True},
    "of_delta_div": {"OF_REQUIRE_DELTA_DIV": True},
    "of_volume_zone": {"OF_REQUIRE_VOLUME_ZONE": True},
    # v1 (pichla fixed version) ka behaviour: market sniper, koi ATR floor nahi, MSS 8, bias filter off
    "v1_before": {"SNIPER_MIN_SL_ATR": 0.0, "SNIPER_LIMIT_ORDERS": False, "MSS_MAX_AGE_BARS": 8,
                  "COUNTER_BIAS_MIN_CONFLUENCES": 0},
    "v2_sweep_sl": {"SNIPER_SL_BEYOND_SWEEP": True},
    "session_aware": {},
    # v8.5 research variants (R-mode: risk cap bypass, R-based compare)
    "c_best_real150": {"RVOL_MIN": 1.2, "ALLOWED_SESSIONS": ("NEW YORK", "ASIAN"), "ALLOW_MAJOR_REVERSALS": False, "DISCOUNT_MAX_PCT": 100.0, "PREMIUM_MIN_PCT": 0.0, "REQUIRE_MAJOR_LIQUIDITY": False, "COUNTER_BIAS_MIN_CONFLUENCES": 0, "MSS_MAX_AGE_BARS": 8},
    "e_best_nobe_real150": {"RVOL_MIN": 1.2, "ALLOWED_SESSIONS": ("NEW YORK", "ASIAN"), "ALLOW_MAJOR_REVERSALS": False, "DISCOUNT_MAX_PCT": 100.0, "PREMIUM_MIN_PCT": 0.0, "REQUIRE_MAJOR_LIQUIDITY": False, "COUNTER_BIAS_MIN_CONFLUENCES": 0, "MSS_MAX_AGE_BARS": 8, "AUTO_BREAKEVEN_ENABLED": False},
    "r_a_current": {"MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0, "AUTO_PARTIAL_CLOSE_ENABLED": False},
    "r_b_strict": {"MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0, "AUTO_PARTIAL_CLOSE_ENABLED": False, "RVOL_MIN": 1.0, "REQUIRE_HTF_ALIGNMENT": True, "REQUIRE_KILLZONE": True},
    "b_strict_real5": {"MAX_RISK_USD": 5.0, "MAX_RISK_PCT_OF_BALANCE": 5.0, "RVOL_MIN": 1.0, "REQUIRE_HTF_ALIGNMENT": True, "REQUIRE_KILLZONE": True},
    "r_c_best": {"MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0, "AUTO_PARTIAL_CLOSE_ENABLED": False, "RVOL_MIN": 1.2, "ALLOWED_SESSIONS": ("NEW YORK", "ASIAN"), "ALLOW_MAJOR_REVERSALS": False, "DISCOUNT_MAX_PCT": 100.0, "PREMIUM_MIN_PCT": 0.0, "REQUIRE_MAJOR_LIQUIDITY": False, "COUNTER_BIAS_MIN_CONFLUENCES": 0, "MSS_MAX_AGE_BARS": 8},
    "r_d_trend_only": {"MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0, "AUTO_PARTIAL_CLOSE_ENABLED": False, "REQUIRE_4H_TREND_STRICT": True, "COUNTER_BIAS_MIN_CONFLUENCES": 99, "ALLOW_MAJOR_REVERSALS": False},
    "r_e_best_nobe": {"MAX_RISK_USD": 1e6, "MAX_RISK_PCT_OF_BALANCE": 100.0, "AUTO_PARTIAL_CLOSE_ENABLED": False, "RVOL_MIN": 1.2, "ALLOWED_SESSIONS": ("NEW YORK", "ASIAN"), "ALLOW_MAJOR_REVERSALS": False, "DISCOUNT_MAX_PCT": 100.0, "PREMIUM_MIN_PCT": 0.0, "REQUIRE_MAJOR_LIQUIDITY": False, "COUNTER_BIAS_MIN_CONFLUENCES": 0, "MSS_MAX_AGE_BARS": 8, "AUTO_BREAKEVEN_ENABLED": False},

    "v84_loose_major": {"MAJOR_SWEEP_STRICT": False},   # v8.4 lekin purana (loose) major check
    # v8.4 se pehle wali settings (comparison ke liye)
    "pre_v84": {"RVOL_MIN": 1.0, "MSS_MAX_AGE_BARS": 5, "COUNTER_BIAS_MIN_CONFLUENCES": 3, "MAJOR_SWEEP_STRICT": False,
                "MAX_RISK_USD": 10.0, "MAX_RISK_PCT_OF_BALANCE": 5.0},
    # v7.6 SL-analysis candidates
    "no_offsession": {"REQUIRE_KILLZONE": True},
    "be15": {"AUTO_BREAKEVEN_R": 1.5},
    "noff_be15": {"REQUIRE_KILLZONE": True, "AUTO_BREAKEVEN_R": 1.5},
    "noff_htf": {"REQUIRE_KILLZONE": True, "REQUIRE_HTF_ALIGNMENT": True},
    "guard_off": {"USE_LESSONS_GUARD": False},
    "guard_block": {"LESSONS_GUARD_ALLOW_BLOCK": True},
    "htf_align": {"REQUIRE_HTF_ALIGNMENT": True},
    "swing_only": {"SNIPER_ENABLE_M5": False},
    # v7.3 more-trades study (<=8 variants)
    "m_minor": {"SNIPER_ENABLE_M5": False, "REQUIRE_MAJOR_LIQUIDITY": False},
    "m_mss8": {"SNIPER_ENABLE_M5": False, "MSS_MAX_AGE_BARS": 8},
    "m_s15": {"SNIPER_ENABLE_M5": False, "SWING_15M_PLAN": True},
    "m_minor_mss8": {"SNIPER_ENABLE_M5": False, "REQUIRE_MAJOR_LIQUIDITY": False, "MSS_MAX_AGE_BARS": 8},
    "m_minor_s15": {"SNIPER_ENABLE_M5": False, "REQUIRE_MAJOR_LIQUIDITY": False, "SWING_15M_PLAN": True},
    "m_all": {"SNIPER_ENABLE_M5": False, "REQUIRE_MAJOR_LIQUIDITY": False, "MSS_MAX_AGE_BARS": 8, "SWING_15M_PLAN": True},
    "m_all_htf": {"SNIPER_ENABLE_M5": False, "REQUIRE_MAJOR_LIQUIDITY": False, "MSS_MAX_AGE_BARS": 8,
                  "SWING_15M_PLAN": True, "REQUIRE_HTF_ALIGNMENT": True},
    "swing_htf": {"SNIPER_ENABLE_M5": False, "REQUIRE_HTF_ALIGNMENT": True},
    "atr_regime": {"USE_ATR_REGIME_FILTER": True},
    "news_hist": {"CALENDAR_FILE": os.path.join(HERE, "research", "hist_calendar.json")},
    "htf_atr_news": {"REQUIRE_HTF_ALIGNMENT": True, "USE_ATR_REGIME_FILTER": True,
                     "CALENDAR_FILE": os.path.join(HERE, "research", "hist_calendar.json")},
    "old_loosened": {
        "MAX_LOT_RISK_OVERSHOOT": 1.25,
        "AUTO_BREAKEVEN_R": 1.5,
        "ASIAN_MODE_SNIPER_ONLY": False,
        "ALLOW_ASIAN_REVERSALS": True,
    },
    "baseline": {
        "DEALING_RANGE_BARS_1H": 48, "DISCOUNT_MAX_PCT": 40.0, "PREMIUM_MIN_PCT": 60.0,
        "MSS_PRE_BARS": 5, "MSS_MAX_AGE_BARS": 6, "MSS_MAX_ATR_DIST": 1.25,
        "MAX_LOT_RISK_OVERSHOOT": 1.0, "ALLOW_MAJOR_REVERSALS": False, "SL_ATR_MULT": 1.5,
        "AUTO_BREAKEVEN_R": 1.5,
    },
}


_HIST_CAL = os.path.join(HERE, "research", "hist_calendar.json")
ABLATION_PROFILES = {
    "ab_baseline_strict": {"DEFINITION_PROFILE": "strict", "REQUIRE_KILLZONE": True, "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL},
    "ab_loose_scored75": {"DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL},
    "ab_adx_vwap_hard": {"DEFINITION_PROFILE": "loose", "ADX_HARD_GATE": True, "VWAP_HARD_GATE": True, "CALENDAR_FILE": _HIST_CAL},
    "ab_no_adx": {"ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "ADX_FILTER_ENABLED": False, "CALENDAR_FILE": _HIST_CAL},
    "ab_no_vwap": {"ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "VWAP_FILTER_ENABLED": False, "CALENDAR_FILE": _HIST_CAL},
    "ab_no_news": {"NEWS_BEFORE_MIN": 0, "NEWS_AFTER_MIN": 0, "CALENDAR_FILE": _HIST_CAL},
    "ab_raw_unfiltered": {"DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": False, "ADX_FILTER_ENABLED": False, "VWAP_FILTER_ENABLED": False, "NEWS_BEFORE_MIN": 0, "NEWS_AFTER_MIN": 0, "ENFORCE_MIN_SCORE": False, "CALENDAR_FILE": _HIST_CAL},
}
PROFILES.update(ABLATION_PROFILES)

# Full institutional & hypothesis-testing profiles (with historical macro calendar)
PROFILES.update({
    "inst_strict_full": {
        "DEFINITION_PROFILE": "strict", "REQUIRE_KILLZONE": True, "ENFORCE_MIN_SCORE": True,
        "SIGNAL_SCORE_MIN": 75, "ADX_HARD_GATE": True, "VWAP_HARD_GATE": True,
        "REQUIRE_HTF_ALIGNMENT": True, "CALENDAR_FILE": _HIST_CAL,
    },
    "inst_loose_scored": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "ENFORCE_MIN_SCORE": True,
        "SIGNAL_SCORE_MIN": 75, "ADX_HARD_GATE": True, "VWAP_HARD_GATE": True,
        "REQUIRE_HTF_ALIGNMENT": True, "CALENDAR_FILE": _HIST_CAL,
    },
    "major_liq_htf": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "REQUIRE_HTF_ALIGNMENT": True,
        "REQUIRE_MAJOR_LIQUIDITY": True, "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75,
        "CALENDAR_FILE": _HIST_CAL,
    },
    "ict_ny_kz": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "ict_ny_vwap_norev": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "ict_ny_tuned_rr": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True,
        "AUTO_BREAKEVEN_R": 1.35, "TP1_R": 1.8, "TP2_R": 3.0,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "final_fixed_defaults": {
        "DEFINITION_PROFILE": "loose", "CALENDAR_FILE": _HIST_CAL,
    },
    "final_ict_be15": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True, "AUTO_BREAKEVEN_R": 1.5,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "final_ict_bos_only": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True, "AUTO_BREAKEVEN_R": 1.5,
        "ENABLE_CONT_INT_SW": False, "ENABLE_CONT_FVG_PB": False,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "final_ict_bos_tp22": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True, "AUTO_BREAKEVEN_R": 1.5,
        "ENABLE_CONT_INT_SW": False, "ENABLE_CONT_FVG_PB": False,
        "TP1_R": 2.2, "TP2_R": 3.5, "MIN_NET_RR": 1.8,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "strict4h_ict_all": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_4H_TREND_STRICT": True,
        "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True, "AUTO_BREAKEVEN_R": 1.5,
        "ENABLE_CONT_INT_SW": False, "ENABLE_CONT_FVG_PB": False,
        "TP1_R": 2.2, "TP2_R": 3.5, "MIN_NET_RR": 1.8,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
    "pure_bos_strict4h": {
        "DEFINITION_PROFILE": "loose", "REQUIRE_4H_TREND_STRICT": True,
        "ENABLE_SWEEP_MSS_REVERSAL": False,
        "REQUIRE_KILLZONE": True, "KILLZONE_PRESET": "ict_ny",
        "ALLOW_MAJOR_REVERSALS": False, "VWAP_HARD_GATE": True, "AUTO_BREAKEVEN_R": 1.5,
        "ENABLE_CONT_INT_SW": False, "ENABLE_CONT_FVG_PB": False,
        "TP1_R": 2.2, "TP2_R": 3.5, "MIN_NET_RR": 1.8,
        "ENFORCE_MIN_SCORE": True, "SIGNAL_SCORE_MIN": 75, "CALENDAR_FILE": _HIST_CAL,
    },
})


def _h4_from_h1(h1):
    buckets, order = {}, []
    for i, t in enumerate(h1["time"]):
        b = t // 14400
        if b not in buckets:
            buckets[b] = {"time": b * 14400, "open": h1["open"][i], "high": h1["high"][i],
                          "low": h1["low"][i], "close": h1["close"][i], "vol": h1["vol"][i]}
            order.append(b)
        else:
            d = buckets[b]
            d["high"] = max(d["high"], h1["high"][i])
            d["low"] = min(d["low"], h1["low"][i])
            d["close"] = h1["close"][i]
            d["vol"] += h1["vol"][i]
    return {k: [buckets[b][k] for b in order] for k in KEYS}


class ReplaySource(LiveWebSource):
    name = "REPLAY (Yahoo GC=F history)"
    diag_disabled = True  # backtest mein diagnostics journal nahi likhna
    is_replay = True

    def basis(self):
        return 0.0, "replay"

    def __init__(self, csv_path=None):
        super().__init__()
        self.cursor = 0
        self.sets = {}
        if csv_path:
            self.name = "REPLAY (Dukascopy XAUUSD spot CSV)"
            m5 = load_dukascopy_csv(csv_path)
            raw = {"M5": m5, "M15": _resample(m5, 15), "H1": _resample(m5, 60), "H4": _resample(m5, 240),
                   "D1": _resample(m5, 1440)}
            for tf, d in raw.items():
                d = dict(d); d["end"] = [t + TFM[tf] * 60 for t in d["time"]]; self.sets[tf] = d
            return
        raw = {
            "M5": self._fetch_yahoo("GC=F", "5m", "1mo"),
            "M15": self._fetch_yahoo("GC=F", "15m", "1mo"),
            "H1": self._fetch_yahoo("GC=F", "1h", "3mo"),
            "D1": self._fetch_yahoo("GC=F", "1d", "6mo"),
        }
        if not all(raw.values()):
            raise RuntimeError("Yahoo history download fail: " + str({k: bool(v) for k, v in raw.items()}))
        raw["H4"] = _h4_from_h1(raw["H1"])
        for tf, d in raw.items():
            d = dict(d)
            d["end"] = [t + TFM[tf] * 60 for t in d["time"]]
            self.sets[tf] = d

    def get_rates(self, tf, n, symbol=None):
        if symbol:  # silver / DXY replay mein nahi
            return None
        ds = self.sets.get(tf)
        if not ds:
            return None
        idx = bisect_right(ds["end"], self.cursor)
        if idx < 30:
            return None
        lo = max(0, idx - n)
        return {k: ds[k][lo:idx] for k in KEYS}

    def get_tick(self):
        ds = self.sets["M5"]
        idx = bisect_right(ds["end"], self.cursor)
        if idx < 1:
            return None
        px = ds["close"][idx - 1]
        sp = modeled_spread_for_ts(ds["time"][idx - 1])
        return {"bid": round(px - sp / 2, 2), "ask": round(px + sp / 2, 2),
                "time": self.cursor, "age_sec": 0, "cost_model": "MODELED"}

    def get_open_positions(self):
        return []

    def find_optional(self, candidates):
        return None


def simulate(m5, i0, side, entry, sl, tp1, tp2, lot, max_bars=288, spread_usd=None, slippage_usd=SLIPPAGE_USD, commission_usd=COMMISSION_USD, latency_bars=0):
    """
    Desk ke rules ke saath paper trade (conservative SL-before-TP, gap handling,
    variable modeled spread, adverse slippage, commission, and latency delay).
    Returns dict (R multiples).
    """
    sgn = 1 if side == "BUY" else -1
    R = abs(entry - sl)
    if R <= 0:
        return None
    i0 = min(len(m5["time"]) - 1, i0 + max(0, int(latency_bars)))
    eff_spread = float(spread_usd) if spread_usd is not None else modeled_spread_for_ts(m5["time"][i0])
    be_r = float(getattr(cfg, "AUTO_BREAKEVEN_R", 1.5)) if getattr(cfg, "AUTO_BREAKEVEN_ENABLED", True) else None
    tr_r = float(getattr(cfg, "TRAILING_TRIGGER_R", 2.0)) if getattr(cfg, "TRAILING_STOP_ENABLED", True) else None
    can_partial = lot >= 0.02 and getattr(cfg, "AUTO_PARTIAL_CLOSE_ENABLED", True)
    part_frac = float(getattr(cfg, "PARTIAL_CLOSE_PCT", 50.0)) / 100.0
    tp1_r = abs(tp1 - entry) / R
    tp2_r = abs(tp2 - entry) / R
    stop_r = 1.0
    state = "SL"
    rem, realized = 1.0, 0.0
    done_be = done_tp1 = done_tr = False
    mae = mfe = 0.0
    total_cost_usd = eff_spread + float(slippage_usd) + float(commission_usd)
    cost = total_cost_usd / R
    n = len(m5["time"])
    last_j = i0
    for j in range(i0, min(n, i0 + max_bars)):
        last_j = j
        op, h, l = m5["open"][j], m5["high"][j], m5["low"][j]
        open_adv_r = ((entry - op) / R) if side == "BUY" else ((op - entry) / R)
        if open_adv_r > stop_r:  # Gap beyond SL fills at worse open price (realistic gap slippage)
            mae = max(mae, open_adv_r)
            realized += rem * (-open_adv_r) - rem * cost
            return {"R": round(realized, 3), "reason": f"{state}_GAP", "mae_r": round(mae, 2), "mfe_r": round(mfe, 2),
                    "bars": j - i0 + 1, "exit_ts": m5["time"][j] + 300, "tp1_hit": done_tp1, "cost_model": "MODELED", "cost_r": round(rem * cost, 3)}
        if side == "BUY":
            fav_r, adv_r = (h - entry) / R, (entry - l) / R
        else:
            fav_r, adv_r = (entry - l) / R, (h - entry) / R
        if adv_r >= stop_r:  # Conservative intrabar ordering: SL checked strictly before TP
            mae = max(mae, min(adv_r, stop_r))
            realized += rem * (-stop_r) - rem * cost
            return {"R": round(realized, 3), "reason": state, "mae_r": round(mae, 2), "mfe_r": round(mfe, 2),
                    "bars": j - i0 + 1, "exit_ts": m5["time"][j] + 300, "tp1_hit": done_tp1, "cost_model": "MODELED", "cost_r": round(rem * cost, 3)}
        mae = max(mae, adv_r)
        mfe = max(mfe, fav_r)
        events = []
        if be_r is not None and not done_be:
            events.append((be_r, "BE"))
        if not done_tp1:
            events.append((tp1_r, "TP1"))
        if tr_r is not None and not done_tr:
            events.append((tr_r, "TRAIL"))
        events.append((tp2_r, "TP2"))
        for thr, ev in sorted(events):
            if fav_r < thr:
                continue
            if ev == "BE":
                done_be = True
                if stop_r > 0:
                    stop_r, state = 0.0, "BE"
            elif ev == "TP1":
                done_tp1 = True
                if can_partial:
                    realized += part_frac * tp1_r - part_frac * cost
                    rem -= part_frac
            elif ev == "TRAIL":
                done_tr = True
                if stop_r > -1.0:
                    stop_r, state = -1.0, "TRAIL"
            elif ev == "TP2":
                realized += rem * tp2_r - rem * cost
                return {"R": round(realized, 3), "reason": "TP2", "mae_r": round(mae, 2), "mfe_r": round(mfe, 2),
                        "bars": j - i0 + 1, "exit_ts": m5["time"][j] + 300, "tp1_hit": True}
    close = m5["close"][last_j]
    realized += rem * ((close - entry) * sgn / R) - rem * cost
    return {"R": round(realized, 3), "reason": "TIMEOUT_MTM", "mae_r": round(mae, 2), "mfe_r": round(mfe, 2),
            "bars": last_j - i0 + 1, "exit_ts": m5["time"][last_j] + 300, "tp1_hit": done_tp1}


def norm_reason(s):
    """Sirf akele numbers (prices, %) ko # banao; '4H', '15m', '1.0x' jaise labels waise hi rahen."""
    import re
    return re.sub(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9.])", "#", s).strip()[:95]


def run_profile(src, name, overrides, start_ts, end_ts, step_sec, log):
    saved = {k: getattr(cfg, k, None) for k in overrides}
    for k, v in overrides.items():
        setattr(cfg, k, v)
    trades, blockers = [], Counter()
    session_blocked = steps = 0
    seen_keys = set()
    busy_until = 0
    m5 = src.sets["M5"]
    try:
        ts = start_ts
        while ts <= end_ts:
            src.cursor = ts
            now = datetime.fromtimestamp(ts, tz=timezone.utc)
            ts += step_sec
            if check_session(now)["blocked"]:
                session_blocked += 1
                continue
            steps += 1
            for side in ("BUY", "SELL"):
                r = coord.audit_trade_setup(src, side, now=now)
                if not r["approved"]:
                    txt = r["decision"].split(": ", 1)[-1]
                    for part in txt.split("; "):
                        blockers[(side, norm_reason(part))] += 1
                    continue
                if now.timestamp() < busy_until or r["key"] in seen_keys:
                    continue
                seen_keys.add(r["key"])
                a3r, a4 = r["agent_3"], r["agent_4"]
                i0 = bisect_left(m5["time"], now.timestamp())  # pehli M5 candle jo cursor ke baad shuru ho
                if i0 >= len(m5["time"]) - 1:
                    continue
                if a4.get("order_type") == "LIMIT":
                    # Pending limit: expiry tak entry touch ho to fill, warna trade nahi
                    exp_ts = now.timestamp() + (a4.get("limit_expiry_min") or 45) * 60
                    fill = None
                    for j in range(i0, len(m5["time"])):
                        if m5["time"][j] > exp_ts:
                            break
                        if (side == "BUY" and m5["low"][j] <= a4["entry"]) or (side == "SELL" and m5["high"][j] >= a4["entry"]):
                            fill = j
                            break
                    if fill is None:
                        blockers[(side, "LIMIT EXPIRED (fill nahi hua)")] += 1
                        seen_keys.add(r["key"])
                        continue
                    i0 = fill
                res = simulate(m5, i0, side, a4["entry"], a4["sl"], a4["tp1"], a4["tp2"], a4["lot"])
                if not res:
                    continue
                busy_until = res["exit_ts"]
                trend = a3r["trend_4h"]
                bypass = (side == "BUY" and trend == "BEAR") or (side == "SELL" and trend == "BULL")
                tag = a3r.get("major_liquidity") or ""
                sw_dt = datetime.fromtimestamp(a3r["sweep_bar_time"], tz=timezone.utc) if a3r.get("sweep_bar_time") else None
                tag_spurious = bool(tag.startswith("Asian") and sw_dt and
                                    not (sw_dt.date() == now.date() and sw_dt.hour >= 6))
                atr = a3r["atr_1h"] or 1.0
                mss_lvl = a3r.get("mss_level")
                ict_r = r.get("ict_strategy") or {}
                liq_r = r.get("liquidity_audit") or {}
                pkt_str = (now + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")
                exit_str = datetime.fromtimestamp(res["exit_ts"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
                fvg_z = f"{a3r.get('fvg_bottom')}-{a3r.get('fvg_top')}" if a3r.get("fvg_found") else ""
                ob_z = f"{a3r.get('ob_bottom')}-{a3r.get('ob_top')}" if a3r.get("ob_found") else ""
                trades.append({
                    "profile": name, "ts_utc": now.strftime("%Y-%m-%d %H:%M"), "ts_pkt": pkt_str, "exit_utc": exit_str,
                    "side": side, "grade": r["grade"], "plan": a4.get("plan_type"),
                    "session": r["agent_1"]["session"]["name"], "setup_type": a3r.get("setup_type"),
                    "trend_4h": trend, "trend_bypassed": bypass, "major_tag": tag, "tag_spurious": tag_spurious,
                    "range_pos": a3r["range_pos_1h_pct"], "entry": a4["entry"], "sl": a4["sl"], "tp1": a4["tp1"],
                    "tp2": a4["tp2"], "sl_dist": a4["sl_distance"], "atr_1h": round(atr, 2),
                    "sl_in_atr": round(a4["sl_distance"] / atr, 2), "risk_usd": a4["risk_usd"],
                    "allowed_usd": a4["allowed_risk_usd"], "over_budget": a4["risk_usd"] > a4["allowed_risk_usd"] + 1e-9,
                    "net_rr": a4["net_rr_tp1"], "lot": a4["lot"],
                    "entry_vs_mss_atr": round(abs(a4["entry"] - mss_lvl) / atr, 2) if mss_lvl else None,
                    "rvol": a3r["rvol_15m"], "fvg_fresh": a3r.get("fvg_fresh"), "fvg_zone": fvg_z, "ob_zone": ob_z,
                    "vwap_15m": a3r.get("vwap_15m"), "rn": bool(a3r.get("round_number", {}).get("rn_found")),
                    "d1_bias": (a3r.get("daily_bias") or {}).get("daily_bias"),
                    "ict_score": ict_r.get("score"), "primary_strategy": ict_r.get("primary_strategy"),
                    "strategy_tags": ",".join(ict_r.get("strategy_tags") or []),
                    "adx_1h": a3r.get("adx_1h"), "disp_atr": a3r.get("disp_atr"),
                    "tp1_hit": bool(res.get("tp1_hit")), "R": res["R"], "reason": res["reason"],
                    "mae_r": res["mae_r"], "mfe_r": res["mfe_r"],
                    "bars_m5": res["bars"], "pnl_usd": round(res["R"] * a4["risk_usd"], 2),
                    "sweep_reason": a3r.get("sweep_reason"), "mss_reason": a3r.get("mss_reason"),
                    "runway_desc": f"{liq_r.get('liquidity_status')} ({liq_r.get('runway_r')}R @ {liq_r.get('nearest_target_px')})",
                    "ict_reason": ict_r.get("reason"), "decision": r.get("decision"),
                })
            if steps % 200 == 0:
                log(f"  [{name}] step {steps} ... trades so far {len(trades)}")
    finally:
        for k, v in saved.items():
            setattr(cfg, k, v)
    return trades, blockers, steps, session_blocked


def stats(rows):
    n = len(rows)
    if not n:
        return {"n": 0}
    rs = [r["R"] for r in rows]
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x < 0]
    eq, peak, mdd = 0.0, 0.0, 0.0
    for x in rs:
        eq += x
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    mean_r = sum(rs) / n
    var_r = sum((x - mean_r) ** 2 for x in rs) / max(1, n - 1) if n > 1 else 0.0
    std_r = var_r ** 0.5
    return {
        "n": n, "win_rate_pct": round(100 * len(wins) / n, 1), "avg_R": round(mean_r, 3),
        "total_R": round(sum(rs), 2), "total_usd": round(sum(r["pnl_usd"] for r in rows), 2),
        "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses else None,
        "max_dd_R": round(mdd, 2),
        "trade_sharpe": round(mean_r / std_r, 2) if std_r > 1e-9 else None,
        "sl_hits": sum(1 for r in rows if r["reason"] == "SL"),
        "be_exits": sum(1 for r in rows if r["reason"] == "BE"),
        "trail_exits": sum(1 for r in rows if r["reason"] == "TRAIL"),
        "tp1_hits": sum(1 for r in rows if r.get("tp1_hit")),
        "tp2_hits": sum(1 for r in rows if r["reason"] == "TP2"),
        "timeouts": sum(1 for r in rows if r["reason"] == "TIMEOUT_MTM"),
    }


def group_stats(rows, keyfn):
    g = defaultdict(list)
    for r in rows:
        g[keyfn(r)].append(r)
    return {str(k): stats(v) for k, v in sorted(g.items(), key=lambda kv: str(kv[0]))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=15)
    ap.add_argument("--profiles", default="session_aware,old_loosened,baseline")
    ap.add_argument("--ablation", action="store_true", help="Run modular filter ablation matrix")
    ap.add_argument("--walk-forward", action="store_true", help="Report 70%% In-Sample / 30%% Out-Of-Sample split")
    ap.add_argument("--step-min", type=int, default=15)
    ap.add_argument("--csv", default=None, help="Dukascopy M5 CSV (download_dukascopy.sh)")
    ap.add_argument("--from-date", default=None, help="YYYY-MM-DD (UTC) window start")
    ap.add_argument("--to-date", default=None, help="YYYY-MM-DD (UTC) window end")
    ap.add_argument("--balance", type=float, default=None, help="Paper balance override (USD)")
    ap.add_argument("--out-dir", default=os.path.join(HERE, "replay_output"))
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    if args.ablation:
        args.profiles = ",".join(ABLATION_PROFILES.keys())

    def log(s):
        print(s, file=sys.stderr, flush=True)

    coord.JOURNAL = os.path.join(tempfile.mkdtemp(), "none.csv")  # asli journal ko na chhuein
    log("Downloading history ...")
    src = ReplaySource(args.csv)
    if args.balance:
        os.environ["ACCOUNT_BALANCE"] = str(args.balance)
    # Judas ab khud bar time use karta hai (agent_3), monkeypatch ki zaroorat nahi
    m15 = src.sets["M15"]
    first_ok = m15["end"][300]
    last_ts = m15["end"][-1]
    start_ts = max(first_ok, last_ts - args.days * 86400)
    if args.from_date:
        start_ts = max(first_ok, int(datetime.fromisoformat(args.from_date).replace(tzinfo=timezone.utc).timestamp()))
    if args.to_date:
        last_ts = min(last_ts, int(datetime.fromisoformat(args.to_date).replace(tzinfo=timezone.utc).timestamp()))
    start_ts = start_ts // 900 * 900
    log(f"Replay window: {datetime.fromtimestamp(start_ts, tz=timezone.utc)} -> "
        f"{datetime.fromtimestamp(last_ts, tz=timezone.utc)} UTC")

    summary = {"window_utc": [datetime.fromtimestamp(start_ts, tz=timezone.utc).isoformat(),
                              datetime.fromtimestamp(last_ts, tz=timezone.utc).isoformat()], "profiles": {}}
    for name in [p.strip() for p in args.profiles.split(",") if p.strip()]:
        log(f"Running profile: {name}")
        trades, blockers, steps, sblocked = run_profile(src, name, PROFILES[name], start_ts, last_ts,
                                                        args.step_min * 60, log)
        if trades:
            with open(os.path.join(args.out_dir, f"trades_{name}.csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(trades[0].keys()))
                w.writeheader()
                w.writerows(trades)
        top = [{"side": s, "reason": rsn, "count": c} for (s, rsn), c in blockers.most_common(14)]
        wf_payload = None
        if args.walk_forward:
            split_ts = int(start_ts + 0.7 * (last_ts - start_ts))
            split_iso = datetime.fromtimestamp(split_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
            is_trades = [r for r in trades if r["ts_utc"] < split_iso]
            oos_trades = [r for r in trades if r["ts_utc"] >= split_iso]
            wf_payload = {"split_utc": split_iso, "in_sample": stats(is_trades), "out_of_sample": stats(oos_trades)}
        summary["profiles"][name] = {
            "steps_evaluated": steps, "steps_session_blocked": sblocked,
            "overall": stats(trades),
            "walk_forward": wf_payload,
            "by_side": group_stats(trades, lambda r: r["side"]),
            "by_grade": group_stats(trades, lambda r: r["grade"]),
            "by_plan": group_stats(trades, lambda r: r["plan"]),
            "by_session": group_stats(trades, lambda r: r["session"]),
            "by_hour_utc": group_stats(trades, lambda r: r["ts_utc"][11:13]),
            "by_trend_bypassed": group_stats(trades, lambda r: r["trend_bypassed"]),
            "by_tag_spurious": group_stats(trades, lambda r: r["tag_spurious"] if r["major_tag"] else "no_tag"),
            "by_over_budget": group_stats(trades, lambda r: r["over_budget"]),
            "by_d1_bias_agrees": group_stats(trades, lambda r: (r["d1_bias"] == ("BULL" if r["side"] == "BUY" else "BEAR"))),
            "by_sl_in_atr": group_stats(trades, lambda r: "<=1.0" if r["sl_in_atr"] <= 1.0 else ("<=1.5" if r["sl_in_atr"] <= 1.5 else ">1.5")),
            "losers_that_reached_1R_first": sum(1 for r in trades if r["R"] < 0 and r["mfe_r"] >= 1.0),
            "losers_total": sum(1 for r in trades if r["R"] < 0),
            "winners_with_mae_over_0.7R": sum(1 for r in trades if r["R"] > 0 and r["mae_r"] >= 0.7),
            "winners_total": sum(1 for r in trades if r["R"] > 0),
            "top_blockers": top,
        }
    with open(os.path.join(args.out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, default=str)
    print(json.dumps({k: {"overall": v["overall"], "steps": v["steps_evaluated"]} for k, v in summary["profiles"].items()},
                     indent=2, default=str))
    print("Saved:", os.path.join(args.out_dir, "summary.json"))


if __name__ == "__main__":
    main()
