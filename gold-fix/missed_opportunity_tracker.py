"""
missed_opportunity_tracker.py - Two-Phase Hypothetical Rejected-Candidate & Missed Opportunity Diagnostics.

Tracks rejected candidate setups WITHOUT modifying live strategy logic.
All outcomes are strictly hypothetical simulations using conservative two-phase rules:
  Phase 1 (Entry Trigger, for LIMIT orders):
    - HYP_PENDING_ENTRY -> waits up to `expiry_bars` for price to touch `entry`.
    - If price breaks SL or hits TP1 without first filling `entry` -> HYP_INVALIDATED_BEFORE_ENTRY.
    - If `expiry_bars` elapse with no fill -> HYP_EXPIRED_UNFILLED.
    - If price touches `entry` -> transitions to HYP_ENTRY_TRIGGERED (entry_triggered=True).
      If TP1 (and/or SL) is hit on the exact same ambiguous fill bar without prior fill -> HYP_AMBIGUOUS.
  Phase 2 (Post-Entry Outcome, on bars strictly after trigger):
    - Both SL and TP1 hit on the same bar -> HYP_AMBIGUOUS (NEVER counted as missed winner).
    - SL hit -> HYP_LOSS_SL (avoided loser).
    - TP1 hit (without SL hit) -> HYP_WIN_TP1 (missed winner).
    - Max horizon elapsed with neither -> HYP_UNRESOLVED.
"""

import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MISSED_LOG = os.path.join(HERE, "missed_opportunities.json")

TERMINAL_STATUSES = (
    "HYP_WIN_TP1",
    "HYP_LOSS_SL",
    "HYP_EXPIRED_UNFILLED",
    "HYP_INVALIDATED_BEFORE_ENTRY",
    "HYP_AMBIGUOUS",
    "HYP_UNRESOLVED",
)


