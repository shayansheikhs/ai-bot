"""
performance_tracker.py - Unified Self-Learning, Per-Setup Attribution & Rolling Edge-Decay Monitor (v4.0)
Reads signals_log.csv and tracks closed outcomes cleanly without synthetic unit-test contamination.
"""
import csv
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TZ_NY = ZoneInfo("America/New_York")

HERE = os.path.dirname(os.path.abspath(__file__))
SIGNALS_CSV = os.path.join(HERE, "signals_log.csv")
V3_LEARNING_LOG = os.path.join(HERE, "v3_learning_outcomes.csv")
LOSS_LOG = os.path.join(HERE, "loss_log.csv")

V3_LOG_FIELDS = [
    "ts_utc",
    "key",
    "side",
    "grade",
    "entry",
    "sl",
    "tp1",
    "tp2",
    "status",
    "r_multiple",
    "pnl_usd_001",
    "reason",
]


def _safe_float(val, default=0.0):
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _is_ignored_status(status):
    st = (status or "").strip().upper()
    if not st:
        return True
    if st in ("ACTIVE", "PENDING_LIMIT", "SIGNAL", "EXPIRED", "MISSED_USER"):
        return True
    if st.startswith(("DUPLICATE", "SKIPPED", "CANCELLED")):
        return True
    return False


def _classify_outcome(row):
    """Return ('WIN'|'LOSS'|'BE', r_multiple, pnl_usd_001) or None if ignored/invalid."""
    st = (row.get("status") or "").strip().upper()
    if _is_ignored_status(st):
        return None

    entry = _safe_float(row.get("entry"), 0.0)
    sl = _safe_float(row.get("sl"), 0.0)
    tp1 = _safe_float(row.get("tp1"), 0.0)
    tp2 = _safe_float(row.get("tp2"), 0.0)
    risk = abs(entry - sl)
    if risk <= 0.0:
        return None

    if st == "LOSS_SL" or st.startswith("LOSS"):
        r_mult = -1.0
        outcome = "LOSS"
    elif st in ("BREAKEVEN", "BE"):
        r_mult = 0.0
        outcome = "BE"
    elif st.startswith("WIN"):
        outcome = "WIN"
        if st in ("WIN_TP2", "WIN_TP2_TRAIL"):
            r_mult = abs(tp2 - entry) / risk if tp2 > 0 else 2.5
            r_mult = min(max(r_mult, 0.5), 6.0)
        else:
            r_mult = abs(tp1 - entry) / risk if tp1 > 0 else 1.5
            r_mult = min(max(r_mult, 0.2), 6.0)
    else:
        return None

    r_mult = round(r_mult, 2)
    pnl_usd_001 = round(r_mult * risk, 2)
    return outcome, r_mult, pnl_usd_001


def _compute_group_metrics(trades):
    n = len(trades)
    wins = sum(1 for t in trades if t["outcome"] == "WIN")
    losses = sum(1 for t in trades if t["outcome"] == "LOSS")
    gross_win_r = sum(t["r_multiple"] for t in trades if t["r_multiple"] > 0)
    gross_loss_r = abs(sum(t["r_multiple"] for t in trades if t["r_multiple"] < 0))
    total_r = round(sum(t["r_multiple"] for t in trades), 2)
    expectancy_r = round(total_r / n, 3) if n > 0 else 0.0
    net_usd_001 = round(sum(t["pnl_usd_001"] for t in trades), 2)
    if gross_loss_r > 0:
        pf = round(gross_win_r / gross_loss_r, 2)
    elif gross_win_r > 0:
        pf = 99.0
    else:
        pf = 0.0
    win_rate = round((wins / n) * 100.0, 1) if n > 0 else 0.0
    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": win_rate,
        "profit_factor": pf,
        "total_r": total_r,
        "expectancy_r": expectancy_r,
        "net_usd_001": net_usd_001,
    }


