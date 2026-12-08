"""
Unified Causal Quantitative Research Kernel (`ai_lab/final_quant_core.py`).
Provides single-source-of-truth loading, strictly non-overlapping chronological splits,
11 strategy family detectors, conservative causal execution (SINGLE vs PARTIAL_BE),
6 entry methodologies, detailed SL failure forensics, Wilson/Bootstrap CIs, and Monte Carlo DD.
"""
from __future__ import annotations

import csv
import math
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from metrics_engine import compute_track_metrics
from paths import CSV_18M, CSV_40D, CSV_BIQUOTE_M1, GOLD_FIX_DIR, ensure_ai_lab_dirs
from research_10_signals_daily import (
    _atr_array,
    _ema_array,
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    load_m5_csv,
)
from research_10_signals_v3 import inspect_m1_archive
from research_v2_structural_deep import _build_cache, _load_biquote_tf, detect_v2_structural_candidate

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap  # noqa: E402


SPLITS = [
    ("IS_TRAIN", "2025-05-01", "2026-02-05"),
    ("OOS_WALK_1", "2026-02-06", "2026-08-01"),
    ("OOS_WALK_2", "2026-08-02", "2026-11-15"),
    ("FROZEN_UNSEEN", "2026-11-16", "2026-12-01"),
]

FINAL_RESULTS_DIR = Path(__file__).resolve().parent / "final_results"
FINAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class ExecutionPolicy:
    """Shared execution & risk policy enforced identically in backtest and live ShadowPaperEngine."""

    tp_mode: str = "PROD_FORWARD_50_15R"  # SINGLE_TP2 | PROD_FORWARD_50_15R | PARTIAL_BE_V4
    max_pending_or_active: int = 1
    limit_expiry_bars: int = 4
    cooldown_bars: int = 2
    slippage_per_side_usd: float = 0.15
    commission_usd: float = 0.07
    active_spread_usd: float = 0.30
    offhours_spread_usd: float = 0.60
    pre_entry_sl_invalidation: bool = True
    max_hold_bars: int = 72
    tp1_r: float = 1.5
    tp1_pct: float = 0.50
    tp2_r: float = 2.5
    be_trigger_r: float = 1.0
    be_offset_usd: float = 0.0

    @property
    def extra_friction_usd(self) -> float:
        return round(2.0 * self.slippage_per_side_usd + self.commission_usd, 4)

    def to_dict(self) -> dict:
        return {
            "tp_mode": self.tp_mode,
            "max_pending_or_active": self.max_pending_or_active,
            "limit_expiry_bars": self.limit_expiry_bars,
            "cooldown_bars": self.cooldown_bars,
            "slippage_per_side_usd": self.slippage_per_side_usd,
            "commission_usd": self.commission_usd,
            "active_spread_usd": self.active_spread_usd,
            "offhours_spread_usd": self.offhours_spread_usd,
            "pre_entry_sl_invalidation": self.pre_entry_sl_invalidation,
            "max_hold_bars": self.max_hold_bars,
            "tp1_r": self.tp1_r,
            "tp1_pct": self.tp1_pct,
            "tp2_r": self.tp2_r,
            "be_trigger_r": self.be_trigger_r,
            "be_offset_usd": self.be_offset_usd,
        }


def policy_for_mode(tp_mode: str = "PROD_FORWARD_50_15R") -> ExecutionPolicy:
    m = str(tp_mode or "PROD_FORWARD_50_15R").strip().upper()
    if m == "SINGLE_TP2":
        return ExecutionPolicy(
            tp_mode="SINGLE_TP2",
            tp1_r=2.5,
            tp1_pct=0.0,
            tp2_r=2.5,
            be_trigger_r=999.0,
            be_offset_usd=0.0,
        )
    if m == "PARTIAL_BE_V4":
        return ExecutionPolicy(
            tp_mode="PARTIAL_BE_V4",
            tp1_r=1.0,
            tp1_pct=0.55,
            tp2_r=2.2,
            be_trigger_r=0.9,
            be_offset_usd=0.30,
        )
    return ExecutionPolicy(
        tp_mode="PROD_FORWARD_50_15R",
        tp1_r=1.5,
        tp1_pct=0.50,
        tp2_r=2.5,
        be_trigger_r=1.0,
        be_offset_usd=0.0,
    )


def _rsi_array(closes: list[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    gains, losses = [], []
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(0.0, d))
        losses.append(max(0.0, -d))
    ag = sum(gains) / period
    al = sum(losses) / period
    out[period] = 100.0 if al <= 1e-12 else 100.0 - (100.0 / (1.0 + ag / al))
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(0.0, d)) / period
        al = (al * (period - 1) + max(0.0, -d)) / period
        out[i] = 100.0 if al <= 1e-12 else 100.0 - (100.0 / (1.0 + ag / al))
    return out


def _merge_historical_m5() -> dict:
    """Merge 18M archive (..2026-11-15) + strictly non-overlapping 40D tail (>=2026-11-16)."""
    m18 = load_m5_csv(str(CSV_18M))
    m40 = load_m5_csv(str(CSV_40D))
    cutoff = int(datetime(2026, 11, 16, 0, 0, tzinfo=timezone.utc).timestamp())
    by_ts = {}
    for k in range(len(m18["time"])):
        ts = int(m18["time"][k])
        if ts < cutoff:
            by_ts[ts] = (m18["open"][k], m18["high"][k], m18["low"][k], m18["close"][k], m18["vol"][k])
    for k in range(len(m40["time"])):
        ts = int(m40["time"][k])
        if ts >= cutoff:
            by_ts[ts] = (m40["open"][k], m40["high"][k], m40["low"][k], m40["close"][k], m40["vol"][k])
    keys = sorted(by_ts)
    return {
        "time": keys,
        "open": [by_ts[t][0] for t in keys],
        "high": [by_ts[t][1] for t in keys],
        "low": [by_ts[t][2] for t in keys],
        "close": [by_ts[t][3] for t in keys],
        "vol": [by_ts[t][4] for t in keys],
    }


