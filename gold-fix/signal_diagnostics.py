"""
Signal Diagnostics Journal (v7.7)
Har signal (approved / wait / blocked, auto ya manual) ki poori detail logs/ mein save hoti hai:
  logs/signal_diagnostics.csv   - ek row per event (SIGNAL / EXECUTION / OUTCOME), Excel mein khulti hai
  logs/signal_diagnostics.jsonl - wahi events + agents ki poori detail (JSON)
  logs/diag_tracking.json       - abhi track ho rahe signals (outcome ke liye)
Yeh module trading decision ko KABHI nahi badalta. Har function failsafe hai (error par sirf warning).
"""
import csv
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone

import gold_config as cfg

HERE = os.path.dirname(os.path.abspath(__file__))
_lock = threading.RLock()
_seen = set()          # (signal_id, state) jo is session mein likh chuke
_seen_loaded_for = None
PKT = timezone(timedelta(hours=5))

FIELDS = [
    "event", "signal_id", "logged_utc", "logged_pkt", "broker_time", "broker_offset_h", "offset_known",
    "origin", "state", "approved", "session", "in_killzone", "dow", "side", "grade", "plan_type", "order_type",
    "sweep_bar_utc", "sweep_age_min", "entry", "sl", "tp1", "tp2", "sl_usd", "sl_atr_h1", "sl_atr_m5",
    "atr_h1", "atr_m5", "spread", "trend_4h", "htf_aligned", "daily_bias", "d1_aligned", "range_pos_1h_pct",
    "pd_zone_ok", "major_liquidity", "a1_pass", "a1_reason", "a2_pass", "a2_reason", "a3_tradable", "a3_reason",
    "a4_pass", "a4_reason", "net_rr", "lessons_block", "lessons_warn", "blocked_reasons", "lot", "risk_usd",
    "balance", "equity", "executed", "ticket", "fill_price", "slippage", "exec_error",
    "result", "exit_price", "r_mult", "mfe_r", "mae_r", "minutes_to_exit", "tp_after_sl", "outcome_basis",
]


def _enabled(source=None):
    return getattr(cfg, "SIGNAL_DIAG_ENABLED", True) and not getattr(source, "diag_disabled", False)


def _dir():
    d = getattr(cfg, "SIGNAL_DIAG_DIR", None) or os.path.join(HERE, "logs")
    os.makedirs(d, exist_ok=True)
    return d


def paths():
    d = _dir()
    return (os.path.join(d, "signal_diagnostics.csv"), os.path.join(d, "signal_diagnostics.jsonl"),
            os.path.join(d, "diag_tracking.json"))


def _warn(msg):
    try:
        print(f"[DIAG WARN] {msg}", flush=True)
    except Exception:
        pass


def _rotate(path):
    """File SIGNAL_DIAG_MAX_MB se bari ho to .1, .2 ... (max SIGNAL_DIAG_BACKUPS) - disk bounded."""
    try:
        if not os.path.exists(path) or os.path.getsize(path) < float(getattr(cfg, "SIGNAL_DIAG_MAX_MB", 5)) * 1e6:
            return
        n = int(getattr(cfg, "SIGNAL_DIAG_BACKUPS", 3))
        for i in range(n, 0, -1):
            src = f"{path}.{i - 1}" if i > 1 else path
            if os.path.exists(src):
                os.replace(src, f"{path}.{i}")
    except Exception as e:
        _warn(f"rotate fail: {e}")


def _append(row, detail=None):
    csv_p, jsonl_p, _ = paths()
    with _lock:
        _rotate(csv_p)
        _rotate(jsonl_p)
        new = not os.path.exists(csv_p)
        with open(csv_p, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in FIELDS})
        with open(jsonl_p, "a", encoding="utf-8") as f:
            f.write(json.dumps({**row, "detail": detail or {}}, default=str) + "\n")


