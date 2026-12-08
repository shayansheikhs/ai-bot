"""Auto-learning: har signal ke features save, trade band hone par trade_log/loss_log mein likhna."""
import csv, json, os
HERE = os.path.dirname(os.path.abspath(__file__))
FEAT_FILE = os.path.join(HERE, "signal_features.csv")
TRADE_LOG = os.path.join(HERE, "trade_features_log.csv")
LOSS_LOG = os.path.join(HERE, "loss_log.csv")
COLS = ["key", "side", "pkt_hour", "with_d1", "with_h4", "sweep", "disp_atr", "fill_delay", "lessons_warn", "lessons_block"]


def _append(path, cols, row):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)


def save_signal_features(key, side, lessons, path=None):
    if not key:
        return
    f = dict(lessons.get("features") or {})
    f.update(key=key, side=side, lessons_warn=" | ".join(lessons.get("warn", [])), lessons_block=" | ".join(lessons.get("block", [])))
    _append(path or FEAT_FILE, COLS, f)


def _features_for(key, path=None):
    p = path or FEAT_FILE
    if not key or not os.path.exists(p):
        return None
    hit = None
    with open(p, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("key") == key:
                hit = r
    return hit


import gold_config as cfg

def _r_map():
    tp1_r = float(getattr(cfg, "TP1_R", 2.5))
    tp2_r = float(getattr(cfg, "TP2_R", 4.0))
    return {
        "WIN_TP2": tp2_r,
        "WIN_TP1_BE": round(tp1_r * 0.5, 2),
        "WIN_TP1_SL": round(tp1_r * 0.5 - 0.5, 2),
        "WIN_TP1": round(tp1_r * 0.5, 2),
        "BREAKEVEN": 0.0,
        "LOSS_SL": -1.0,
    }

R_MAP = _r_map()


def record_outcome(journal_row, status, feat_path=None, trade_log=None, loss_log=None):
    rmap = _r_map()
    if status not in rmap:
        return False
    f = _features_for(journal_row.get("key"), feat_path)
    if not f:
        return False
    row = dict(f); row.update(ts_utc=journal_row.get("ts_utc"), status=status, R=rmap[status],
                              entry=journal_row.get("entry"), sl=journal_row.get("sl"))
    cols = ["ts_utc"] + COLS + ["entry", "sl", "status", "R"]
    _append(trade_log or TRADE_LOG, cols, row)
    if status == "LOSS_SL":
        _append(loss_log or LOSS_LOG, cols, row)
    return True


def analyze_learning_patterns(trade_log=None):
    """
    Analyze winning/losing trades, false breakouts, late entries, session/spread/regime weaknesses
    WITHOUT automatically modifying any production strategy parameters.
    """
    path = trade_log or TRADE_LOG
    if not os.path.exists(path):
        return {"available": False, "n": 0, "recommendations": ["Insufficient logged trades for pattern learning."], "auto_apply": False}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception as e:
        return {"available": False, "n": 0, "recommendations": [f"Trade log read error: {e}"], "auto_apply": False}

    n = len(rows)
    if n == 0:
        return {"available": False, "n": 0, "recommendations": ["No closed trades recorded yet."], "auto_apply": False}

    by_hour = {}
    late_losses = 0
    weak_disp_losses = 0
    wins = losses = 0
    for r in rows:
        try:
            rv = float(r.get("R") or 0.0)
        except Exception:
            rv = 0.0
        if rv > 0:
            wins += 1
        elif rv < 0:
            losses += 1
        hr = str(r.get("pkt_hour") or "UNK")
        by_hour.setdefault(hr, []).append(rv)
        try:
            fd = float(r.get("fill_delay") or 0.0)
            if fd >= 4 and rv < 0:
                late_losses += 1
        except Exception:
            pass
        try:
            da = float(r.get("disp_atr") or 1.0)
            if da < 0.30 and rv < 0:
                weak_disp_losses += 1
        except Exception:
            pass

    recs = []
    if late_losses >= 2:
        recs.append(f"Late-entry failures detected ({late_losses} losses after >=4 bar delay): consider tighter signal expiry after walk-forward review.")
    if weak_disp_losses >= 2:
        recs.append(f"Weak-displacement failures detected ({weak_disp_losses} losses with disp < 0.30x ATR): test stricter displacement threshold in research.")
    weak_hours = [h for h, vals in by_hour.items() if len(vals) >= 3 and sum(vals) < -1.5]
    if weak_hours:
        recs.append(f"Session/hour weakness at PKT hour(s) {', '.join(weak_hours)}: schedule OOS session holdout check.")
    if not recs:
        recs.append("No systematic failure cluster found above minimum sample thresholds.")

    return {
        "available": True,
        "n": n,
        "wins": wins,
        "losses": losses,
        "auto_apply": False,
        "requires_manual_approval": True,
        "recommendations": recs,
    }


def propose_parameter_change(strategy_id, version, diff, rationale, oos_metrics=None, db_path=None):
    """
    Record a versioned parameter proposal strictly as PENDING_MANUAL_APPROVAL.
    Never mutates production gold_config.py or config.yaml automatically!
    """
    import db_store
    from datetime import datetime, timezone
    conn = db_store._connect(db_path)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        conn.execute(
            """
            INSERT INTO proposed_param_changes
            (ts_utc, strategy_id, version, diff_json, rationale, oos_metrics_json, auto_applied, status)
            VALUES (?, ?, ?, ?, ?, ?, 0, 'PENDING_MANUAL_APPROVAL')
            """,
            (ts, str(strategy_id), str(version), json.dumps(diff or {}), str(rationale), json.dumps(oos_metrics or {})),
        )
        conn.commit()
    finally:
        conn.close()
    return {"strategy_id": strategy_id, "version": version, "auto_applied": False, "status": "PENDING_MANUAL_APPROVAL"}