def _enrich_cache(m5: dict, cache: tuple) -> dict:
    m15, m5_to_m15, h1, m5_to_h1, h4, m5_to_h4, h1_tr_arr, h1_atr_arr, h1_adx_arr, h4_tr_arr = cache
    n = len(m5["close"])
    e20 = _ema_array(m5["close"], 20)
    e50 = _ema_array(m5["close"], 50)
    atr5 = _atr_array(m5["high"], m5["low"], m5["close"], 14)
    rsi5 = _rsi_array(m5["close"], 14)

    asian_hi_so_far = [None] * n
    asian_lo_so_far = [None] * n
    cur_asian_day = None
    cur_ahi = None
    cur_alo = None
    date_strs = []
    hours = []
    for i, ts in enumerate(m5["time"]):
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        d = dt.date().isoformat()
        date_strs.append(d)
        hours.append(dt.hour)
        if d != cur_asian_day:
            cur_asian_day = d
            cur_ahi = None
            cur_alo = None
        if 0 <= dt.hour <= 6:
            hi_i = float(m5["high"][i])
            lo_i = float(m5["low"][i])
            cur_ahi = hi_i if cur_ahi is None else max(cur_ahi, hi_i)
            cur_alo = lo_i if cur_alo is None else min(cur_alo, lo_i)
        asian_hi_so_far[i] = cur_ahi
        asian_lo_so_far[i] = cur_alo

    # Precompute causal H1 flip age (bars since H1 trend changed)
    h1_flip_age = [999] * len(h1_tr_arr)
    last_flip = -999
    prev_t = "NEUTRAL"
    for k, tr in enumerate(h1_tr_arr):
        if tr in ("BULL", "BEAR") and tr != prev_t:
            last_flip = k
            prev_t = tr
        if last_flip >= 0:
            h1_flip_age[k] = k - last_flip

    # Precompute causal rolling 24-bar mean ATR5
    atr5_ma24 = [None] * n
    run_s = 0.0
    valid_q = []
    for i in range(n):
        a = atr5[i]
        if a is not None:
            valid_q.append(a)
            run_s += a
            if len(valid_q) > 24:
                run_s -= valid_q.pop(0)
            if len(valid_q) == 24:
                atr5_ma24[i] = run_s / 24.0

    return {
        "m15": m15,
        "m5_to_m15": m5_to_m15,
        "h1": h1,
        "m5_to_h1": m5_to_h1,
        "h4": h4,
        "m5_to_h4": m5_to_h4,
        "h1_tr": h1_tr_arr,
        "h1_atr": h1_atr_arr,
        "h1_adx": h1_adx_arr,
        "h1_flip_age": h1_flip_age,
        "h4_tr": h4_tr_arr,
        "e20": e20,
        "e50": e50,
        "atr5": atr5,
        "atr5_ma24": atr5_ma24,
        "rsi5": rsi5,
        "asian_hi_so_far": asian_hi_so_far,
        "asian_lo_so_far": asian_lo_so_far,
        "dates": date_strs,
        "hours": hours,
    }


_DATASET_BUNDLE = None


def get_dataset_bundle() -> dict:
    global _DATASET_BUNDLE
    if _DATASET_BUNDLE is not None:
        return _DATASET_BUNDLE
    m5_hist = _merge_historical_m5()
    ctx_hist = _enrich_cache(m5_hist, _build_cache(m5_hist))
    m5_bq = _load_biquote_tf("xauusd_m5.csv")
    h1_bq = _load_biquote_tf("xauusd_h1.csv")
    ctx_bq = _enrich_cache(m5_bq, _build_cache(m5_bq, external_h1=h1_bq))
    _DATASET_BUNDLE = {
        "m5_hist": m5_hist,
        "ctx_hist": ctx_hist,
        "m5_bq": m5_bq,
        "ctx_bq": ctx_bq,
        "m1_info": inspect_m1_archive(),
    }
    return _DATASET_BUNDLE