def compute_performance_report(csv_path=None, rolling_window=15):
    """
    Analyze closed trades in signals_log.csv and produce overall stats, per-setup
    attribution, side breakdown, rolling edge-decay status, and learned insights.
    """
    path = csv_path or SIGNALS_CSV
    closed = []
    if os.path.exists(path):
        try:
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    res = _classify_outcome(row)
                    if not res:
                        continue
                    outcome, r_mult, pnl_usd = res
                    grade = (row.get("grade") or "UNKNOWN").strip().upper()
                    side = (row.get("side") or "UNKNOWN").strip().upper()
                    reason = (row.get("reason") or "").strip()
                    regime = (row.get("regime") or "UNRECORDED").strip().upper()
                    if "M5" in grade or "M5" in reason:
                        tf_tag = "M5"
                    elif "STAIR" in grade or "M15" in reason or "CONTINUATION" in grade or "PULLBACK" in grade:
                        tf_tag = "M15"
                    else:
                        tf_tag = "MULTI_TF"
                    closed.append(
                        {
                            "ts_utc": (row.get("ts_utc") or "").strip(),
                            "key": (row.get("key") or "").strip(),
                            "side": side,
                            "grade": grade,
                            "tf_tag": tf_tag,
                            "regime": regime,
                            "status": (row.get("status") or "").strip().upper(),
                            "outcome": outcome,
                            "r_multiple": r_mult,
                            "pnl_usd_001": pnl_usd,
                        }
                    )
        except Exception:
            closed = []

    overall_base = _compute_group_metrics(closed)
    # Drawdown & current loss streak
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for t in closed:
        equity += t["r_multiple"]
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd

    cur_streak = 0
    for t in reversed(closed):
        if t["outcome"] == "LOSS":
            cur_streak += 1
        elif t["outcome"] == "WIN":
            break

    win_rs = [t["r_multiple"] for t in closed if t["r_multiple"] > 0]
    avg_rr = round(sum(win_rs) / len(win_rs), 2) if win_rs else 0.0
    sample_reliable = overall_base["n"] >= 30
    sample_note = (
        f"Statistically meaningful sample ({overall_base['n']} closed trades)."
        if sample_reliable
        else f"Small sample ({overall_base['n']} < 30 trades): do not treat stats as statistically conclusive yet."
    )

    overall = {
        "total_closed": overall_base["n"],
        "wins": overall_base["wins"],
        "losses": overall_base["losses"],
        "win_rate_pct": overall_base["win_rate_pct"],
        "profit_factor": overall_base["profit_factor"],
        "total_r": overall_base["total_r"],
        "expectancy_r": overall_base["expectancy_r"],
        "avg_rr": avg_rr,
        "net_usd_001": overall_base["net_usd_001"],
        "max_drawdown_r": round(max_dd, 2),
        "current_loss_streak": cur_streak,
        "sample_reliable": sample_reliable,
        "sample_note": sample_note,
    }

    # Per-setup attribution
    by_setup_groups = {}
    for t in closed:
        by_setup_groups.setdefault(t["grade"], []).append(t)

    by_setup = {}
    top_setups = []
    underperforming_setups = []
    for grade, grp in sorted(by_setup_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        m = _compute_group_metrics(grp)
        if m["n"] >= 2 and m["profit_factor"] >= 1.50:
            tag = "TOP_PERFORMER"
            top_setups.append(f"{grade} (Win {m['win_rate_pct']}%, PF {m['profit_factor']}, {m['total_r']:+.2f}R)")
        elif m["n"] >= 3 and m["profit_factor"] < 0.85:
            tag = "UNDERPERFORMING"
            underperforming_setups.append(f"{grade} (Win {m['win_rate_pct']}%, PF {m['profit_factor']}, {m['total_r']:+.2f}R)")
        else:
            tag = "NEUTRAL"
        m["tag"] = tag
        by_setup[grade] = m

    # Per-side attribution
    by_side = {}
    for side in ("BUY", "SELL"):
        grp = [t for t in closed if t["side"] == side]
        if grp:
            by_side[side] = _compute_group_metrics(grp)

    # Per-session attribution (DST-aware NY session)
    by_session_groups = {}
    for t in closed:
        sess_lbl = "UNKNOWN"
        try:
            dt_u = datetime.strptime(t["ts_utc"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            m_ny = dt_u.astimezone(TZ_NY).hour * 60 + dt_u.astimezone(TZ_NY).minute
            if m_ny >= 18 * 60 or m_ny < 2 * 60:
                sess_lbl = "ASIAN"
            elif 2 * 60 <= m_ny < 8 * 60:
                sess_lbl = "LONDON"
            elif 8 * 60 <= m_ny < 12 * 60:
                sess_lbl = "OVERLAP"
            elif 12 * 60 <= m_ny < 17 * 60:
                sess_lbl = "NEW_YORK"
            else:
                sess_lbl = "OFF_SESSION"
        except Exception:
            pass
        by_session_groups.setdefault(sess_lbl, []).append(t)
    by_session = {k: _compute_group_metrics(v) for k, v in sorted(by_session_groups.items())}

    # Per-timeframe & Per-regime attribution
    by_tf_groups = {}
    by_reg_groups = {}
    for t in closed:
        by_tf_groups.setdefault(t.get("tf_tag", "MULTI_TF"), []).append(t)
        by_reg_groups.setdefault(t.get("regime", "UNRECORDED"), []).append(t)
    by_timeframe = {k: _compute_group_metrics(v) for k, v in sorted(by_tf_groups.items())}
    by_regime = {k: _compute_group_metrics(v) for k, v in sorted(by_reg_groups.items())}

    # Rolling edge-decay monitor
    roll_slice = closed[-int(rolling_window):] if rolling_window and closed else []
    roll_base = _compute_group_metrics(roll_slice)
    roll_streak = 0
    for t in reversed(roll_slice):
        if t["outcome"] == "LOSS":
            roll_streak += 1
        elif t["outcome"] == "WIN":
            break

    rolling = {
        "window_n": roll_base["n"],
        "wins": roll_base["wins"],
        "losses": roll_base["losses"],
        "win_rate_pct": roll_base["win_rate_pct"],
        "profit_factor": roll_base["profit_factor"],
        "total_r": roll_base["total_r"],
        "consecutive_losses": roll_streak,
    }

    if rolling["window_n"] < 5:
        drift_status = "INSUFFICIENT_DATA"
        drift_action = "Collect at least 5 closed trades for drift monitoring."
    elif (rolling["window_n"] >= 8 and rolling["profit_factor"] < 0.90) or rolling["consecutive_losses"] >= 4:
        drift_status = "EDGE_DECAY_THROTTLE"
        drift_action = "CAUTION: Rolling PF < 0.90 or 4+ consecutive losses — restrict to 0.01 lot / paper shadow until edge recovers."
    elif rolling["profit_factor"] < 1.25 or rolling["consecutive_losses"] == 3:
        drift_status = "CAUTION"
        drift_action = "Monitor closely: rolling PF below 1.25 target."
    else:
        drift_status = "HEALTHY"
        drift_action = "Edge healthy (rolling PF >= 1.25). Normal 0.01 lot execution."

    insights = []
    if top_setups:
        insights.append("Top setups: " + "; ".join(top_setups))
    if underperforming_setups:
        insights.append("Underperforming setups: " + "; ".join(underperforming_setups))
    insights.append(f"Drift [{drift_status}]: {drift_action}")
    if overall["current_loss_streak"] >= 2:
        insights.append(f"Active loss streak: {overall['current_loss_streak']} consecutive SL(s).")

    return {
        "overall": overall,
        "by_setup": by_setup,
        "by_side": by_side,
        "by_session": by_session,
        "by_timeframe": by_timeframe,
        "by_regime": by_regime,
        "rolling": rolling,
        "drift_status": drift_status,
        "drift_action": drift_action,
        "learned_insights": insights,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _already_logged(path, key, status):
    if not key or not os.path.exists(path):
        return False
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if (r.get("key") or "").strip() == key and (r.get("status") or "").strip().upper() == status:
                    return True
    except Exception:
        return False
    return False


def record_v3_outcome_to_learning(row, new_status, learning_log_path=None, loss_log_path=None):
    """
    Record a closed v3/live trade outcome into v3_learning_outcomes.csv, db_store,
    and (if LOSS_SL) loss_log.csv safely without polluting unit tests.
    """
    if not row or not new_status:
        return False
    row_copy = dict(row)
    row_copy["status"] = new_status
    res = _classify_outcome(row_copy)
    if not res:
        return False
    _, r_mult, pnl_usd = res

    key = (row_copy.get("key") or "").strip()
    st_up = new_status.strip().upper()
    out_path = learning_log_path or V3_LEARNING_LOG

    if not _already_logged(out_path, key, st_up):
        rec = {
            "ts_utc": row_copy.get("ts_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "key": key,
            "side": (row_copy.get("side") or "").upper(),
            "grade": (row_copy.get("grade") or "").upper(),
            "entry": _safe_float(row_copy.get("entry"), 0.0),
            "sl": _safe_float(row_copy.get("sl"), 0.0),
            "tp1": _safe_float(row_copy.get("tp1"), 0.0),
            "tp2": _safe_float(row_copy.get("tp2"), 0.0),
            "status": st_up,
            "r_multiple": r_mult,
            "pnl_usd_001": pnl_usd,
            "reason": row_copy.get("reason") or "",
        }
        try:
            new_file = not os.path.exists(out_path)
            with open(out_path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=V3_LOG_FIELDS, extrasaction="ignore")
                if new_file:
                    w.writeheader()
                w.writerow(rec)
        except Exception:
            pass

    if key:
        try:
            import db_store
            exit_px = _safe_float(row_copy.get("sl") if st_up.startswith("LOSS") else row_copy.get("tp1"), None)
            db_store.record_signal_update(
                key,
                st_up,
                price=exit_px,
                r_at_event=r_mult,
                note=(row_copy.get("reason") or "")[:200],
            )
        except Exception:
            pass

    if st_up == "LOSS_SL":
        try:
            lpath = loss_log_path or LOSS_LOG
            loss_cols = ["ts_utc", "key", "side", "grade", "entry", "sl", "status", "R", "reason"]
            if not _already_logged(lpath, key, st_up):
                new_file = not os.path.exists(lpath)
                with open(lpath, "a", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=loss_cols, extrasaction="ignore")
                    if new_file:
                        w.writeheader()
                    w.writerow(
                        {
                            "ts_utc": row_copy.get("ts_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                            "key": key,
                            "side": (row_copy.get("side") or "").upper(),
                            "grade": (row_copy.get("grade") or "").upper(),
                            "entry": _safe_float(row_copy.get("entry"), 0.0),
                            "sl": _safe_float(row_copy.get("sl"), 0.0),
                            "status": st_up,
                            "R": r_mult,
                            "reason": row_copy.get("reason") or "",
                        }
                    )
        except Exception:
            pass

    return True


if __name__ == "__main__":
    print(json.dumps(compute_performance_report(), indent=2))