def _load_seen():
    global _seen_loaded_for
    csv_p = paths()[0]
    if _seen_loaded_for == csv_p:
        return
    _seen.clear()
    _seen_loaded_for = csv_p
    try:
        with open(csv_p, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                _seen.add((r.get("event"), r.get("signal_id"), r.get("state")))
    except FileNotFoundError:
        pass


def _atr(r, n=14):
    try:
        h, l, c = r["high"], r["low"], r["close"]
        trs = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
        trs = trs[-n:]
        return sum(trs) / len(trs) if trs else None
    except Exception:
        return None


def _rnd(x, d=2):
    try:
        return round(float(x), d)
    except (TypeError, ValueError):
        return None


def _times(source, now=None):
    now = now or datetime.now(timezone.utc)
    off = int(getattr(source, "broker_offset_sec", 0) or 0)
    return now, {"logged_utc": now.strftime("%Y-%m-%d %H:%M:%S"),
                 "logged_pkt": now.astimezone(PKT).strftime("%Y-%m-%d %H:%M:%S"),
                 "broker_time": (now + timedelta(seconds=off)).strftime("%Y-%m-%d %H:%M:%S"),
                 "broker_offset_h": round(off / 3600, 2), "offset_known": getattr(source, "broker_offset_known", None)}


def state_of(res):
    if res.get("approved"):
        return "APPROVED"
    return "BLOCKED" if res.get("hard_failures") else "WAIT"


def build_signal_row(res, source, now=None, origin="scan"):
    r1, r2, r3, r4 = (res.get(k) or {} for k in ("agent_1", "agent_2", "agent_3", "agent_4"))
    side = res.get("side")
    now, t = _times(source, now)
    sess = r1.get("session") or {}
    sweep_t = r3.get("sweep_bar_time")
    atr_h1 = r3.get("atr_1h") or r4.get("atr_1h")
    atr_m5 = None
    try:
        atr_m5 = _atr(source.get_rates("M5", 30))
    except Exception:
        pass
    entry, sl = r4.get("entry"), r4.get("sl")
    sl_usd = abs(entry - sl) if entry and sl else None
    trend = r3.get("trend_4h")
    d1 = (r3.get("daily_bias") or {}).get("daily_bias") if isinstance(r3.get("daily_bias"), dict) else None
    want = "BULL" if side == "BUY" else "BEAR"
    acct = {}
    try:
        acct = source.get_account() or {}
    except Exception:
        pass
    spread = r4.get("spread")
    if spread is None:
        try:
            tk = source.get_tick() or {}
            spread = tk["ask"] - tk["bid"]
        except Exception:
            pass
    lessons = res.get("lessons") or {}
    a3_reason = "; ".join(x for x in [None if r3.get("trend_ok", True) else f"4H {trend}",
                                       None if r3.get("zone_ok", True) else f"zone {r3.get('range_pos_1h_pct')}%",
                                       None if r3.get("sweep_reclaimed") else r3.get("sweep_reason"),
                                       None if r3.get("mss_confirmed") else r3.get("mss_reason"),
                                       r3.get("data_reason")] if x)
    row = {
        "event": "SIGNAL", "signal_id": res.get("key"), **t, "origin": origin, "state": state_of(res),
        "approved": bool(res.get("approved")), "session": sess.get("name"), "in_killzone": sess.get("in_killzone"),
        "dow": now.strftime("%a"), "side": side, "grade": res.get("grade"), "plan_type": r4.get("plan_type"),
        "order_type": r4.get("order_type"),
        "sweep_bar_utc": datetime.fromtimestamp(sweep_t, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if sweep_t else None,
        "sweep_age_min": _rnd((now.timestamp() - sweep_t) / 60, 0) if sweep_t else None,
        "entry": entry, "sl": sl, "tp1": r4.get("tp1"), "tp2": r4.get("tp2"), "sl_usd": _rnd(sl_usd),
        "sl_atr_h1": _rnd(sl_usd / atr_h1) if sl_usd and atr_h1 else None,
        "sl_atr_m5": _rnd(sl_usd / atr_m5) if sl_usd and atr_m5 else None,
        "atr_h1": _rnd(atr_h1), "atr_m5": _rnd(atr_m5), "spread": _rnd(spread),
        "trend_4h": trend, "htf_aligned": (trend == want) if trend else None,
        "daily_bias": d1, "d1_aligned": (d1 == want) if d1 else None,
        "range_pos_1h_pct": r3.get("range_pos_1h_pct"), "pd_zone_ok": r3.get("zone_ok"),
        "major_liquidity": r3.get("major_liquidity"),
        "a1_pass": r1.get("passed"), "a1_reason": f"{sess.get('reason')} | {(r1.get('macro_news') or {}).get('reason')}",
        "a2_pass": r2.get("usd_gate_pass"), "a2_reason": r2.get("status_reason"),
        "a3_tradable": r3.get("tradable"), "a3_reason": a3_reason or ("OK " + str(r3.get("grade"))),
        "a4_pass": r4.get("risk_pass"), "a4_reason": r4.get("status_reason"), "net_rr": r4.get("net_rr_tp1"),
        "lessons_block": "; ".join(lessons.get("block") or []),
        "lessons_warn": "; ".join((lessons.get("warn") or []) + (lessons.get("flip") or [])),
        "blocked_reasons": "; ".join((res.get("hard_failures") or []) + (res.get("confirm_failures") or [])),
        "lot": r4.get("lot"), "risk_usd": r4.get("risk_usd"),
        "balance": acct.get("balance", r4.get("balance")), "equity": acct.get("equity"), "executed": False,
    }
    return row


def record_audit(res, source, now=None, origin="scan"):
    """audit_trade_setup ka nateeja log karo - sirf jab setup (sweep) maujood ho, aur har (id, state) ek dafa."""
    try:
        if not _enabled(source) or not res or not res.get("key"):
            return None
        if (res.get("state_machine_10") or {}).get("duplicate_blocked"):
            return None
        r3 = res.get("agent_3") or {}
        if not r3.get("data_ok") or r3.get("sweep_bar_time") is None:
            return None
        st = state_of(res)
        with _lock:
            _load_seen()
            k = ("SIGNAL", res["key"], st)
            if k in _seen:
                return None
            row = build_signal_row(res, source, now, origin)
            _append(row, {"provider": getattr(source, "provider", getattr(source, "data_quality", "unknown")),
                          "feed_classification": getattr(source, "feed_classification", None),
                          "agent_1": res.get("agent_1"), "agent_2": res.get("agent_2"),
                          "agent_3": {kk: v for kk, v in r3.items() if kk != "liquidity_levels"},
                          "agent_4": res.get("agent_4"), "lessons": res.get("lessons"),
                          "hard": res.get("hard_failures"), "confirm": res.get("confirm_failures"),
                          "data_quality_block": res.get("data_quality_block")})
            _seen.add(k)
            _track(row)
        return row
    except Exception as e:
        _warn(f"record_audit fail: {e}")
        return None


def record_execution(signal_id, side, origin, exec_res, a4=None, requested_price=None, source=None):
    try:
        if not _enabled(source):
            return None
        a4 = a4 or {}
        now, t = _times(source)
        fill = (exec_res or {}).get("price")
        req = requested_price if requested_price is not None else a4.get("entry")
        slip = None
        if fill is not None and req is not None and not (exec_res or {}).get("pending"):
            slip = round((float(fill) - float(req)) * (1 if side == "BUY" else -1), 2)  # + = bura fill
        ok = bool((exec_res or {}).get("success"))
        row = {"event": "EXECUTION", "signal_id": signal_id, **t, "origin": origin, "side": side,
               "state": "EXECUTED" if ok else "EXEC_FAILED", "plan_type": a4.get("plan_type"),
               "order_type": a4.get("order_type"), "entry": a4.get("entry"), "sl": a4.get("sl"),
               "tp1": a4.get("tp1"), "tp2": a4.get("tp2"), "lot": (exec_res or {}).get("volume") or a4.get("lot"),
               "risk_usd": a4.get("risk_usd"), "executed": ok, "ticket": (exec_res or {}).get("order"),
               "fill_price": fill, "slippage": slip, "exec_error": None if ok else (exec_res or {}).get("error")}
        with _lock:
            _append(row)
            if ok:
                tr = _load_tracking()
                key = signal_id or f"{side}:exec{int(now.timestamp())}"
                cur = tr.get(key) or {"signal_id": key, "side": side, "ts": now.timestamp(),
                                      "entry": a4.get("entry"), "sl": a4.get("sl"), "tp1": a4.get("tp1"), "tp2": a4.get("tp2"),
                                      "order_type": a4.get("order_type")}
                cur.update({"executed": True, "ticket": row["ticket"]})
                if fill and not (exec_res or {}).get("pending"):
                    cur["entry"], cur["order_type"], cur["ts"] = float(fill), "MARKET", now.timestamp()
                tr[key] = cur
                _save_tracking(tr)
        return row
    except Exception as e:
        _warn(f"record_execution fail: {e}")
        return None


def record_rejection(side, origin, error, source=None, signal_id=None):
    try:
        if not _enabled(source):
            return None
        _, t = _times(source)
        row = {"event": "EXECUTION", "signal_id": signal_id, **t, "origin": origin, "side": side,
               "state": "REJECTED", "executed": False, "exec_error": error}
        _append(row)
        return row
    except Exception as e:
        _warn(f"record_rejection fail: {e}")
        return None


# ---------------- outcome tracking ----------------
def _load_tracking():
    try:
        with open(paths()[2], encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_tracking(tr):
    p = paths()[2]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tr, f, default=str)
    os.replace(tmp, p)


def _track(row):
    if not row.get("entry") or not row.get("sl") or not row.get("tp1"):
        return
    tr = _load_tracking()
    if row["signal_id"] in tr:
        return
    if len(tr) >= int(getattr(cfg, "SIGNAL_DIAG_MAX_TRACKED", 300)):
        oldest = min(tr, key=lambda k: tr[k].get("ts", 0))
        tr.pop(oldest, None)
    tr[row["signal_id"]] = {"signal_id": row["signal_id"], "side": row["side"],
                            "ts": datetime.strptime(row["logged_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp(),
                            "entry": float(row["entry"]), "sl": float(row["sl"]), "tp1": float(row["tp1"]),
                            "tp2": float(row["tp2"]) if row.get("tp2") else None, "order_type": row.get("order_type"),
                            "state": row.get("state"), "executed": False, "ticket": None}
    _save_tracking(tr)


def simulate_outcome(t, m5, horizon_h):
    """M5 candles par: pehle SL ya TP1 (same candle = SL, conservative). TP1 ke baad TP2 ya entry tak dekhte hain."""
    side, entry, sl, tp1 = t["side"], float(t["entry"]), float(t["sl"]), float(t["tp1"])
    R = abs(entry - sl)
    if R <= 0:
        return None
    sgn = 1 if side == "BUY" else -1
    end_ts = t["ts"] + horizon_h * 3600
    filled = (t.get("order_type") != "LIMIT")
    mfe = mae = 0.0
    res = None
    last_close, last_t = None, None
    for ti, h, l, c in zip(m5["time"], m5["high"], m5["low"], m5["close"]):
        if ti + 300 <= t["ts"]:
            continue
        if ti > end_ts:
            break
        last_close, last_t = c, ti
        if res is None:
            if not filled:
                if (side == "BUY" and l <= entry) or (side == "SELL" and h >= entry):
                    filled = True
                else:
                    continue
            fav = (h - entry) if side == "BUY" else (entry - l)
            adv = (entry - l) if side == "BUY" else (h - entry)
            mfe, mae = max(mfe, fav / R), max(mae, adv / R)
            if adv >= R:
                res = {"result": "SL", "exit_price": sl, "r_mult": -1.0, "exit_ts": ti + 300, "tp_after_sl": False}
            elif fav >= abs(tp1 - entry):
                res = {"result": "TP1", "exit_price": tp1, "r_mult": round(abs(tp1 - entry) / R, 2), "exit_ts": ti + 300}
        elif res["result"] == "SL" and not res["tp_after_sl"]:
            if (side == "BUY" and h >= tp1) or (side == "SELL" and l <= tp1):
                res["tp_after_sl"] = True
    if res is None:
        if not filled:
            if last_t is not None and last_t >= end_ts - 300:
                return {"result": "NOT_FILLED", "r_mult": 0.0, "mfe_r": 0.0, "mae_r": 0.0, "exit_ts": end_ts}
            return None
        if last_t is None or last_t < end_ts - 300:
            return None  # abhi waqt baqi hai
        return {"result": "TIMEOUT", "exit_price": last_close, "r_mult": round((last_close - entry) * sgn / R, 2),
                "mfe_r": round(mfe, 2), "mae_r": round(mae, 2), "exit_ts": end_ts}
    if res["result"] == "SL" and (last_t is None or last_t < end_ts - 300) and not res["tp_after_sl"]:
        res["tp_after_sl"] = None  # horizon poora nahi hua - abhi pata nahi
    res.update({"mfe_r": round(mfe, 2), "mae_r": round(mae, 2)})
    return res


def update_outcomes(source, now=None):
    """Har scan par: track ho rahe signals ka outcome M5 candles se. Executed ho to bhi price-based (basis likha jata hai)."""
    try:
        if not _enabled(source):
            return 0
        with _lock:
            tr = _load_tracking()
            if not tr:
                return 0
            horizon = float(getattr(cfg, "SIGNAL_DIAG_TRACK_HOURS", 24))
            m5 = source.get_rates("M5", int(getattr(cfg, "SIGNAL_DIAG_M5_BARS", 600)))
            if not m5 or not m5.get("time"):
                return 0
            open_tickets = None
            try:
                if hasattr(source, "get_open_positions"):
                    open_tickets = {p.get("ticket") for p in (source.get_open_positions() or [])}
            except Exception:
                pass
            done = 0
            now_ts = (now or datetime.now(timezone.utc)).timestamp()
            for sid, t in list(tr.items()):
                out = simulate_outcome(t, m5, horizon)
                if out is None and now_ts - t["ts"] > (horizon + 48) * 3600:
                    out = {"result": "NO_DATA"}
                if out is None:
                    continue
                if out.get("result") == "SL" and out.get("tp_after_sl") is None and now_ts < t["ts"] + horizon * 3600:
                    continue  # SL ke baad TP dekhne ke liye horizon tak ruko
                if t.get("executed") and open_tickets is not None and t.get("ticket") in open_tickets and out["result"] in ("TIMEOUT",):
                    continue
                _, tm = _times(source, now)
                exit_ts = out.get("exit_ts")
                row = {"event": "OUTCOME", "signal_id": sid, **tm, "side": t["side"], "state": t.get("state"),
                       "entry": t["entry"], "sl": t["sl"], "tp1": t["tp1"], "tp2": t.get("tp2"),
                       "executed": bool(t.get("executed")), "ticket": t.get("ticket"),
                       "result": out.get("result"), "exit_price": out.get("exit_price"), "r_mult": out.get("r_mult"),
                       "mfe_r": out.get("mfe_r"), "mae_r": out.get("mae_r"),
                       "minutes_to_exit": round((exit_ts - t["ts"]) / 60) if exit_ts else None,
                       "tp_after_sl": out.get("tp_after_sl"),
                       "outcome_basis": ("price_sim_executed" if t.get("executed") else "virtual")}
                _append(row)
                tr.pop(sid, None)
                done += 1
            _save_tracking(tr)
            return done
    except Exception as e:
        _warn(f"update_outcomes fail: {e}")
        return 0


def recent(n=20):
    try:
        with open(paths()[0], encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return rows[-n:]
    except Exception:
        return []


def norm_reason(s):
    return re.sub(r"(?<![A-Za-z])-?\d+(?:\.\d+)?(?![A-Za-z\d])", "#", s or "").strip()[:90]