def bar_features(m5: dict, ctx: dict, i: int) -> dict | None:
    c_h1 = ctx["m5_to_h1"][i]
    c_m15 = ctx["m5_to_m15"][i]
    c_h4 = ctx["m5_to_h4"][i]
    min_h1 = 50 if len(ctx["h1"]["close"]) < 70 else 55
    if i < 25 or c_h1 < min_h1 or c_m15 < 21:
        return None
    atr5 = ctx["atr5"][i]
    e20 = ctx["e20"][i]
    rsi5 = ctx["rsi5"][i]
    if atr5 is None or e20 is None or rsi5 is None or atr5 <= 0:
        return None

    m15 = ctx["m15"]
    v_cur = m15["vol"][c_m15 - 1]
    v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
    v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
    rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

    h1_tr = ctx["h1_tr"][c_h1 - 1] or "NEUTRAL"
    atr_1h = float(ctx["h1_atr"][c_h1 - 1] or 15.0)
    adx_1h = float(ctx["h1_adx"][c_h1 - 1] or 22.0)
    h4_tr = ctx["h4_tr"][c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"
    h1_flip_age = int(ctx["h1_flip_age"][c_h1 - 1])

    o, h, l, c = m5["open"][i], m5["high"][i], m5["low"][i], m5["close"][i]
    rng = max(1e-6, h - l)
    body = abs(c - o)
    eff = body / rng
    hr = ctx["hours"][i]
    sess = "OVERLAP" if 13 <= hr <= 16 else ("LONDON" if 7 <= hr <= 12 else ("NY_LATE" if 17 <= hr <= 20 else "ASIA"))
    regime = "RANGE" if adx_1h < 20.0 else ("CHOP" if adx_1h < 25.0 else "TREND")
    return {
        "i": i,
        "ts": int(m5["time"][i]),
        "date": ctx["dates"][i],
        "hour": hr,
        "session": sess,
        "regime": regime,
        "o": o,
        "h": h,
        "l": l,
        "c": c,
        "rng": rng,
        "body": body,
        "eff": eff,
        "atr5": float(atr5),
        "atr5_ma24": float(ctx["atr5_ma24"][i] or atr5),
        "e20": float(e20),
        "e50": float(ctx["e50"][i] or e20),
        "rsi5": float(rsi5),
        "rvol15": float(rvol15),
        "h1_tr": h1_tr,
        "h4_tr": h4_tr,
        "atr_1h": atr_1h,
        "adx_1h": adx_1h,
        "h1_flip_age": h1_flip_age,
        "asian_hi": ctx["asian_hi_so_far"][i] if "asian_hi_so_far" in ctx else None,
        "asian_lo": ctx["asian_lo_so_far"][i] if "asian_lo_so_far" in ctx else None,
    }


def simulate_trade(
    m5: dict,
    ctx: dict,
    trig_idx: int,
    feat: dict,
    cand: dict,
    *,
    cost_mult: float = 1.0,
    tp_mode: str = "SINGLE",
    tp_r_override: float | None = None,
    tp1_r: float = 1.0,
    tp1_pct: float = 0.55,
    tp2_r: float = 2.5,
    be_trigger_r: float = 0.9,
    be_offset_usd: float = 0.30,
    slip_buffer_entry: float = 0.0,
    extra_delay_bars: int = 0,
    max_hold_bars: int = 72,
    counterfactual_if_unfilled: bool = False,
    split_end_idx: int | None = None,
    use_bid_ask_parity: bool = False,
    pre_entry_sl_invalidation: bool = False,
    policy: ExecutionPolicy | None = None,
    signal_key: str | None = None,
) -> dict:
    """
    Strictly causal bar-by-bar execution simulator.
    - Respects `split_end_idx` (no trade ever inspects bars past its split boundary).
    - When `policy` or `use_bid_ask_parity=True` is set:
        * Constructs Bid/Ask bars (`ask = bid + session_spread`) from BID-only CSVs,
        * Checks pre-entry SL invalidation FIRST on pending bars,
        * Enters BUY on Ask / exits BUY on Bid; enters SELL on Bid / exits SELL on Ask,
        * Deducts ONLY slippage + commission (`$0.37 * cost_mult`) so spread is NEVER double-counted.
    - Enforces SL BEFORE TP on every intrabar conflict; BE activates strictly starting bar k+1.
    """
    if policy is not None:
        use_bid_ask_parity = True
        pre_entry_sl_invalidation = bool(policy.pre_entry_sl_invalidation)
        max_hold_bars = int(policy.max_hold_bars)
        tp1_r = float(policy.tp1_r)
        tp1_pct = float(policy.tp1_pct)
        tp2_r = float(policy.tp2_r)
        be_trigger_r = float(policy.be_trigger_r)
        be_offset_usd = float(policy.be_offset_usd)
        tp_mode = "SINGLE" if policy.tp_mode == "SINGLE_TP2" else "PARTIAL_BE"

    n = len(m5["close"])
    end_bound = min(n - 1, int(split_end_idx)) if split_end_idx is not None else (n - 1)
    side = cand["side"]
    entry = float(cand["entry"])
    sl = float(cand["sl"])
    ot = cand.get("ot", "LIMIT")
    lb = int(cand.get("lb", policy.limit_expiry_bars if policy else 4))
    start_bar = trig_idx + 1 + max(0, int(extra_delay_bars))

    base_risk = abs(entry - sl)
    tp_price = float(cand["tp"])
    if tp_r_override is not None:
        tp_price = round(entry + tp_r_override * base_risk, 2) if side == "BUY" else round(entry - tp_r_override * base_risk, 2)

    if start_bar > end_bound or base_risk < 1.50:
        return {
            "filled": False,
            "expired": True,
            "invalidated": False,
            "reason": "BAD_BOUNDS",
            "released_idx": min(trig_idx, end_bound),
            "missed_winner": False,
            "signal_key": signal_key,
        }

    act_spr = policy.active_spread_usd if policy else 0.30
    off_spr = policy.offhours_spread_usd if policy else 0.60

    def _bar_spread(bar_k: int) -> float:
        hr_k = ctx["hours"][bar_k]
        return act_spr if 7 <= hr_k <= 20 else off_spr

    fill_idx = None
    fill_spr = _bar_spread(start_bar)
    act_entry = entry
    pend_end = min(end_bound + 1, start_bar + max(1, lb))

    if ot in ("LIMIT", "STOP"):
        for k in range(start_bar, pend_end):
            b_spr = _bar_spread(k)
            bid_o = float(m5["open"][k])
            bid_h = float(m5["high"][k])
            bid_l = float(m5["low"][k])
            ask_o = bid_o + b_spr
            ask_h = bid_h + b_spr
            ask_l = bid_l + b_spr

            if use_bid_ask_parity and pre_entry_sl_invalidation:
                inv = (side == "BUY" and bid_l <= sl) or (side == "SELL" and ask_h >= sl)
                if inv:
                    return {
                        "filled": False,
                        "expired": False,
                        "invalidated": True,
                        "reason": "PRE_ENTRY_SL_INVALIDATED",
                        "released_idx": k,
                        "missed_winner": False,
                        "signal_key": signal_key,
                        "strategy_id": cand.get("strategy_id"),
                        "side": side,
                        "date": feat["date"],
                        "session": feat["session"],
                        "trigger_idx": trig_idx,
                        "ts": feat["ts"],
                        "created_utc": datetime.fromtimestamp(feat["ts"], tz=timezone.utc).isoformat(),
                    }

            if ot == "LIMIT":
                if use_bid_ask_parity:
                    if side == "BUY" and ask_l <= entry:
                        fill_idx = k
                        fill_spr = b_spr
                        act_entry = min(entry, ask_o) if ask_o <= entry else entry
                        break
                    if side == "SELL" and bid_h >= entry:
                        fill_idx = k
                        fill_spr = b_spr
                        act_entry = max(entry, bid_o) if bid_o >= entry else entry
                        break
                else:
                    if bid_l <= entry <= bid_h:
                        fill_idx = k
                        fill_spr = b_spr
                        break
            else:  # STOP
                if use_bid_ask_parity:
                    if side == "BUY" and ask_h >= entry:
                        fill_idx = k
                        fill_spr = b_spr
                        act_entry = max(entry, ask_o)
                        break
                    if side == "SELL" and bid_l <= entry:
                        fill_idx = k
                        fill_spr = b_spr
                        act_entry = min(entry, bid_o)
                        break
                else:
                    if side == "BUY" and bid_h >= entry:
                        fill_idx = k
                        act_entry = max(entry, bid_o)
                        break
                    if side == "SELL" and bid_l <= entry:
                        fill_idx = k
                        act_entry = min(entry, bid_o)
                        break
    else:
        fill_idx = start_bar
        fill_spr = _bar_spread(start_bar)
        act_entry = float(m5["open"][start_bar]) + (fill_spr if (use_bid_ask_parity and side == "BUY") else 0.0)

    if fill_idx is None:
        last_pend = max(start_bar, pend_end - 1)
        missed_win = False
        if counterfactual_if_unfilled:
            risk_cf = abs(entry - sl)
            tp_cf = entry + (1.5 * risk_cf if side == "BUY" else -1.5 * risk_cf)
            cf_end = min(end_bound + 1, start_bar + 48)
            for k in range(start_bar, cf_end):
                b_spr = _bar_spread(k)
                lo_k = float(m5["low"][k])
                hi_k = float(m5["high"][k]) + (b_spr if (use_bid_ask_parity and side == "SELL") else 0.0)
                hi_tp = float(m5["high"][k])
                lo_tp = float(m5["low"][k]) + (b_spr if (use_bid_ask_parity and side == "SELL") else 0.0)
                if side == "BUY":
                    if lo_k <= sl:
                        break
                    if hi_tp >= tp_cf:
                        missed_win = True
                        break
                else:
                    if hi_k >= sl:
                        break
                    if lo_tp <= tp_cf:
                        missed_win = True
                        break
        return {
            "filled": False,
            "expired": True,
            "invalidated": False,
            "reason": "LIMIT_EXPIRED",
            "released_idx": last_pend,
            "missed_winner": missed_win,
            "signal_key": signal_key,
            "strategy_id": cand.get("strategy_id"),
            "side": side,
            "date": feat["date"],
            "session": feat["session"],
            "trigger_idx": trig_idx,
            "ts": feat["ts"],
            "created_utc": datetime.fromtimestamp(feat["ts"], tz=timezone.utc).isoformat(),
        }

    act_entry = round(act_entry + (slip_buffer_entry if side == "BUY" else -slip_buffer_entry), 2)
    risk = abs(act_entry - sl)
    if risk < 1.50 or (side == "BUY" and act_entry <= sl) or (side == "SELL" and act_entry >= sl):
        return {
            "filled": False,
            "expired": True,
            "invalidated": False,
            "reason": "INVALID_RISK_AT_FILL",
            "released_idx": fill_idx,
            "missed_winner": False,
            "signal_key": signal_key,
        }

    if tp_mode == "SINGLE":
        if policy is not None:
            target_tp = round(act_entry + tp2_r * risk, 2) if side == "BUY" else round(act_entry - tp2_r * risk, 2)
        else:
            target_tp = tp_price if ot == "LIMIT" and slip_buffer_entry == 0.0 else (
                round(act_entry + ((tp_r_override or abs(tp_price - entry) / base_risk) * risk), 2)
                if side == "BUY"
                else round(act_entry - ((tp_r_override or abs(entry - tp_price) / base_risk) * risk), 2)
            )
    else:
        target_tp = round(act_entry + tp2_r * risk, 2) if side == "BUY" else round(act_entry - tp2_r * risk, 2)

    slip_usd = (2.0 * (policy.slippage_per_side_usd if policy else 0.15)) * float(cost_mult)
    comm_usd = (policy.commission_usd if policy else 0.07) * float(cost_mult)
    if use_bid_ask_parity:
        # Spread already captured in Bid/Ask entry and exit prices; never subtract twice!
        cost_usd = slip_usd + comm_usd
    else:
        fill_hr = ctx["hours"][fill_idx]
        base_cost = (0.30 if 7 <= fill_hr <= 20 else 0.60) + 0.37
        cost_usd = base_cost * float(cost_mult)
    cost_r = cost_usd / risk

    max_hold = min(end_bound + 1, fill_idx + max_hold_bars)
    active_sl = sl
    be_price = round(act_entry + be_offset_usd, 2) if side == "BUY" else round(act_entry - be_offset_usd, 2)
    be_active = False
    tp1_done = False
    tp1_px = round(act_entry + tp1_r * risk, 2) if side == "BUY" else round(act_entry - tp1_r * risk, 2)
    realized_raw_r = 0.0
    rem_weight = 1.0
    exit_idx = max_hold - 1
    status = "EXPIRED_CLOSED"
    mfe = 0.0
    mae = 0.0

    for k in range(fill_idx, max_hold):
        if use_bid_ask_parity:
            b_spr_k = _bar_spread(k)
            if side == "BUY":
                lo, hi = float(m5["low"][k]), float(m5["high"][k])
            else:
                lo, hi = float(m5["low"][k]) + b_spr_k, float(m5["high"][k]) + b_spr_k
        else:
            lo, hi = float(m5["low"][k]), float(m5["high"][k])

        fav = ((hi - act_entry) / risk) if side == "BUY" else ((act_entry - lo) / risk)
        adv = ((act_entry - lo) / risk) if side == "BUY" else ((hi - act_entry) / risk)
        if fav > mfe:
            mfe = fav
        if adv > mae:
            mae = adv

        # Step 1: Strictly check current active SL FIRST (conservative intrabar order)
        sl_hit = (lo <= active_sl) if side == "BUY" else (hi >= active_sl)
        if sl_hit:
            sl_r = ((active_sl - act_entry) / risk) if side == "BUY" else ((act_entry - active_sl) / risk)
            realized_raw_r += rem_weight * sl_r
            exit_idx = k
            if tp1_done and realized_raw_r > 0:
                status = "TP_HIT"
            elif be_active:
                status = "BE_HIT"
            else:
                status = "SL_HIT"
            rem_weight = 0.0
            break

        # Step 2: Partial TP1 check
        if tp_mode == "PARTIAL_BE" and tp1_pct > 0.0 and not tp1_done:
            hit_tp1 = (hi >= tp1_px) if side == "BUY" else (lo <= tp1_px)
            if hit_tp1:
                realized_raw_r += tp1_pct * tp1_r
                rem_weight -= tp1_pct
                tp1_done = True
                active_sl = be_price
                be_active = True

        # Step 3: Full / final TP check (cannot happen on same bar if SL already hit)
        hit_tp = (hi >= target_tp) if side == "BUY" else (lo <= target_tp)
        if hit_tp and rem_weight > 0:
            tp_r_act = ((target_tp - act_entry) / risk) if side == "BUY" else ((act_entry - target_tp) / risk)
            realized_raw_r += rem_weight * tp_r_act
            exit_idx = k
            status = "TP_HIT"
            rem_weight = 0.0
            break

        # Step 4: Causal BE trigger at bar close -> activates from k+1 onward
        if tp_mode == "PARTIAL_BE" and not be_active and be_trigger_r < 900.0 and fav >= be_trigger_r:
            active_sl = be_price
            be_active = True

    if rem_weight > 0.0:
        exit_spr = _bar_spread(max_hold - 1) if use_bid_ask_parity else 0.0
        exit_c = float(m5["close"][max_hold - 1]) + (exit_spr if (use_bid_ask_parity and side == "SELL") else 0.0)
        tail_r = ((exit_c - act_entry) / risk) if side == "BUY" else ((act_entry - exit_c) / risk)
        realized_raw_r += rem_weight * tail_r
        exit_idx = max_hold - 1
        status = "EXPIRED_CLOSED"

    net_r = round(realized_raw_r - cost_r, 4)

    # Diagnostic failure attributes
    look_sw = m5["high"][max(0, trig_idx - 20) : trig_idx] if side == "BUY" else m5["low"][max(0, trig_idx - 20) : trig_idx]
    opp_dist_r = 9.9
    if look_sw:
        opp_px = max(look_sw) if side == "BUY" else min(look_sw)
        if (side == "BUY" and opp_px > act_entry) or (side == "SELL" and opp_px < act_entry):
            opp_dist_r = round(abs(opp_px - act_entry) / risk, 2)

    ema_dist_atr = ((feat["c"] - feat["e20"]) / feat["atr5"]) if side == "BUY" else ((feat["e20"] - feat["c"]) / feat["atr5"])
    nb_rev = False
    if fill_idx < end_bound:
        nb_rev = (m5["close"][fill_idx] < m5["open"][fill_idx]) if side == "BUY" else (m5["close"][fill_idx] > m5["open"][fill_idx])

    # Premature entry diagnostic: SL hit, yet price later reaches >= +1.5R in intended direction within 12 bars inside split
    premature_entry = False
    if status == "SL_HIT":
        for kp in range(exit_idx + 1, min(end_bound + 1, exit_idx + 13)):
            if use_bid_ask_parity:
                spr_kp = _bar_spread(kp)
                fav_p = ((float(m5["high"][kp]) - act_entry) / risk) if side == "BUY" else ((act_entry - (float(m5["low"][kp]) + spr_kp)) / risk)
            else:
                fav_p = ((float(m5["high"][kp]) - act_entry) / risk) if side == "BUY" else ((act_entry - float(m5["low"][kp])) / risk)
            if fav_p >= 1.5:
                premature_entry = True
                break

    h4_aligned = (feat["h4_tr"] == "BULL" and side == "BUY") or (feat["h4_tr"] == "BEAR" and side == "SELL")
    if feat["h4_tr"] == "NEUTRAL":
        h4_state = "H4_NEUTRAL"
    elif h4_aligned:
        h4_state = "H4_ALIGNED"
    else:
        h4_state = "H4_COUNTER"

    return {
        "filled": True,
        "expired": False,
        "invalidated": False,
        "strategy_id": cand.get("strategy_id", "UNKNOWN"),
        "signal_key": signal_key,
        "side": side,
        "trigger_idx": trig_idx,
        "fill_idx": fill_idx,
        "exit_idx": exit_idx,
        "released_idx": exit_idx,
        "ts": feat["ts"],
        "created_utc": datetime.fromtimestamp(feat["ts"], tz=timezone.utc).isoformat(),
        "filled_utc": datetime.fromtimestamp(m5["time"][fill_idx], tz=timezone.utc).isoformat(),
        "closed_utc": datetime.fromtimestamp(m5["time"][exit_idx], tz=timezone.utc).isoformat(),
        "date": feat["date"],
        "hour": feat["hour"],
        "session": feat["session"],
        "regime": feat["regime"],
        "entry": round(act_entry, 2),
        "orig_entry": round(entry, 2),
        "sl": round(sl, 2),
        "tp": round(target_tp, 2),
        "risk_usd": round(risk, 2),
        "risk_atr_1h": round(risk / max(1.0, feat["atr_1h"]), 3),
        "status": "TP_HIT" if (status == "BE_HIT" and net_r > 0) else ("SL_HIT" if status == "SL_HIT" else ("EXPIRED_CLOSED" if status == "EXPIRED_CLOSED" else "TP_HIT" if net_r > 0 else "SL_HIT")),
        "raw_status": status,
        "net_r": net_r,
        "gross_r": round(realized_raw_r, 4),
        "spread_usd": round(fill_spr, 3),
        "slippage_usd": round(slip_usd, 3),
        "commission_usd": round(comm_usd, 3),
        "cost_usd": round(cost_usd, 3),
        "cost_r": round(cost_r, 4),
        "mfe_r": round(mfe, 2),
        "mae_r": round(mae, 2),
        "hold_bars": exit_idx - fill_idx + 1,
        "h1_tr": feat["h1_tr"],
        "h4_tr": feat["h4_tr"],
        "h4_state": h4_state,
        "adx_1h": round(feat["adx_1h"], 2),
        "atr_1h": round(feat["atr_1h"], 2),
        "rvol15": round(feat["rvol15"], 3),
        "eff5": round(feat["eff"], 3),
        "rsi5": round(feat["rsi5"], 2),
        "ema20_dist_atr": round(ema_dist_atr, 2),
        "bar_range_atr": round(feat["rng"] / max(0.2, feat["atr5"]), 2),
        "opp_dist_r": opp_dist_r,
        "next_bar_reverse": nb_rev,
        "premature_entry": premature_entry,
        "late_entry": bool(ema_dist_atr > 1.8 or (side == "BUY" and feat["rsi5"] >= 72.0) or (side == "SELL" and feat["rsi5"] <= 28.0)),
        "meta": {"cost_usd": round(cost_usd, 3), "cost_r": round(cost_r, 4), "spread_usd": round(fill_spr, 3)},
    }


def detect_family_candidate(family_id: str, m5: dict, ctx: dict, feat: dict, i: int) -> dict | None:
    """Detect causal setup for any of the 10 M5 strategy families at closed bar i."""
    hr = feat["hour"]
    h1_tr, h4_tr, atr_1h, adx_1h = feat["h1_tr"], feat["h4_tr"], feat["atr_1h"], feat["adx_1h"]
    atr5, e20, rsi5 = feat["atr5"], feat["e20"], feat["rsi5"]
    o, h, l, c, body, eff, rvol15 = feat["o"], feat["h"], feat["l"], feat["c"], feat["body"], feat["eff"], feat["rvol15"]

    if family_id == "F01_FROZEN_V41_S1":
        if not (7 <= hr <= 20):
            return None
        m5_sl = {k: m5[k][max(0, i - 15) : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        c1 = scap.detect_s1_m5_disp_candidate(m5_sl, rvol15, h1_tr, h4_tr, atr_1h)
        if not c1:
            return None
        return {"strategy_id": family_id, "side": c1["side"], "entry": float(c1["entry"]), "sl": float(c1["sl"]), "tp": float(c1["tp2"]), "ot": "LIMIT", "lb": int(c1.get("limit_bars") or 4)}

    if family_id == "F02_SMC_ICT_BOS_CHOCH":
        if not (7 <= hr <= 19) or eff < 0.56 or rvol15 < 1.05 or i < 20:
            return None
        sw_hi = max(m5["high"][i - 12 : i])
        sw_lo = min(m5["low"][i - 12 : i])
        # Pullback check before BOS/CHoCH break
        if h1_tr == "BULL" and c > sw_hi and m5["close"][i - 1] <= sw_hi and m5["low"][i - 3] < e20 and body >= 0.22 * atr_1h:
            ent = round(c - 0.35 * body, 2)
            sl = round(min(m5["low"][i - 4 : i + 1]) - 0.80, 2)
            risk = ent - sl
            if 3.0 <= risk <= 1.2 * atr_1h:
                return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": sl, "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
        if h1_tr == "BEAR" and c < sw_lo and m5["close"][i - 1] >= sw_lo and m5["high"][i - 3] > e20 and body >= 0.22 * atr_1h:
            ent = round(c + 0.35 * body, 2)
            sl = round(max(m5["high"][i - 4 : i + 1]) + 0.80, 2)
            risk = sl - ent
            if 3.0 <= risk <= 1.2 * atr_1h:
                return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": sl, "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
        return None

    if family_id == "F03_LIQ_SWEEP_REVERSAL":
        if not (8 <= hr <= 17) or eff < 0.58 or rvol15 < 1.15 or i < 20:
            return None
        p_hi = max(m5["high"][i - 16 : i])
        p_lo = min(m5["low"][i - 16 : i])
        if l <= p_lo - 1.0 and c > p_lo and c > o:
            ent = round(c - 0.30 * body, 2)
            risk = max(2.8, ent - (l - 0.5))
            if risk <= 0.85 * atr_1h:
                return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        if h >= p_hi + 1.0 and c < p_hi and c < o:
            ent = round(c + 0.30 * body, 2)
            risk = max(2.8, (h + 0.5) - ent)
            if risk <= 0.85 * atr_1h:
                return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        return None

    if family_id == "F04_FVG_OB_RETEST":
        if not (7 <= hr <= 19) or rvol15 < 1.05 or i < 10:
            return None
        # Bullish FVG created on i-2..i (m5[low][i] > m5[high][i-2]) in BULL H1 trend
        if h1_tr == "BULL" and l > m5["high"][i - 2] and (l - m5["high"][i - 2]) >= max(0.8, 0.25 * atr5) and c > o:
            ent = round(0.5 * (l + m5["high"][i - 2]), 2)
            sl = round(min(m5["low"][i - 3 : i + 1]) - 0.60, 2)
            risk = ent - sl
            if 3.0 <= risk <= 1.2 * atr_1h:
                return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": sl, "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 6}
        if h1_tr == "BEAR" and h < m5["low"][i - 2] and (m5["low"][i - 2] - h) >= max(0.8, 0.25 * atr5) and c < o:
            ent = round(0.5 * (m5["low"][i - 2] + h), 2)
            sl = round(max(m5["high"][i - 3 : i + 1]) + 0.60, 2)
            risk = sl - ent
            if 3.0 <= risk <= 1.2 * atr_1h:
                return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": sl, "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 6}
        return None

    if family_id == "F05_M5_MOMENTUM_SCALP":
        m5_sl = {k: m5[k][max(0, i - 15) : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        c2 = detect_v2_structural_candidate(m5_sl, rvol15, h1_tr, atr_1h, hour_utc=hr)
        if not c2:
            return None
        return {"strategy_id": family_id, "side": c2["side"], "entry": float(c2["entry"]), "sl": float(c2["sl"]), "tp": float(c2["tp2"]), "ot": "LIMIT", "lb": int(c2.get("limit_bars") or 4)}

    if family_id == "F06_BREAKOUT_RETEST":
        if not (7 <= hr <= 18) or eff < 0.60 or rvol15 < 1.15 or i < 24:
            return None
        box_hi = max(m5["high"][i - 20 : i])
        box_lo = min(m5["low"][i - 20 : i])
        if (box_hi - box_lo) > 1.25 * atr_1h or (box_hi - box_lo) < 3.0:
            return None
        risk = min(0.85 * atr_1h, max(3.0, 0.55 * (box_hi - box_lo)))
        if h1_tr == "BULL" and c > box_hi and m5["close"][i - 1] <= box_hi:
            ent = round(box_hi + 0.15 * atr5, 2)
            return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 5}
        if h1_tr == "BEAR" and c < box_lo and m5["close"][i - 1] >= box_lo:
            ent = round(box_lo - 0.15 * atr5, 2)
            return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 5}
        return None

    if family_id == "F07_LONDON_NY_SESSION":
        if eff < 0.56:
            return None
        ahi, alo = feat.get("asian_hi"), feat.get("asian_lo")
        if 7 <= hr <= 10 and ahi and alo and (ahi - alo) >= 4.0:
            risk = min(0.80 * atr_1h, max(3.0, 1.4 * atr5))
            if h1_tr == "BULL" and c > ahi and m5["close"][i - 1] <= ahi:
                ent = round(ahi + 0.25 * (c - ahi), 2)
                return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
            if h1_tr == "BEAR" and c < alo and m5["close"][i - 1] >= alo:
                ent = round(alo - 0.25 * (alo - c), 2)
                return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 4}
        elif 13 <= hr <= 16 and adx_1h >= 20.0:
            risk = min(0.75 * atr_1h, max(2.8, 1.45 * atr5))
            if h1_tr == "BULL" and l <= e20 + 0.25 * atr5 and c > o and c > e20:
                ent = round(c - 0.30 * body, 2)
                return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
            if h1_tr == "BEAR" and h >= e20 - 0.25 * atr5 and c < o and c < e20:
                ent = round(c + 0.30 * body, 2)
                return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        return None

    if family_id == "F08_VOL_ADAPTIVE":
        if not (7 <= hr <= 20) or eff < 0.62 or rvol15 < 1.15:
            return None
        if atr5 > 0.95 * feat["atr5_ma24"]:
            return None
        risk = min(0.85 * atr_1h, max(3.0, 1.5 * atr5))
        if h1_tr == "BULL" and body >= 1.4 * atr5 and c > o:
            ent = round(c - 0.35 * body, 2)
            return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        if h1_tr == "BEAR" and body >= 1.4 * atr5 and c < o:
            ent = round(c + 0.35 * body, 2)
            return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        return None

    if family_id == "F09_RANGE_REVERSAL":
        if not (7 <= hr <= 19) or adx_1h >= 20.0 or i < 20:
            return None
        risk = min(0.70 * atr_1h, max(2.8, 1.4 * atr5))
        if rsi5 <= 30.0 and c < e20 - 1.4 * atr5 and c > o and eff >= 0.45:
            ent = round(c, 2)
            return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 1.5 * risk, 2), "ot": "MARKET", "lb": 1}
        if rsi5 >= 70.0 and c > e20 + 1.4 * atr5 and c < o and eff >= 0.45:
            ent = round(c, 2)
            return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 1.5 * risk, 2), "ot": "MARKET", "lb": 1}
        return None

    if family_id == "F10_INTRADAY_TREND_TRANSITION":
        if not (7 <= hr <= 19) or feat["h1_flip_age"] > 6 or eff < 0.55 or rvol15 < 1.05:
            return None
        risk = min(0.80 * atr_1h, max(3.0, 1.5 * atr5))
        if h1_tr == "BULL" and l <= e20 + 0.30 * atr5 and c > e20 and c > o:
            ent = round(c - 0.25 * body, 2)
            return {"strategy_id": family_id, "side": "BUY", "entry": ent, "sl": round(ent - risk, 2), "tp": round(ent + 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        if h1_tr == "BEAR" and h >= e20 - 0.30 * atr5 and c < e20 and c < o:
            ent = round(c + 0.25 * body, 2)
            return {"strategy_id": family_id, "side": "SELL", "entry": ent, "sl": round(ent + risk, 2), "tp": round(ent - 2.0 * risk, 2), "ot": "LIMIT", "lb": 3}
        return None

    return None


def wilson_ci95(wins: int, n: int) -> tuple[float, float] | None:
    if n <= 0:
        return None
    z = 1.96
    p = wins / n
    den = 1.0 + z * z / n
    cen = (p + z * z / (2 * n)) / den
    rad = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / den
    return (round(max(0.0, cen - rad) * 100.0, 2), round(min(1.0, cen + rad) * 100.0, 2))


def bootstrap_exp_ci95(net_rs: list[float], iters: int = 800, seed: int = 42) -> tuple[float, float] | None:
    if len(net_rs) < 10:
        return None
    rng = random.Random(seed)
    n = len(net_rs)
    means = []
    for _ in range(iters):
        s = sum(net_rs[rng.randrange(n)] for _ in range(n))
        means.append(s / n)
    means.sort()
    return (round(means[int(0.025 * iters)], 4), round(means[int(0.975 * iters)], 4))


def monte_carlo_dd(net_rs: list[float], paths: int = 1000, seed: int = 42) -> dict:
    if len(net_rs) < 5:
        return {"paths": 0, "dd_50_r": None, "dd_95_r": None, "dd_99_r": None, "prob_neg_end_pct": None}
    rng = random.Random(seed)
    n = len(net_rs)
    dds = []
    neg_end = 0
    for _ in range(paths):
        eq = pk = dd = 0.0
        for _k in range(n):
            eq += net_rs[rng.randrange(n)]
            if eq > pk:
                pk = eq
            if pk - eq > dd:
                dd = pk - eq
        dds.append(dd)
        if eq <= 0.0:
            neg_end += 1
    dds.sort()
    return {
        "paths": paths,
        "dd_50_r": round(dds[int(0.50 * paths)], 2),
        "dd_95_r": round(dds[int(0.95 * paths)], 2),
        "dd_99_r": round(dds[min(paths - 1, int(0.99 * paths))], 2),
        "prob_neg_end_pct": round((neg_end / paths) * 100.0, 2),
    }


def summarize_trades(
    trades: list[dict],
    *,
    raw_signals: int = 0,
    expired_count: int = 0,
    missed_winners: int = 0,
    active_days: int = 1,
    wrongly_rejected_winners: int = 0,
    prevented_losers: int = 0,
) -> dict:
    tm = compute_track_metrics(trades)
    n = tm["closed_trades"]
    wins = sum(1 for t in trades if float(t.get("net_r") or 0.0) > 0.0)
    losses = n - wins
    net_rs = [float(t["net_r"]) for t in trades if t.get("net_r") is not None]
    avg_risk = round(sum(float(t.get("risk_usd") or 0.0) for t in trades) / n, 2) if n else None
    days = max(1, int(active_days))
    sig_total = raw_signals if raw_signals > 0 else (n + expired_count)
    return {
        "raw_signals": sig_total,
        "filled_trades": n,
        "fill_rate_pct": round((n / sig_total) * 100.0, 2) if sig_total else None,
        "expired_count": expired_count,
        "missed_winners": missed_winners,
        "wrongly_rejected_winners": wrongly_rejected_winners,
        "prevented_losers": prevented_losers,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": tm["win_rate_pct"],
        "wilson_ci95_wr": wilson_ci95(wins, n),
        "sl_hit_rate_pct": tm["sl_hit_rate_pct"],
        "profit_factor": tm["profit_factor"],
        "pf_label": tm["profit_factor_label"],
        "net_r": tm["net_r"],
        "expectancy_r": tm["expectancy_r"],
        "boot_ci95_exp": bootstrap_exp_ci95(net_rs),
        "max_dd_r": tm["max_dd_r"],
        "max_consec_losses": tm["max_consecutive_losses"],
        "total_cost_usd": tm["total_cost_usd"],
        "total_cost_r": tm["total_cost_r"],
        "signals_per_day": round(sig_total / days, 2),
        "filled_per_day": round(n / days, 2),
        "active_days": days,
        "avg_risk_usd": avg_risk,
    }


def export_trades_csv(path: Path, rows: list[dict]) -> None:
    cols = [
        "track", "strategy_id", "signal_key", "date", "created_utc", "filled_utc", "closed_utc", "side",
        "session", "regime", "entry", "sl", "tp", "risk_usd", "status", "raw_status",
        "gross_r", "spread_usd", "slippage_usd", "commission_usd", "cost_usd", "cost_r", "net_r",
        "mfe_r", "mae_r", "hold_bars", "premature_entry", "late_entry",
        "h1_tr", "h4_tr", "adx_1h", "atr_1h", "rvol15", "eff5",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def run_chronological_backtest(
    m5: dict,
    ctx: dict,
    family_ids: str | list[str] | tuple[str, ...],
    start_date: str,
    end_date: str,
    *,
    track: str = "BACKTEST",
    policy: ExecutionPolicy | None = None,
    filter_fn=None,
    entry_fn=None,
    cost_mult: float = 1.0,
    track_missed_moves: bool = True,
) -> dict:
    """
    Single-source-of-truth chronological backtest enforcing:
      - Maximum 1 pending or active position at any bar (`max_pending_or_active == 1`),
      - Zero overlapping trades or overlapping pending orders,
      - Post-close cooldown (`policy.cooldown_bars`),
      - Duplicate `signal_key` rejection,
      - Strict `split_end_idx` boundary (no trade inspects bars beyond `end_date`),
      - Bid/Ask + $0.37 slippage/commission parity with `ShadowPaperEngine`,
      - Missed-move & rejection-reason audit.
    """
    pol = policy or policy_for_mode("PROD_FORWARD_50_15R")
    fams = [family_ids] if isinstance(family_ids, str) else list(family_ids)
    n = len(m5["close"])
    dates = ctx["dates"]
    start_i = min(250, max(25, n // 8))

    split_indices = [idx for idx in range(start_i, n) if start_date <= dates[idx] <= end_date]
    if not split_indices:
        summ = summarize_trades([], raw_signals=0, expired_count=0, missed_winners=0, active_days=1)
        return {"summary": summ, "trades": [], "unfilled": [], "missed_moves": [], "rejections": {}, "overlaps": 0}
    first_idx = split_indices[0]
    split_end_idx = split_indices[-1]

    slot_busy_until = -1
    cooldown_until = -1
    seen_keys: set[str] = set()
    trades: list[dict] = []
    unfilled: list[dict] = []
    missed_moves: list[dict] = []
    rejections: dict[str, int] = defaultdict(int)
    days: set[str] = set()
    raw_sigs = exp_cnt = inv_cnt = miss_w = 0
    last_move_bar = -99

    for i in range(first_idx, split_end_idx + 1):
        d = dates[i]
        if d < start_date or d > end_date:
            continue
        days.add(d)
        feat = bar_features(m5, ctx, i)
        if not feat:
            continue

        # Track major 6-bar directional M5 moves (>= 1.0x H1 ATR) if no position active/entered
        if track_missed_moves and (i - last_move_bar) >= 6 and i >= 6:
            hi6 = max(float(x) for x in m5["high"][i - 5 : i + 1])
            lo6 = min(float(x) for x in m5["low"][i - 5 : i + 1])
            mv = hi6 - lo6
            if mv >= feat["atr_1h"]:
                last_move_bar = i
                # Did we hold or trigger a trade on bars [i-5 .. i]?
                covered = (slot_busy_until >= i - 5) or any(i - 5 <= t["trigger_idx"] <= i for t in trades)
                if not covered:
                    dir_mv = "BULL" if float(m5["close"][i]) >= float(m5["open"][i - 5]) else "BEAR"
                    hr = feat["hour"]
                    if not (7 <= hr <= 20):
                        cause = "OFF_HOURS_OUTSIDE_07_20_UTC"
                    elif feat["rvol15"] < 1.0:
                        cause = "LOW_RVOL_LT_1_0"
                    elif feat["h4_tr"] == "NEUTRAL" and feat["h1_tr"] == "NEUTRAL":
                        cause = "HTF_TREND_NEUTRAL"
                    elif (dir_mv == "BULL" and feat["h4_tr"] == "BEAR") or (dir_mv == "BEAR" and feat["h4_tr"] == "BULL"):
                        cause = "COUNTER_H4_TREND"
                    else:
                        cause = "NO_M5_DISPLACEMENT_TRIGGER_OR_FILTER"
                    missed_moves.append({
                        "date": d,
                        "ts_utc": datetime.fromtimestamp(feat["ts"], tz=timezone.utc).isoformat(),
                        "direction": dir_mv,
                        "move_pts": round(mv, 2),
                        "atr_1h": round(feat["atr_1h"], 2),
                        "session": feat["session"],
                        "regime": feat["regime"],
                        "h1_tr": feat["h1_tr"],
                        "h4_tr": feat["h4_tr"],
                        "rvol15": round(feat["rvol15"], 2),
                        "cause": cause,
                    })

        if i <= slot_busy_until:
            rejections["BUSY_OPEN_OR_PENDING"] += 1
            continue
        if i < cooldown_until:
            rejections["POST_CLOSE_COOLDOWN"] += 1
            continue

        chosen = None
        for fid in fams:
            cand = detect_family_candidate(fid, m5, ctx, feat, i)
            if not cand:
                continue
            if filter_fn is not None:
                ok_f, rej_reason = filter_fn(feat, cand, m5, i)
                if not ok_f:
                    rejections[rej_reason or "FILTER_REJECT"] += 1
                    continue
            chosen = cand
            break

        if not chosen:
            continue

        sig_key = f"{track}|{chosen['strategy_id']}|{chosen['side']}|{feat['ts']}"
        if sig_key in seen_keys:
            rejections["DUPLICATE_SIGNAL_KEY"] += 1
            continue
        seen_keys.add(sig_key)

        if entry_fn is not None:
            chosen = entry_fn(feat, chosen)
        else:
            chosen = dict(chosen)
        chosen.setdefault("lb", pol.limit_expiry_bars)

        raw_sigs += 1
        sim = simulate_trade(
            m5,
            ctx,
            i,
            feat,
            chosen,
            cost_mult=cost_mult,
            policy=pol,
            split_end_idx=split_end_idx,
            counterfactual_if_unfilled=True,
            signal_key=sig_key,
        )
        sim["track"] = track
        slot_busy_until = max(slot_busy_until, int(sim.get("released_idx", i)))

        if not sim.get("filled"):
            unfilled.append(sim)
            if sim.get("invalidated"):
                inv_cnt += 1
            else:
                exp_cnt += 1
                if sim.get("missed_winner"):
                    miss_w += 1
            continue

        cooldown_until = max(cooldown_until, int(sim["exit_idx"]) + pol.cooldown_bars + 1)
        trades.append(sim)

    # Strict zero-overlap verification across all emitted filled trades
    overlaps = 0
    for idx in range(1, len(trades)):
        if trades[idx]["trigger_idx"] <= trades[idx - 1]["exit_idx"]:
            overlaps += 1

    summ = summarize_trades(
        trades,
        raw_signals=raw_sigs,
        expired_count=exp_cnt,
        missed_winners=miss_w,
        active_days=max(1, len(days)),
    )
    summ["invalidated_count"] = inv_cnt
    summ["overlaps"] = overlaps
    summ["premature_entries"] = sum(1 for t in trades if t.get("premature_entry"))
    summ["late_entries"] = sum(1 for t in trades if t.get("late_entry"))
    summ["missed_major_moves"] = len(missed_moves)
    return {
        "summary": summ,
        "trades": trades,
        "unfilled": unfilled,
        "missed_moves": missed_moves,
        "rejections": dict(rejections),
        "overlaps": overlaps,
    }