def _load_log(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_log(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows[-500:], f, indent=2)
    os.replace(tmp, path)


def record_rejected_candidate(candidate, log_path=None):
    """Record a rejected trade candidate for hypothetical two-phase forward tracking."""
    if not isinstance(candidate, dict):
        return None
    path = log_path or DEFAULT_MISSED_LOG
    rows = _load_log(path)
    cid = str(candidate.get("candidate_id") or f"REJ_{int(time.time())}")
    if any(r.get("candidate_id") == cid for r in rows[-100:]):
        return None

    side = str(candidate.get("side") or "BUY").upper()
    entry = float(candidate.get("entry") or 0.0)
    sl = float(candidate.get("sl") or 0.0)
    tp1 = float(candidate.get("tp1") or 0.0)
    if entry <= 0 or sl <= 0 or tp1 <= 0 or abs(entry - sl) < 1e-6:
        return None

    order_type = str(candidate.get("order_type") or "MARKET").upper()
    if order_type not in ("LIMIT", "MARKET"):
        order_type = "MARKET"
    expiry_bars = int(candidate.get("expiry_bars") or (6 if order_type == "LIMIT" else 48))
    bar_time = int(candidate.get("bar_time") or time.time())

    entry_triggered = (order_type == "MARKET")
    rec = {
        "candidate_id": cid,
        "bar_time": bar_time,
        "recorded_at": int(time.time()),
        "side": side,
        "strategy": str(candidate.get("strategy") or "SMC"),
        "order_type": order_type,
        "expiry_bars": expiry_bars,
        "entry": round(entry, 2),
        "sl": round(sl, 2),
        "tp1": round(tp1, 2),
        "rejection_reasons": list(candidate.get("rejection_reasons") or []),
        "hypothetical_only": True,
        "entry_triggered": entry_triggered,
        "entry_trigger_bar_time": bar_time if entry_triggered else None,
        "status": "HYP_ENTRY_TRIGGERED" if entry_triggered else "HYP_PENDING_ENTRY",
        "mfe_r": 0.0,
        "mae_r": 0.0,
        "bars_checked": 0,
        "evaluated_at": None,
    }
    rows.append(rec)
    _save_log(path, rows)
    return rec


def evaluate_missed_opportunities(bars, horizons_bars=(12, 24, 48), log_path=None):
    """Evaluate pending rejected candidates using strict two-phase entry + outcome logic."""
    if not bars or not bars.get("time"):
        return []
    path = log_path or DEFAULT_MISSED_LOG
    rows = _load_log(path)
    if not rows:
        return []

    times = bars.get("time", [])
    opens = bars.get("open")
    highs = bars.get("high", [])
    lows = bars.get("low", [])
    max_h = max(horizons_bars) if horizons_bars else 48
    changed = False

    for rec in rows:
        if rec.get("status") in TERMINAL_STATUSES:
            continue

        bt = int(rec.get("bar_time") or 0)
        side = str(rec.get("side") or "BUY").upper()
        order_type = str(rec.get("order_type") or "MARKET").upper()
        expiry_bars = int(rec.get("expiry_bars") or 6)
        entry = float(rec.get("entry") or 0.0)
        sl = float(rec.get("sl") or 0.0)
        tp1 = float(rec.get("tp1") or 0.0)
        risk = abs(entry - sl)
        if risk <= 0:
            continue

        future_idxs = [i for i, t in enumerate(times) if int(t) > bt]
        if not future_idxs:
            continue

        entry_triggered = bool(rec.get("entry_triggered", order_type == "MARKET"))
        trigger_bt = rec.get("entry_trigger_bar_time")
        new_status = "HYP_ENTRY_TRIGGERED" if entry_triggered else "HYP_PENDING_ENTRY"
        mfe_r = float(rec.get("mfe_r") or 0.0)
        mae_r = float(rec.get("mae_r") or 0.0)
        bars_elapsed_since_signal = 0

        for idx in future_idxs[:max_h]:
            bars_elapsed_since_signal += 1
            t = int(times[idx])
            o = float(opens[idx]) if opens and idx < len(opens) else None
            hi = float(highs[idx])
            lo = float(lows[idx])

            if side == "BUY":
                hit_sl = (lo <= sl)
                hit_tp = (hi >= tp1)
                touched_entry = (lo <= entry <= hi)
                ran_away_before_fill = (lo > entry and hi >= tp1)
                broke_sl_before_fill = (hi < entry and lo <= sl)
            else:
                hit_sl = (hi >= sl)
                hit_tp = (lo <= tp1)
                touched_entry = (lo <= entry <= hi)
                ran_away_before_fill = (hi < entry and lo <= tp1)
                broke_sl_before_fill = (lo > entry and hi >= sl)

            # Phase 1: LIMIT order waiting for fill
            if not entry_triggered:
                if broke_sl_before_fill or ran_away_before_fill:
                    new_status = "HYP_INVALIDATED_BEFORE_ENTRY"
                    break
                if touched_entry:
                    entry_triggered = True
                    trigger_bt = t
                    new_status = "HYP_ENTRY_TRIGGERED"
                    # On the exact fill bar for a LIMIT order, we cannot reliably assert
                    # that TP1 or SL happened AFTER fill rather than before fill unless
                    # SL also broke on that bar; either way do NOT count as HYP_WIN_TP1!
                    if hit_sl and hit_tp:
                        new_status = "HYP_AMBIGUOUS"
                        break
                    if hit_tp or hit_sl:
                        # Ambiguous intra-bar sequence on the fill candle itself
                        new_status = "HYP_AMBIGUOUS"
                        break
                    continue
                if bars_elapsed_since_signal >= expiry_bars:
                    new_status = "HYP_EXPIRED_UNFILLED"
                    break
                continue

            # Phase 2: Post-entry active trade evaluation (bars strictly after trigger)
            if trigger_bt is not None and t <= int(trigger_bt):
                continue

            if side == "BUY":
                fav = (hi - entry) / risk
                adv = (entry - lo) / risk
            else:
                fav = (entry - lo) / risk
                adv = (hi - entry) / risk
            mfe_r = max(mfe_r, round(fav, 2))
            mae_r = max(mae_r, round(adv, 2))

            # Same-bar SL and TP hit: ambiguous intra-bar path -> NEVER count as missed winner
            if hit_sl and hit_tp:
                new_status = "HYP_AMBIGUOUS"
                break
            if hit_sl:
                new_status = "HYP_LOSS_SL"
                break
            if hit_tp:
                new_status = "HYP_WIN_TP1"
                break

        if new_status in ("HYP_PENDING_ENTRY", "HYP_ENTRY_TRIGGERED"):
            if not entry_triggered and len(future_idxs) >= expiry_bars:
                new_status = "HYP_EXPIRED_UNFILLED"
            elif entry_triggered and len(future_idxs) >= max_h:
                new_status = "HYP_UNRESOLVED"

        rec["entry_triggered"] = bool(entry_triggered)
        rec["entry_trigger_bar_time"] = trigger_bt
        rec["status"] = new_status
        rec["mfe_r"] = round(mfe_r, 2)
        rec["mae_r"] = round(mae_r, 2)
        rec["bars_checked"] = min(len(future_idxs), max_h)
        rec["evaluated_at"] = int(time.time())
        changed = True

    if changed:
        _save_log(path, rows)
    return rows


def compute_missed_opportunity_summary(log_path=None):
    """Aggregate hypothetical outcomes across all two-phase terminal and active statuses."""
    path = log_path or DEFAULT_MISSED_LOG
    rows = _load_log(path)
    missed_w = [r for r in rows if r.get("status") == "HYP_WIN_TP1"]
    avoided_l = [r for r in rows if r.get("status") == "HYP_LOSS_SL"]
    expired_u = [r for r in rows if r.get("status") == "HYP_EXPIRED_UNFILLED"]
    invalid_pre = [r for r in rows if r.get("status") == "HYP_INVALIDATED_BEFORE_ENTRY"]
    ambig = [r for r in rows if r.get("status") == "HYP_AMBIGUOUS"]
    unres = [r for r in rows if r.get("status") == "HYP_UNRESOLVED"]
    pending_e = [r for r in rows if r.get("status") == "HYP_PENDING_ENTRY"]
    triggered_e = [r for r in rows if r.get("status") == "HYP_ENTRY_TRIGGERED"]

    decided = len(missed_w) + len(avoided_l)
    filter_prec = round((len(avoided_l) / decided) * 100.0, 1) if decided > 0 else None
    missed_rate = round((len(missed_w) / decided) * 100.0, 1) if decided > 0 else None

    by_reason = {}
    for r in rows:
        for rsn in (r.get("rejection_reasons") or ["UNSPECIFIED"])[:2]:
            key = str(rsn)[:60]
            slot = by_reason.setdefault(
                key, {"total": 0, "missed_winners": 0, "avoided_losers": 0, "ambiguous": 0, "expired_unfilled": 0}
            )
            slot["total"] += 1
            st = r.get("status")
            if st == "HYP_WIN_TP1":
                slot["missed_winners"] += 1
            elif st == "HYP_LOSS_SL":
                slot["avoided_losers"] += 1
            elif st == "HYP_AMBIGUOUS":
                slot["ambiguous"] += 1
            elif st == "HYP_EXPIRED_UNFILLED":
                slot["expired_unfilled"] += 1

    return {
        "hypothetical_only": True,
        "total_tracked": len(rows),
        "missed_winners": len(missed_w),
        "avoided_losers": len(avoided_l),
        "expired_unfilled": len(expired_u),
        "invalidated_before_entry": len(invalid_pre),
        "ambiguous": len(ambig),
        "unresolved": len(unres),
        "pending_entry": len(pending_e),
        "entry_triggered": len(triggered_e),
        "filter_precision_pct": filter_prec,
        "missed_opportunity_rate_pct": missed_rate,
        "by_reason": by_reason,
        "recent_items": rows[-10:][::-1],
        "note": (
            "Hypothetical two-phase diagnostics ONLY (LIMIT fills required before outcome tracking; "
            "same-bar SL/TP collisions marked HYP_AMBIGUOUS and never counted as missed winners)."
        ),
    }
