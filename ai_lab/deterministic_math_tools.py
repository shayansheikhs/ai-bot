"""
Deterministic Trading Math, Statistics, Risk & Evidence-Sufficiency Tools (`ai_lab/deterministic_math_tools.py`).
All numerical, equity, drawdown, profit-factor, Wilson CI, and SL/TP geometry calculations execute deterministically
so local LLMs NEVER do mental arithmetic or invent unverified metrics.
"""
from __future__ import annotations

import math
from typing import Iterable


def verify_sl_tp_geometry(side: str, entry: float, sl: float, tp: float) -> dict:
    """Strictly validate directional SL/TP geometry and compute exact price distances."""
    side_u = str(side or "").upper().strip()
    entry_f = float(entry)
    sl_f = float(sl)
    tp_f = float(tp)
    if side_u == "BUY":
        valid = sl_f < entry_f < tp_f
        reason = "VALID_BUY_GEOMETRY (SL < Entry < TP)" if valid else f"INVALID_BUY_GEOMETRY (sl={sl_f}, entry={entry_f}, tp={tp_f})"
    elif side_u == "SELL":
        valid = tp_f < entry_f < sl_f
        reason = "VALID_SELL_GEOMETRY (TP < Entry < SL)" if valid else f"INVALID_SELL_GEOMETRY (tp={tp_f}, entry={entry_f}, sl={sl_f})"
    else:
        return {"valid": False, "side": side_u, "reason": f"INVALID_SIDE ({side!r})", "risk_usd": 0.0, "reward_usd": 0.0}
    return {
        "valid": valid,
        "side": side_u,
        "entry": round(entry_f, 4),
        "sl": round(sl_f, 4),
        "tp": round(tp_f, 4),
        "risk_usd": round(abs(entry_f - sl_f), 4),
        "reward_usd": round(abs(tp_f - entry_f), 4),
        "reason": reason,
    }


def calc_position_risk_and_rr(
    side: str,
    entry: float,
    sl: float,
    tp: float,
    extra_friction_usd: float = 0.37,
) -> dict:
    """Compute exact USD risk, gross R:R, friction R cost, and net R on TP win / SL loss."""
    geom = verify_sl_tp_geometry(side, entry, sl, tp)
    if not geom["valid"] or geom["risk_usd"] <= 0.0:
        return {**geom, "ok": False, "gross_rr": None, "cost_r": None, "net_win_r": None, "net_loss_r": None}
    risk = geom["risk_usd"]
    reward = geom["reward_usd"]
    fric = max(0.0, float(extra_friction_usd))
    gross_rr = round(reward / risk, 4)
    cost_r = round(fric / risk, 4)
    return {
        **geom,
        "ok": True,
        "extra_friction_usd": round(fric, 4),
        "gross_rr": gross_rr,
        "cost_r": cost_r,
        "net_win_usd": round(reward - fric, 4),
        "net_win_r": round(gross_rr - cost_r, 4),
        "net_loss_r": round(-1.0 - cost_r, 4),
    }


def calc_equity_and_drawdown(r_sequence: Iterable[float]) -> dict:
    """Compute chronological equity curve, peak, max drawdown R, and max losing streak."""
    seq = [float(x) for x in (r_sequence or [])]
    if not seq:
        return {"n": 0, "equity_curve_r": [], "net_r": 0.0, "peak_r": 0.0, "max_dd_r": 0.0, "max_consecutive_losses": 0}
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    streak = 0
    max_streak = 0
    curve = []
    for r in seq:
        eq += r
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)
        if r < 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
        curve.append(round(eq, 4))
    return {
        "n": len(seq),
        "equity_curve_r": curve,
        "net_r": round(eq, 4),
        "peak_r": round(peak, 4),
        "max_dd_r": round(max_dd, 4),
        "max_consecutive_losses": max_streak,
    }


def wilson_ci(wins: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """Exact 95% Wilson score confidence interval for binomial win rate."""
    if n <= 0:
        return None, None
    p = wins / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)


def calc_profit_factor_and_expectancy(r_sequence: Iterable[float]) -> dict:
    """Exact profit factor with explicit non-numeric edge labeling + Wilson 95% CI."""
    seq = [float(x) for x in (r_sequence or [])]
    n = len(seq)
    if n == 0:
        return {
            "n": 0,
            "wins": 0,
            "losses": 0,
            "win_rate_pct": None,
            "win_rate_ci95_low": None,
            "win_rate_ci95_high": None,
            "profit_factor": None,
            "profit_factor_label": "UNDEFINED_INSUFFICIENT_DATA",
            "expectancy_r": None,
            "net_r": 0.0,
            "max_dd_r": 0.0,
        }
    wins = sum(1 for r in seq if r > 0)
    losses = sum(1 for r in seq if r < 0)
    gross_win = sum(r for r in seq if r > 0)
    gross_loss = abs(sum(r for r in seq if r < 0))
    if gross_loss > 0:
        pf = round(gross_win / gross_loss, 4)
        pf_lbl = "FINITE"
    elif gross_win > 0:
        pf = None
        pf_lbl = "INFINITE_ZERO_LOSSES"
    else:
        pf = None
        pf_lbl = "UNDEFINED_ZERO_PNL"
    ci_lo, ci_hi = wilson_ci(wins, n)
    dd = calc_equity_and_drawdown(seq)
    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round((wins / n) * 100.0, 2),
        "win_rate_ci95_low": ci_lo,
        "win_rate_ci95_high": ci_hi,
        "profit_factor": pf,
        "profit_factor_label": pf_lbl,
        "expectancy_r": round(sum(seq) / n, 4),
        "net_r": dd["net_r"],
        "max_dd_r": dd["max_dd_r"],
        "max_consecutive_losses": dd["max_consecutive_losses"],
    }


def check_evidence_sufficiency(
    sample_size: int,
    *,
    min_required: int = 30,
    data_fresh: bool = True,
    verified_active_minutes: float | None = None,
    target_active_minutes: float | None = None,
) -> dict:
    """Explicit abstention gate preventing unsupported statistical or live-accuracy claims."""
    reasons = []
    if not bool(data_fresh):
        reasons.append("STALE_OR_UNVERIFIED_DATA")
    if int(sample_size) < int(min_required):
        reasons.append(f"INSUFFICIENT_SAMPLE ({int(sample_size)} < {int(min_required)} required)")
    if target_active_minutes is not None and verified_active_minutes is not None:
        if float(verified_active_minutes) < float(target_active_minutes):
            reasons.append(f"INCOMPLETE_OBSERVATION ({verified_active_minutes}m < {target_active_minutes}m)")
    sufficient = len(reasons) == 0
    return {
        "sufficient": sufficient,
        "verdict": "SUFFICIENT_EVIDENCE" if sufficient else "ABSTAIN_INSUFFICIENT_EVIDENCE",
        "reasons": reasons,
    }
