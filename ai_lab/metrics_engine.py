"""
Chronological Portfolio & Shadow Execution Metrics Engine (`ai_lab/metrics_engine.py`).
Fixes Phase 2 inaccuracy (`max_dd_r = 0.0` stub) and eliminates arbitrary `99` Profit Factor hacks.
Calculates true chronological equity curves, peak-to-trough drawdown, exposure duration,
concurrent exposure, consecutive losses, explicit PF labels, and separate cost accounting.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json


def _parse_iso_ts(val: str | None) -> float:
    if not val:
        return 0.0
    try:
        s = str(val).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def compute_track_metrics(trades: list[dict], active_minutes: float = 0.0) -> dict:
    """Compute genuine chronological portfolio metrics for a list of shadow paper trades or simulated trades."""
    total_orders = len(trades)
    expired_count = sum(1 for t in trades if t.get("status") == "EXPIRED")
    invalidated_count = sum(1 for t in trades if t.get("status") == "INVALIDATED")
    ambiguous_count = sum(1 for t in trades if t.get("status") == "AMBIGUOUS")
    open_count = sum(1 for t in trades if t.get("status") in ("PENDING_LIMIT", "OPEN"))
    filled = [t for t in trades if t.get("fill_price") is not None or t.get("status") in ("OPEN", "TP_HIT", "SL_HIT", "EXPIRED_CLOSED", "AMBIGUOUS")]

    closed = [t for t in trades if t.get("status") in ("TP_HIT", "SL_HIT", "EXPIRED_CLOSED") and t.get("net_r") is not None]
    # Strictly chronological sort by close time -> exit_idx -> created_utc -> id
    closed_sorted = sorted(
        closed,
        key=lambda t: (
            _parse_iso_ts(t.get("closed_utc")) or float(t.get("exit_idx") or 0),
            _parse_iso_ts(t.get("created_utc")),
            int(t.get("id") or 0),
        ),
    )

    if not closed_sorted:
        return {
            "signals_emitted": total_orders,
            "filled_trades": len(filled),
            "open_or_pending": open_count,
            "closed_trades": 0,
            "expired_count": expired_count,
            "invalidated_count": invalidated_count,
            "ambiguous_count": ambiguous_count,
            "win_rate_pct": None,
            "sl_hit_rate_pct": None,
            "profit_factor": None,
            "profit_factor_label": "UNDEFINED_INSUFFICIENT_DATA",
            "expectancy_r": None,
            "net_r": 0.0,
            "max_dd_r": 0.0,
            "max_consecutive_losses": 0,
            "total_cost_usd": 0.0,
            "total_cost_r": 0.0,
            "avg_exposure_min": 0.0,
            "max_concurrent_positions": 0,
            "equity_curve_r": [],
            "active_minutes": round(float(active_minutes), 2),
            "insufficient_data": True,
        }

    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    consec_losses = 0
    max_consec_losses = 0
    equity_curve = []
    wins_r = []
    losses_r = []
    sl_hits = 0
    total_cost_usd = 0.0
    total_cost_r = 0.0
    durations_min = []

    for t in closed_sorted:
        nr = float(t["net_r"])
        equity += nr
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd
        equity_curve.append(round(equity, 4))

        if nr > 0.0:
            wins_r.append(nr)
            consec_losses = 0
        else:
            losses_r.append(nr)
            consec_losses += 1
            if consec_losses > max_consec_losses:
                max_consec_losses = consec_losses

        if t.get("status") == "SL_HIT":
            sl_hits += 1

        meta = t.get("meta")
        if meta is None and isinstance(t.get("meta_json"), str):
            try:
                meta = json.loads(t["meta_json"])
            except Exception:
                meta = {}
        meta = meta or {}
        total_cost_usd += float(meta.get("cost_usd") or 0.0)
        total_cost_r += float(meta.get("cost_r") or 0.0)

        t_fill = _parse_iso_ts(t.get("filled_utc") or t.get("created_utc"))
        t_close = _parse_iso_ts(t.get("closed_utc"))
        if t_fill > 0 and t_close >= t_fill:
            durations_min.append((t_close - t_fill) / 60.0)

    # Calculate max concurrent open positions via sweep-line events over filled trades
    events = []
    for t in filled:
        t_start = _parse_iso_ts(t.get("filled_utc") or t.get("created_utc"))
        t_end = _parse_iso_ts(t.get("closed_utc")) or (t_start + 60.0)
        if t_start > 0:
            events.append((t_start, 1))
            events.append((max(t_start, t_end), -1))
    events.sort(key=lambda x: (x[0], x[1]))
    cur_conc = 0
    max_conc = 0
    for _, delta in events:
        cur_conc += delta
        if cur_conc > max_conc:
            max_conc = cur_conc

    gw = sum(wins_r)
    gl = abs(sum(losses_r))
    if gl > 1e-9:
        pf = round(gw / gl, 3)
        pf_label = "FINITE"
    elif gw > 0.0:
        pf = None
        pf_label = "INFINITE_ZERO_LOSSES"
    else:
        pf = None
        pf_label = "UNDEFINED_ZERO_PNL"

    n_closed = len(closed_sorted)
    return {
        "signals_emitted": total_orders,
        "filled_trades": len(filled),
        "open_or_pending": open_count,
        "closed_trades": n_closed,
        "expired_count": expired_count,
        "invalidated_count": invalidated_count,
        "ambiguous_count": ambiguous_count,
        "win_rate_pct": round(100.0 * len(wins_r) / n_closed, 2),
        "sl_hit_rate_pct": round(100.0 * sl_hits / n_closed, 2),
        "profit_factor": pf,
        "profit_factor_label": pf_label,
        "expectancy_r": round(sum(float(t["net_r"]) for t in closed_sorted) / n_closed, 4),
        "net_r": round(equity, 4),
        "max_dd_r": round(max_dd, 4),
        "max_consecutive_losses": max_consec_losses,
        "total_cost_usd": round(total_cost_usd, 3),
        "total_cost_r": round(total_cost_r, 4),
        "avg_exposure_min": round(sum(durations_min) / len(durations_min), 2) if durations_min else 0.0,
        "max_concurrent_positions": max_conc,
        "equity_curve_r": equity_curve,
        "active_minutes": round(float(active_minutes), 2),
        "insufficient_data": False,
    }
