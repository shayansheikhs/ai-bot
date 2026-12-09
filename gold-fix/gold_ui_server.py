#!/usr/bin/env python3
"""
Gold Trading Desk - Auto-Scanner Agent & Web UI Server
Background thread har interval par market scan karta hai aur UI ko live data provide karta hai.
"""
import os
import sys
import time
import json
import csv
import base64
import hmac
import threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone

import gold_config as cfg
import gold_coordinator as coord
import production_policy as pp
import signal_diagnostics as diag
import smc_chart
import mt5_client as mc
from mt5_client import MT5Source, DemoSource, LiveWebSource, SpotWebSource

try:
    import performance_tracker
except Exception:
    performance_tracker = None

_PERF_UI_CACHE = None
_PERF_UI_CACHE_TIME = 0.0
_AUTH_LOCK = threading.Lock()
_AUTH_FAILURES = {}


def _load_dotenv_if_present():
    try:
        import alerts_whatsapp
        return alerts_whatsapp.load_dotenv_file(os.path.join(HERE, ".env"))
    except Exception:
        return 0


def validate_bind_security(host, auth_user, auth_pass):
    """Refuse non-loopback network bind unless HTTP Basic Auth with >= 8 char password is set."""
    h = str(host or "127.0.0.1").strip()
    if h in ("127.0.0.1", "localhost", "::1"):
        return True, None
    u = str(auth_user or "").strip()
    p = str(auth_pass or "")
    if not u or len(p) < 8:
        return False, "Refusing non-loopback bind without GOLD_DESK_AUTH_USER and >=8-char GOLD_DESK_AUTH_PASS."
    return True, None


def _get_performance_health(force=False):
    global _PERF_UI_CACHE, _PERF_UI_CACHE_TIME
    if performance_tracker is None:
        return {}
    now = time.time()
    if not force and _PERF_UI_CACHE is not None and (now - _PERF_UI_CACHE_TIME) < 30.0:
        return _PERF_UI_CACHE
    try:
        _PERF_UI_CACHE = performance_tracker.compute_performance_report()
        _PERF_UI_CACHE_TIME = now
        return _PERF_UI_CACHE
    except Exception:
        return _PERF_UI_CACHE or {}

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PORT = int(os.environ.get("PORT") or os.environ.get("GOLD_DESK_PORT", "5045"))
HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(HERE, "web")

# Shared State between Background Agent & Web UI
desk_state = {
    "is_running": True,
    "source_type": "auto",  # 'mt5', 'web', 'demo'
    "source_name": "Initializing...",
    "symbol": "XAUUSD",
    "scan_interval": cfg.SCAN_INTERVAL_SEC,
    "last_scan_time": None,
    "next_scan_time": None,
    "seconds_to_next_scan": cfg.SCAN_INTERVAL_SEC,
    "last_audit_buy": None,
    "last_audit_sell": None,
    "active_signal": None,
    "v3_fast_signal": None,
    "scalper_signal": None,
    "active_signal_time": 0,
    "auto_execution": getattr(cfg, "AUTO_EXECUTION_DEFAULT", False),
    "open_positions": [],
    "signals_history": [],
    "logs": [],
    "total_scans": 0,
    "scanner_heartbeat_utc": None,
    "error_message": None,
    "is_live_mt5": False,       # True sirf jab orders asli MT5 terminal par ja rahe hon
    "mt5_error": None,          # MT5 connect kyun fail hua (paper mode ki waja)
    "production_config": pp.get_production_config(),
    "production_config_info": pp.get_production_config_info(),
}
state_lock = threading.RLock()
scan_lock = threading.Lock()
current_source = None
_partial_done = set()           # Tickets jin par TP1 partial close ho chuka (dobara na ho) - disk par save
_init_risk = {}                 # ticket -> original SL distance (breakeven ke baad bhi R sahi nikle) - disk par save
_ticket_side_adapted = {}       # ticket -> kya entry ke waqt session-adapted TP tha
_exec_lock = threading.Lock()   # FIX: validate + order_send ek hi lock mein (manual + auto) -> double order nahi
_auto_executed_keys = set()     # In-memory execution set (Excel CSV lock ke bawajood duplicate order block rahe)


def choose_order_tp(lot, tp1, tp2):
    """
    Agar lot split ho sakta hai (>= 2x min lot) to broker par TP2 lagao aur desk TP1 par 50% band karega.
    Warna (0.01 lot) seedha TP1 lagao, kyunki aadha karna mumkin nahi.
    """
    vmin = 0.01
    try:
        if current_source:
            vmin = float(current_source.get_symbol_info().get("volume_min", 0.01))
    except Exception:
        pass
    if tp2 and float(lot) >= 2 * vmin - 1e-9:
        return float(tp2)
    return float(tp1 or 0.0)


def _state_path():
    return os.path.join(HERE, getattr(cfg, "MANAGER_STATE_FILE", "trade_manager_state.json"))


def load_manager_state():
    """Restart ke baad bhi original risk aur partial-done tickets yaad rahein."""
    try:
        with open(_state_path(), encoding="utf-8") as f:
            d = json.load(f)
        _init_risk.update({int(k): float(v) for k, v in d.get("init_risk", {}).items()})
        _partial_done.update(int(t) for t in d.get("partial_done", []))
        _ticket_side_adapted.update({int(k): bool(v) for k, v in d.get("adapted", {}).items()})
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[WARN] Manager state load fail: {e}")


def save_manager_state():
    try:
        with open(_state_path(), "w", encoding="utf-8") as f:
            json.dump({"init_risk": _init_risk, "partial_done": sorted(_partial_done),
                       "adapted": _ticket_side_adapted}, f)
    except Exception as e:
        print(f"[WARN] Manager state save fail: {e}")


def _write_desk_snapshot_atomic(snapshot, path=None):
    """Write desk_status.json atomically with Windows-safe retry backoff outside state_lock."""
    target = path or os.path.join(HERE, "desk_status.json")
    payload = json.dumps(snapshot, default=str)
    tmp = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(8):
            try:
                os.replace(tmp, target)
                return True
            except PermissionError:
                time.sleep(0.02 * (attempt + 1))
        return False
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _floor_to_step(x, step):
    step = step or 0.01
    return round(int(x / step + 1e-9) * step, 8)


def validate_manual_order(source, side, requested_lot=None):
    """
    Manual 1-click order se pehle SERVER par poora audit dobara chalta hai (session, news, daily loss,
    open positions, risk). SL/TP/lot purane UI card se nahi, abhi ke fresh audit se aate hain.
    Returns (ok, error, params_dict, audit_result).
    """
    if side not in ("BUY", "SELL"):
        return False, "Side sirf BUY ya SELL ho sakti hai", None, None
    if source is None:
        return False, "No execution source available", None, None
    # Hard real-money safety lock (Item 11): permanently disabled for live real-money broker accounts
    if not getattr(source, "is_demo", False):
        try:
            acct_chk = source.get_account() or {}
            if not acct_chk.get("is_demo_account", False):
                return False, "REAL_MONEY_EXECUTION_PERMANENTLY_DISABLED: Real-money entries are disabled in this release.", None, None
        except Exception:
            return False, "REAL_MONEY_EXECUTION_PERMANENTLY_DISABLED: Real-money account execution blocked (fail closed).", None, None
    why = data_quality_block(source)
    if why:
        return False, f"Order BLOCKED: {why}", None, None
    is_demo_ignore = bool(getattr(source, "is_demo", False)) and desk_state.get("source_type") == "demo"
    try:
        import advanced_desk_engine as ade
        gate = ade.check_entry_gates(source, ignore_time=is_demo_ignore)
        if not gate.get("allowed"):
            return False, f"Order BLOCKED by safety gate ({', '.join(gate['blocked_by'])}): {'; '.join(gate['reasons'][:2])}", None, None
    except Exception as e_gate:
        return False, f"Order BLOCKED (safety gate check failed closed: {e_gate})", None, None
    try:
        prod_cfg = pp.get_production_config()
    except Exception as e_cfg:
        return False, f"Order BLOCKED (invalid production_config: {e_cfg})", None, None

    res = None
    if pp.is_scalper_actionable(prod_cfg):
        try:
            import agent_scalper
            sc_cand = agent_scalper.evaluate_scalper_signal(source, ignore_time=is_demo_ignore, production_config=prod_cfg)
            if sc_cand:
                sc_cand = gate_audit(source, sc_cand)
            if sc_cand and sc_cand.get("approved") and sc_cand.get("side") == side:
                res = sc_cand
        except Exception:
            res = None
    if res is None and pp.is_coordinator_actionable(prod_cfg):
        res = coord.audit_trade_setup(source, side, ignore_time=is_demo_ignore, production_config=prod_cfg)
    if res is None:
        return (
            False,
            f"Order BLOCKED under production_config={prod_cfg}: no actionable {side} signal "
            f"(allowed: {', '.join(pp.get_production_config_info(prod_cfg)['actionable_strategies'])})",
            None,
            None,
        )
    if not res.get("approved"):
        return False, f"Fresh audit ne order approve nahi kiya: {res.get('decision')}", None, res
    ok_act, _act_sid, act_rsn = pp.is_signal_actionable(res, mode=prod_cfg)
    if not ok_act:
        return False, f"Order BLOCKED by production policy: {act_rsn}", None, res
    a4 = res["agent_4"]
    lot = float(a4.get("lot") or 0)
    if requested_lot is not None:
        try:
            lot = min(lot, float(requested_lot))
        except (TypeError, ValueError):
            return False, "Lot size invalid!", None, res
    try:
        si = source.get_symbol_info() or {}
        lot = _floor_to_step(lot, float(si.get("volume_step", 0.01)) or 0.01)
        if lot < float(si.get("volume_min", 0.01)) - 1e-9:
            lot = 0.0
    except Exception:
        pass
    cap = float(getattr(cfg, "MAX_MANUAL_LOT", 0.10))
    if lot <= 0 or lot > cap + 1e-9:
        return False, f"Lot {lot} allowed range (0, {cap}] se bahar hai", None, res
    sl, tp1, tp2 = float(a4.get("sl") or 0), float(a4.get("tp1") or 0), float(a4.get("tp2") or 0)
    tick = source.get_tick()
    if not tick:
        return False, "Live tick nahi mila (fail closed)", None, res
    px = tick["ask"] if side == "BUY" else tick["bid"]
    if a4.get("order_type") == "LIMIT":
        px = float(a4.get("entry") or px)  # limit order apni entry se check hota hai
    if sl <= 0 or (side == "BUY" and not sl < px) or (side == "SELL" and not sl > px):
        return False, f"SL {sl} galat taraf hai (price {px}) - order block", None, res
    if (side == "BUY" and not tp1 > px) or (side == "SELL" and not tp1 < px):
        return False, f"TP {tp1} galat taraf hai (price {px}) - order block", None, res
    return True, None, {"side": side, "lot": lot, "sl": sl, "tp1": tp1, "tp2": tp2, "a4": a4,
                        "risk_usd": a4.get("risk_usd"), "adapted": bool(a4.get("session_adapted_tp"))}, res


def auto_exec_allowed(source):
    """Auto-Trader real account par band hai; Emergency Stop aur Data Quality checks hamesha pehle fail-closed chalte hain."""
    try:
        import advanced_desk_engine as ade
        if ade.is_emergency_stop_active():
            return False, "EMERGENCY STOP active — auto-execution blocked (fail closed)"
    except Exception as e_em:
        return False, f"Emergency stop state error ({e_em}) — fail closed"
    why = data_quality_block(source) if source is not None else "No market data source"
    if why:
        return False, why
    if getattr(cfg, "SIGNALS_ONLY_MODE", False):
        return False, "SIGNALS_ONLY_MODE active (safe default: signals only, no auto-execution)"
    if source is None or not hasattr(source, "execute_order"):
        return False, "Execution source nahi"
    if getattr(source, "is_demo", False):
        return True, "paper/demo"
    try:
        acct = source.get_account() or {}
    except Exception as e:
        return False, f"Account info nahi mili ({e})"
    if acct.get("is_demo_account"):
        return True, "MT5 demo account"
    return False, "REAL MT5/Broker account par automatic real-money order execution hamesha disabled hai"


def breakeven_sl(side, open_px, spread):
    """BE SL entry se spread (x BE_LOCK_SPREAD_MULT) + extra USD aage, taake BE exit par asal nuqsan na ho."""
    buf = float(spread) * float(getattr(cfg, "BE_LOCK_SPREAD_MULT", 1.0)) + float(getattr(cfg, "BE_LOCK_EXTRA_USD", 0.0))
    return round(open_px + buf if side == "BUY" else open_px - buf, 2)


def manage_positions(source, pos_list, log=None):
    """Breakeven, trailing aur TP1 partial close. Har position apni SIDE ke rules se."""
    log = log or add_log
    try:
        vstep = float((source.get_symbol_info() or {}).get("volume_step", 0.01)) or 0.01
        vmin = float((source.get_symbol_info() or {}).get("volume_min", 0.01)) or 0.01
    except Exception:
        vstep, vmin = 0.01, 0.01
    try:
        _t = source.get_tick() or {}
        spread = max(0.0, float(_t.get("ask", 0)) - float(_t.get("bid", 0)))
    except Exception:
        spread = 0.0
    changed = False
    live_tickets = set()
    for p in pos_list or []:
        ticket = p.get("ticket")
        live_tickets.add(ticket)
        side = p.get("type")
        open_px = float(p.get("price_open", 0))
        cur_px = float(p.get("price_current", open_px))
        sl_px = float(p.get("sl", 0))
        vol = float(p.get("volume", 0))
        if open_px <= 0 or sl_px <= 0:
            continue
        if ticket not in _init_risk:
            loss_side = (sl_px < open_px) if side == "BUY" else (sl_px > open_px)
            if not loss_side:
                # SL pehle se entry/profit par hai aur original risk ka record nahi - andaza nahi lagate
                continue
            _init_risk[ticket] = abs(open_px - sl_px)
            changed = True
        sl_dist = _init_risk[ticket]
        if sl_dist <= 0:
            continue
        gain = (cur_px - open_px) if side == "BUY" else (open_px - cur_px)
        r_mult = gain / sl_dist

        if getattr(cfg, "AUTO_BREAKEVEN_ENABLED", True) and r_mult >= getattr(cfg, "AUTO_BREAKEVEN_R", 1.0):
            be_sl = breakeven_sl(side, open_px, spread)
            needs_be = (sl_px < be_sl - 1e-9) if side == "BUY" else (sl_px > be_sl + 1e-9)
            if needs_be and hasattr(source, "modify_position_sl"):
                if source.modify_position_sl(ticket, be_sl).get("success"):
                    sl_px = be_sl
                    log(f"AUTO-BREAKEVEN: #{ticket} ({side}) +{r_mult:.1f}R par SL {be_sl} (entry {open_px} + spread buffer)")

        if getattr(cfg, "TRAILING_STOP_ENABLED", True) and r_mult >= getattr(cfg, "TRAILING_TRIGGER_R", 2.0):
            trail_target = round(open_px + sl_dist if side == "BUY" else open_px - sl_dist, 2)
            needs_trail = (sl_px < trail_target) if side == "BUY" else (sl_px > trail_target)
            if needs_trail and hasattr(source, "modify_position_sl"):
                if source.modify_position_sl(ticket, trail_target).get("success"):
                    log(f"AUTO-TRAILING: #{ticket} ({side}) +{r_mult:.1f}R par SL {trail_target} (+1R lock)")

        target_tp_r = (getattr(cfg, "MIN_NET_RR_OFFSESSION", 1.3) if _ticket_side_adapted.get(ticket)
                       else cfg.TP1_R)
        if (getattr(cfg, "AUTO_PARTIAL_CLOSE_ENABLED", True) and ticket not in _partial_done
                and r_mult >= target_tp_r and hasattr(source, "close_partial_position")):
            half_vol = _floor_to_step(vol * getattr(cfg, "PARTIAL_CLOSE_PCT", 50.0) / 100.0, vstep)
            if half_vol >= vmin and (vol - half_vol) >= vmin - 1e-9:
                if source.close_partial_position(ticket, half_vol).get("success"):
                    _partial_done.add(ticket)
                    changed = True
                    log(f"AUTO-PARTIAL CLOSE: #{ticket} ({side}) TP1 (+{r_mult:.1f}R) par {half_vol} lot band")
    # Band ho chuki positions ka state saaf karein
    for t in list(_init_risk):
        if pos_list is not None and t not in live_tickets:
            _init_risk.pop(t, None); _partial_done.discard(t); _ticket_side_adapted.pop(t, None)
            changed = True
    if changed:
        save_manager_state()


def execute_plan(source, side, lot, a4, comment):
    """Plan ke hisab se order: SNIPER LIMIT ho to pending limit (expiry), warna market."""
    tp = choose_order_tp(lot, a4.get("tp1"), a4.get("tp2"))
    if a4.get("order_type") == "LIMIT" and hasattr(source, "place_limit_order"):
        return source.place_limit_order(side, lot, a4.get("entry"), a4.get("sl"), tp,
                                        expiry_min=a4.get("limit_expiry_min") or getattr(cfg, "SNIPER_LIMIT_EXPIRY_MIN", 45),
                                        comment=comment), tp
    return source.execute_order(side, lot, a4.get("sl"), tp, comment=comment), tp


def add_log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    txt = str(msg)
    for env_k in ("OANDA_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_TOKEN", "AI_API_KEY", "DASHBOARD_ACCESS_TOKEN"):
        sec = os.environ.get(env_k, "")
        if sec and len(sec) >= 4:
            txt = txt.replace(sec, "***REDACTED***")
    entry = f"[{ts}] {txt}"
    try:
        print(entry, flush=True)
    except Exception:
        try:
            print(entry.encode("ascii", errors="replace").decode("ascii"), flush=True)
        except Exception:
            pass
    with state_lock:
        desk_state["logs"].append(entry)
        if len(desk_state["logs"]) > 100:
            desk_state["logs"].pop(0)


DELAYED_BLOCK_REASON = mc.DELAYED_BLOCK_REASON
data_quality_info, data_quality_block, gate_audit = mc.data_quality_info, mc.data_quality_block, mc.gate_audit


def make_web_source():
    return mc.make_web_source(add_log)


def init_source(source_type="auto", scenario="random", strict_oanda=True):
    global current_source
    if current_source:
        try:
            current_source.shutdown()
        except Exception:
            pass

    mt5_err = None
    oanda_err = None
    fallback_blocked = False
    src = None
    if source_type == "demo":
        src = DemoSource(scenario=scenario)
    elif source_type == "web":
        src = make_web_source()
        mt5_err = "Web mode manually select kiya gaya"
    elif source_type == "biquote":
        try:
            import biquote_client
            src = biquote_client.BiquoteSource(enable_stream=True)
            mt5_err = None
        except Exception as e:
            oanda_err = str(e)
            mt5_err = oanda_err
            fallback_blocked = True
            add_log(f"🛑 BIQUOTE CONNECT FAIL ({e}) — strict no-fallback active (synthetic/paper fallback refused).")
            current_source = None
            with state_lock:
                desk_state["source_name"] = "BIQUOTE_DISCONNECTED"
                desk_state["symbol"] = "XAUUSD"
                desk_state["is_live_mt5"] = False
                desk_state["mt5_error"] = oanda_err
                desk_state["oanda_auth_error"] = oanda_err
                desk_state["silent_fallback_blocked"] = True
                desk_state["data_quality"] = data_quality_info(None)
                desk_state["auto_execution"] = False
            return None
    elif source_type == "oanda":
        try:
            import oanda_client
            src = oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)
            mt5_err = None
        except Exception as e:
            oanda_err = str(e)
            mt5_err = oanda_err
            if strict_oanda:
                # Never silently fall back from verified live OANDA mode to synthetic/paper feed
                fallback_blocked = True
                add_log(f"🛑 OANDA CONNECT FAIL ({e}) — strict no-fallback active (synthetic/paper fallback refused).")
                current_source = None
                with state_lock:
                    desk_state["source_name"] = "OANDA_DISCONNECTED"
                    desk_state["symbol"] = "XAUUSD"
                    desk_state["is_live_mt5"] = False
                    desk_state["mt5_error"] = oanda_err
                    desk_state["oanda_auth_error"] = oanda_err
                    desk_state["silent_fallback_blocked"] = True
                    desk_state["data_quality"] = data_quality_info(None)
                    desk_state["auto_execution"] = False
                return None
            add_log(f"⚠️ OANDA CONNECT FAIL: {e} -> Paper Web Feed par fallback (explicit non-strict)...")
            src = make_web_source()
    else:  # auto / mt5
        try:
            src = MT5Source(login=os.environ.get("MT5_LOGIN"),
                            password=os.environ.get("MT5_PASSWORD"),
                            server=os.environ.get("MT5_SERVER"),
                            path=os.environ.get("MT5_PATH"))
        except Exception as e:
            mt5_err = str(e)
            add_log(f"⚠️ MT5 CONNECT FAIL: {e}")
            add_log("⚠️ PAPER MODE: Web Feed par chal raha hai. Koi bhi order MT5 account mein NAHI jayega!")
            src = make_web_source()

    if hasattr(src, "enable_paper_persistence") and source_type != "demo":
        try:
            src.enable_paper_persistence(os.path.join(HERE, getattr(cfg, "PAPER_POSITIONS_FILE", "paper_positions.json")))
        except Exception as e:
            add_log(f"[WARN] Paper position state load fail: {e}")

    current_source = src
    is_paper_or_demo = bool(getattr(src, "is_demo", False))
    with state_lock:
        desk_state["source_name"] = getattr(src, "name", "Unknown")
        desk_state["symbol"] = getattr(src, "symbol", "XAUUSD")
        desk_state["is_live_mt5"] = isinstance(src, MT5Source)
        desk_state["mt5_error"] = mt5_err
        desk_state["oanda_auth_error"] = oanda_err
        desk_state["silent_fallback_blocked"] = fallback_blocked
        desk_state["data_quality"] = data_quality_info(src)
        desk_state["auto_execution"] = (
            bool(getattr(cfg, "AUTO_EXECUTION_PAPER_DEFAULT", True))
            if is_paper_or_demo
            else bool(getattr(cfg, "AUTO_EXECUTION_DEFAULT", False))
        )
    add_log(f"Data Source Connected: {desk_state['source_name']} (Symbol: {desk_state['symbol']} | Auto-Paper={'ON' if desk_state['auto_execution'] else 'OFF'})")
    return src


def load_journal_history():
    journal_path = coord.journal_for(current_source)
    if not os.path.exists(journal_path):
        return []
    try:
        with open(journal_path, mode="r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            return rows[-30:][::-1]  # Return last 30 signals reversed (newest first)
    except Exception as e:
        add_log(f"Error reading journal: {e}")
        return []


def perform_scan():
    if not scan_lock.acquire(blocking=False):
        return  # Scan already running in another thread - avoid MT5 concurrency collision

    try:
        if not current_source:
            init_source(desk_state["source_type"])

        # Active open signals ka live outcome update karein
        try:
            coord.update_journal_outcomes(current_source)
        except Exception:
            pass
        diag.update_outcomes(current_source)  # diagnostics outcome (failsafe)

        add_log("Starting scan cycle for BUY & SELL...")
        ignore_time = (desk_state["source_type"] == "demo")
        is_demo = bool(getattr(current_source, "is_demo", False))
        prod_cfg = pp.get_production_config()
        prod_info = pp.get_production_config_info(prod_cfg)
        res_buy = gate_audit(current_source, coord.audit_trade_setup(current_source, "BUY", ignore_time=ignore_time, defer_diag=True, production_config=prod_cfg))
        res_sell = gate_audit(current_source, coord.audit_trade_setup(current_source, "SELL", ignore_time=ignore_time, defer_diag=True, production_config=prod_cfg))
        if res_buy:
            res_buy["is_demo"] = is_demo
        if res_sell:
            res_sell["is_demo"] = is_demo

        now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        # Check for directional conflict BEFORE writing final diagnostics / DB / alerts
        found_approved = False
        approved_target = None
        if res_buy.get("approved") and res_sell.get("approved"):
            add_log("⚠️ CONFLICT DETECTED: Both BUY and SELL setups qualify simultaneously! Market is choppy/indecisive - trades blocked for safety.")
            res_buy["approved"] = False
            res_sell["approved"] = False
            res_buy["decision"] = "CONFLICT: Both BUY & SELL qualifying - market direction unclear"
            res_sell["decision"] = "CONFLICT: Both BUY & SELL qualifying - market direction unclear"

        for r in (res_buy, res_sell):
            if r and not getattr(current_source, "diag_disabled", False):
                try:
                    diag.record_audit(r, current_source)
                except Exception:
                    pass
                if not r.get("approved"):
                    try:
                        import missed_opportunity_tracker as mot
                        a3r = r.get("agent_3") or {}
                        atr_r = float(a3r.get("atr_1h") or 15.0)
                        cpx = float(a3r.get("last_close_15m") or 0.0)
                        czs = a3r.get("candidate_zones") or []
                        if cpx > 0 and (czs or a3r.get("sweep_extreme")):
                            ent = float((czs[-1]["top"] + czs[-1]["bottom"]) / 2.0) if czs else cpx
                            sl_est = round(ent - atr_r, 2) if r["side"] == "BUY" else round(ent + atr_r, 2)
                            tp1_est = round(ent + 1.5 * atr_r, 2) if r["side"] == "BUY" else round(ent - 1.5 * atr_r, 2)
                            rsns = list(r.get("hard_failures") or r.get("confirm_failures") or [r.get("decision")])
                            mot.record_rejected_candidate({
                                "candidate_id": r.get("key") or f"REJ_{r['side']}_{int(time.time())}",
                                "bar_time": int(time.time()),
                                "side": r["side"],
                                "strategy": (r.get("ict_strategy") or {}).get("primary_strategy", "SMC"),
                                "order_type": "LIMIT" if abs(ent - cpx) > 0.25 else "MARKET",
                                "expiry_bars": 6,
                                "entry": ent, "sl": sl_est, "tp1": tp1_est,
                                "rejection_reasons": rsns[:3],
                            })
                    except Exception:
                        pass
        try:
            m5_eval = current_source.get_rates("M5", 80)
            if m5_eval:
                import missed_opportunity_tracker as mot
                mot.evaluate_missed_opportunities(m5_eval)
        except Exception:
            pass
        try:
            import db_store
            db_store.record_scan(res_buy, res_sell, current_source)
        except Exception:
            pass

        with state_lock:
            desk_state["last_audit_buy"] = res_buy
            desk_state["last_audit_sell"] = res_sell
            desk_state["last_scan_time"] = now_ts
            desk_state["total_scans"] += 1
            desk_state["error_message"] = None
            desk_state["production_config"] = prod_cfg
            desk_state["production_config_info"] = prod_info

        emergency_active = True
        gate_blocked_reasons = []
        try:
            import advanced_desk_engine as ade
            gate = ade.check_entry_gates(current_source, ignore_time=ignore_time)
            emergency_active = bool(gate.get("emergency_stop", True))
            if not gate.get("allowed"):
                gate_blocked_reasons = list(gate.get("reasons") or gate.get("blocked_by") or [])
        except Exception as e_gate:
            emergency_active = True
            gate_blocked_reasons = [f"Fail-closed gate error: {e_gate}"]
        if emergency_active:
            add_log("🛑 EMERGENCY STOP ACTIVE (or Fail-Closed Safety Fault): Signals & execution paused.")
            with state_lock:
                desk_state["active_signal"] = None
                desk_state["v3_fast_signal"] = None
                desk_state["scalper_signal"] = None
            return
        dq_blk = data_quality_block(current_source)
        if dq_blk and not ignore_time:
            gate_blocked_reasons = [dq_blk] + [x for x in gate_blocked_reasons if x != dq_blk]
        if gate_blocked_reasons and not ignore_time:
            add_log(f"🛡️ Entry Gates Blocked ({'; '.join(gate_blocked_reasons[:2])})")
            for r in (res_buy, res_sell):
                if r.get("approved"):
                    r["approved"] = False
                    r["decision"] = f"BLOCKED ({'; '.join(gate_blocked_reasons[:2])})"
            with state_lock:
                desk_state["v3_fast_signal"] = None
                desk_state["scalper_signal"] = None
            return

        # 1. Agent 10 Scalper (S1_M5_DISP_ACTIVE) — primary actionable route in SCALPER_ONLY & COMBINED
        if pp.is_scalper_actionable(prod_cfg):
            try:
                import agent_scalper
                sc_sig = agent_scalper.evaluate_scalper_signal(current_source, ignore_time=ignore_time, production_config=prod_cfg)
                if sc_sig:
                    sc_sig = gate_audit(current_source, sc_sig)
                    sc_sig["data_provider"] = getattr(current_source, "provider", getattr(current_source, "data_quality", "unknown"))
                if sc_sig and pp.is_signal_actionable(sc_sig, mode=prod_cfg)[0]:
                    j_path = coord.journal_for(current_source)
                    if not coord.already_logged(sc_sig["key"], journal_path=j_path):
                        found_approved = True
                        approved_target = sc_sig
                        add_log(f"⚡ AGENT 10 SCALPER SIGNAL: {sc_sig['side']} [{sc_sig['grade']}] @ {sc_sig['agent_4'].get('entry')} | SL {sc_sig['agent_4'].get('sl')} | TP1 {sc_sig['agent_4'].get('tp1')}")
                        coord.log_signal(sc_sig, journal_path=j_path, source=current_source)
                        try:
                            from agent_bus import bus
                            bus.post("AGENT_10_SCALPER", "BROADCAST", "SCALPER_SIGNAL", sc_sig["swing_plan"], sc_sig["decision"])
                        except Exception:
                            pass
                        try:
                            import alerts_telegram
                            alerts_telegram.notify_signal(sc_sig, production_config=prod_cfg)
                        except Exception:
                            pass
                        try:
                            import alerts_whatsapp
                            if alerts_whatsapp.is_configured():
                                alerts_whatsapp.notify_signal(sc_sig, production_config=prod_cfg)
                        except Exception:
                            pass
                        try:
                            import alerts_email
                            if alerts_email.is_configured():
                                alerts_email.notify_signal(sc_sig, production_config=prod_cfg)
                        except Exception:
                            pass
                        with state_lock:
                            desk_state["scalper_signal"] = sc_sig
                            desk_state["active_signal"] = sc_sig
                            desk_state["active_signal_time"] = time.time()
            except Exception as e_sc:
                add_log(f"Scalper check warn: {e_sc}")

        # Opt-in WhatsApp / Email advisory Scenario A/B alerts
        if current_source is not None and (
            os.environ.get("WHATSAPP_NOTIFY_SCENARIOS") == "1"
            or os.environ.get("EMAIL_NOTIFY_SCENARIOS") == "1"
        ):
            try:
                scenarios_list = smc_chart.build_conditional_scenarios(current_source)
                if os.environ.get("WHATSAPP_NOTIFY_SCENARIOS") == "1":
                    import alerts_whatsapp
                    if alerts_whatsapp.is_configured():
                        for sc_item in scenarios_list:
                            alerts_whatsapp.notify_scenario(sc_item)
                if os.environ.get("EMAIL_NOTIFY_SCENARIOS") == "1":
                    import alerts_email
                    if alerts_email.is_configured():
                        for sc_item in scenarios_list:
                            alerts_email.notify_scenario(sc_item)
            except Exception:
                pass

        # 2. Track A Coordinator — actionable ONLY when production_config is COORDINATOR_ONLY or COMBINED
        if not found_approved and pp.is_coordinator_actionable(prod_cfg):
            for r in (res_buy, res_sell):
                if pp.is_signal_actionable(r, mode=prod_cfg)[0]:
                    found_approved = True
                    approved_target = r
                    j_path = coord.journal_for(current_source)
                    if not coord.already_logged(r["key"], journal_path=j_path):
                        add_log(f"🔥 APPROVED SIGNAL FOUND: {r['side']} [{r['grade']}] @ {r['agent_4'].get('entry')}")
                        coord.log_signal(r, journal_path=j_path, source=current_source)
                        try:
                            import alerts_telegram
                            alerts_telegram.notify_signal(r, production_config=prod_cfg)
                        except Exception:
                            pass
                    with state_lock:
                        desk_state["active_signal"] = r
                        desk_state["active_signal_time"] = time.time()
                    break

        # 3. Legacy V3 Fast Scanner — disabled across all production policies
        if not found_approved and not ignore_time and pp.is_v3_fast_actionable(prod_cfg):
            try:
                import live_entry_scanner as les
                v3_sig = les.evaluate_v3_fast_signal(current_source, production_config=prod_cfg)
                if v3_sig and pp.is_signal_actionable(v3_sig, mode=prod_cfg)[0]:
                    j_path = coord.journal_for(current_source)
                    if not coord.already_logged(v3_sig["key"], journal_path=j_path):
                        found_approved = True
                        approved_target = v3_sig
                        add_log(f"⚡ V3 FAST SNIPER SIGNAL: {v3_sig['side']} [{v3_sig['grade']}] @ {v3_sig['agent_4'].get('entry')} | SL {v3_sig['agent_4'].get('sl')} | TP1 {v3_sig['agent_4'].get('tp1')}")
                        coord.log_signal(v3_sig, journal_path=j_path, source=current_source)
                        try:
                            from agent_bus import bus
                            bus.post("V3_FAST_SNIPER", "BROADCAST", "V3_SIGNAL", v3_sig["swing_plan"], v3_sig["decision"])
                        except Exception:
                            pass
                        try:
                            import alerts_telegram
                            alerts_telegram.notify_signal(v3_sig, production_config=prod_cfg)
                        except Exception:
                            pass
                        with state_lock:
                            desk_state["v3_fast_signal"] = v3_sig
                            desk_state["active_signal"] = v3_sig
                            desk_state["active_signal_time"] = time.time()
            except Exception as e_v3:
                add_log(f"V3 Fast Scanner check warn: {e_v3}")

        # Final defense-in-depth policy guard before any execution or active signal promotion
        if found_approved and approved_target and not pp.is_signal_actionable(approved_target, mode=prod_cfg)[0]:
            found_approved = False
            approved_target = None
            with state_lock:
                desk_state["active_signal"] = None
                desk_state["v3_fast_signal"] = None
                desk_state["scalper_signal"] = None

        # Cooldown ki waja se agla scan signal ko 60s mein gayab na kare!
        # Active signal card ko screen par 10 minutes (600s) tak barqarar rakhein
        # jab tak user use execute/dismiss na kare ya time expire na ho.
        if not found_approved:
            expired_signal = False
            with state_lock:
                desk_state["v3_fast_signal"] = None
                desk_state["scalper_signal"] = None
                sig = desk_state.get("active_signal")
                sig_time = desk_state.get("active_signal_time", 0)
                if sig and (time.time() - sig_time > 600):
                    desk_state["active_signal"] = None
                    expired_signal = True
            if expired_signal:
                add_log("Active signal card validity expired after 10 minutes.")

        # Auto-Execution Mode: sirf demo/paper ya config se allowed real account par
        if found_approved and approved_target and desk_state.get("auto_execution"):
            exec_key = f"AUTO_EXEC_{approved_target['key']}"
            j_path = coord.journal_for(current_source)
            allowed, why = auto_exec_allowed(current_source)
            if not allowed:
                add_log(f"AUTO-TRADE BLOCKED: {why}")
            elif not _exec_lock.acquire(blocking=False):
                add_log("AUTO-TRADE SKIP: doosra order process ho raha hai")
            elif exec_key in _auto_executed_keys or coord.already_logged(exec_key, journal_path=j_path):
                _exec_lock.release()
            else:
              try:
                _auto_executed_keys.add(exec_key)  # send se PEHLE mark: exception/timeout par dobara fire nahi
                a4 = approved_target.get("agent_4", {})
                side = approved_target.get("side")
                lot = a4.get("lot", 0.01)
                sl = a4.get("sl")
                add_log(f"AUTO-TRADER ({why}): {side} {lot} lot [{a4.get('plan_type', 'SWING_1H')} {a4.get('order_type', 'MARKET')}] SL {sl}...")
                _req_px = None
                try:
                    _tk = current_source.get_tick() or {}
                    _req_px = _tk.get("ask") if side == "BUY" else _tk.get("bid")
                except Exception:
                    pass
                res_exec, tp = execute_plan(current_source, side, lot, a4, f"Auto-{approved_target.get('grade')}")
                diag.record_execution(approved_target.get("key"), side, "AUTO", res_exec, a4,
                                      requested_price=None if a4.get("order_type") == "LIMIT" else _req_px, source=current_source)
                if res_exec.get("success"):
                    if res_exec.get("order") is not None:
                        _ticket_side_adapted[res_exec.get("order")] = bool(a4.get("session_adapted_tp"))
                        save_manager_state()
                    add_log(f"AUTO-TRADE EXECUTED: {res_exec.get('comment')}")
                    coord.log_signal({
                        "symbol": desk_state["symbol"], "side": side,
                        "grade": approved_target.get("grade", "A"), "entry": res_exec.get("price"),
                        "sl": sl, "tp1": a4.get("tp1"), "tp2": a4.get("tp2"), "lot": res_exec.get("volume") or lot,
                        "risk_usd": a4.get("risk_usd"), "key": exec_key, "status": "PENDING" if res_exec.get("pending") else "OPEN"
                    }, journal_path=j_path)
                else:
                    add_log(f"AUTO-TRADE FAILED: {res_exec.get('error')}")
              finally:
                _exec_lock.release()

        # Update live open positions from broker
        pos_list = None
        try:
            if current_source and hasattr(current_source, "get_open_positions"):
                pos_list = current_source.get_open_positions()
                with state_lock:
                    desk_state["open_positions"] = pos_list
                    desk_state["pending_orders"] = (current_source.get_pending_orders()
                                                    if hasattr(current_source, "get_pending_orders") else [])
        except Exception as e_pos:
            add_log(f"Positions fetch error: {e_pos}")

        # Automated Breakeven, Trailing & TP1 Partial (har position apni side ke hisab se)
        try:
            if current_source and pos_list is not None:
                manage_positions(current_source, pos_list)
        except Exception as e_manage:
            add_log(f"Auto-trade manager error: {e_manage}")

        # Refresh journal & snapshot status (after auto-exec & position updates so desk_status.json is current)
        history = load_journal_history()
        with state_lock:
            desk_state["signals_history"] = history
            desk_state["scanner_heartbeat_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            snap_copy = dict(desk_state)
        _write_desk_snapshot_atomic(snap_copy)

        add_log(f"Scan complete: BUY -> {res_buy['decision'][:40]} | SELL -> {res_sell['decision'][:40]}")
    except Exception as e:
        err = f"Scan error: {e}"
        add_log(err)
        with state_lock:
            desk_state["error_message"] = err
    finally:
        scan_lock.release()


def _run_cloud_paper_tick(src):
    """Run stateful PARTIAL_BE_V4 cloud paper trading + email/WhatsApp dispatch when GOLD_DESK_CLOUD_PAPER=1."""
    if os.environ.get("GOLD_DESK_CLOUD_PAPER") != "1" or src is None:
        return None
    try:
        import cloud_scan_and_paper as csp
        res = csp.run_once(src=src, dry_run=False)
        at = res.get("active_trade")
        summary_at = None
        if isinstance(at, dict):
            summary_at = {
                "key": at.get("key"),
                "side": at.get("side"),
                "status": at.get("status"),
                "entry": at.get("entry"),
                "sl": at.get("sl"),
                "tp1": at.get("tp1"),
                "tp2": at.get("tp2"),
            }
        with state_lock:
            desk_state["cloud_paper"] = {
                "exit_policy": res.get("exit_policy"),
                "reason": res.get("reason"),
                "trade_events": list(res.get("trade_events") or []),
                "active_trade": summary_at,
                "stats": dict(res.get("stats") or {}),
            }
        for ev in res.get("trade_events") or []:
            add_log(f"[CLOUD PAPER] {ev}")
        if isinstance(res.get("new_signal"), dict):
            ns = res["new_signal"]
            add_log(
                f"[CLOUD PAPER] NEW SIGNAL: {ns.get('side')} @ {ns.get('entry')} | "
                f"SL {ns.get('sl')} | TP1 {ns.get('tp1')} | TP2 {ns.get('tp2')} ({res.get('exit_policy')})"
            )
        return res
    except Exception as exc:
        add_log(f"Cloud paper tick warn: {type(exc).__name__}: {exc}")
        return None


def background_agent_loop():
    """Background agent running in an independent thread."""
    add_log("Auto-Scanner Agent thread started.")
    try:
        _run_cloud_paper_tick(current_source)
        perform_scan()
    except Exception as e:
        add_log(f"Initial scan loop error: {e}")

    while desk_state["is_running"]:
        try:
            interval = desk_state["scan_interval"]
            for remaining in range(interval, 0, -1):
                if not desk_state["is_running"]:
                    break
                with state_lock:
                    desk_state["seconds_to_next_scan"] = remaining
                time.sleep(1)

            if desk_state["is_running"]:
                _run_cloud_paper_tick(current_source)
                perform_scan()
        except Exception as e:
            add_log(f"Auto-Scanner loop recovered from error: {e}")
            time.sleep(2)


def build_strategy_diagnostics(source, ab=None, asl=None, scs=None, v3s=None, runtime_state=None):
    """Build Section 10 live/historical Strategy Diagnostics payload cleanly separating live vs historical P/L."""
    import strategy_families as sf
    import strategy_registry as sr

    rt = runtime_state if isinstance(runtime_state, dict) else {}
    last_det = rt.setdefault("last_detected", {})
    last_app = rt.setdefault("last_approved", {})
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    live_evals = {}
    if source is not None:
        try:
            rep1 = (ab or asl or {}).get("agent_1")
            b3 = (ab or {}).get("agent_3")
            s3 = (asl or {}).get("agent_3")
            live_evals = sf.evaluate_all_executable_strategies(source, rep1=rep1, rep3_buy=b3, rep3_sell=s3)
        except Exception as e:
            live_evals = {"_error": str(e)}

    live_rows = []
    try:
        jpath = coord.journal_for(source)
        if os.path.exists(jpath):
            import csv as _csv
            with open(jpath, newline="", encoding="utf-8") as f:
                live_rows = list(_csv.DictReader(f))
    except Exception:
        live_rows = []

    items = []
    prod_cfg = pp.get_production_config()
    prod_info = pp.get_production_config_info(prod_cfg)
    for sid, spec in sr.STRATEGY_REGISTRY.items():
        is_exec = bool(spec.get("executable"))
        ev = live_evals.get(sid) if isinstance(live_evals, dict) else None
        qstat = spec.get("qualification_status", "RESEARCH")
        act_now = pp.is_strategy_actionable(sid, mode=prod_cfg)
        hm = dict(spec.get("historical_metrics") or {})

        if sid == "SWEEP_MSS_FVG_RETEST":
            pref = ab if ((ab or {}).get("confluence_score", 0) >= (asl or {}).get("confluence_score", 0)) else asl
            pref = pref or {}
            a4p = pref.get("agent_4") or pref.get("swing_plan") or {}
            cand = {"side": pref.get("side"), "entry": a4p.get("entry"), "sl": a4p.get("sl")} if pref.get("approved") else None
            stage = (pref.get("state_machine_10") or {}).get("state") or "IDLE"
            rsns = list(pref.get("hard_failures") or pref.get("confirm_failures") or ["Evaluating Coordinator Track A"])
            running = bool(source is not None and is_exec)
            if cand and pref.get("approved"):
                last_det[sid] = {"ts_utc": now_iso, **cand}
                last_app[sid] = {"ts_utc": now_iso, **cand}
        elif ev and isinstance(ev, dict):
            running = bool(source is not None and is_exec and qstat != "DISABLED_NO_DATA")
            cand = {"side": ev.get("side"), "entry": ev.get("entry"), "sl": ev.get("sl"), "tp1": ev.get("tp1")} if ev.get("detected") else None
            stage = ev.get("stage") or "IDLE"
            rsns = list(ev.get("rejection_reasons") or [])
            if ev.get("detected") and cand:
                last_det[sid] = {"ts_utc": now_iso, **cand}
                if qstat == "PRODUCTION" and (sid != "S1_M5_DISP_ACTIVE" or (isinstance(scs, dict) and scs.get("approved"))):
                    last_app[sid] = {"ts_utc": now_iso, **cand}
        else:
            running = False
            cand = None
            stage = "NOT_IMPLEMENTED" if not is_exec else ("DISABLED_NO_DATA" if qstat == "DISABLED_NO_DATA" else "IDLE")
            rsns = ["Descriptor-only / requires licensed feed" if qstat == "DISABLED_NO_DATA" else "Descriptor-only registry definition (not independently scheduled)"]

        hist_n = hm.get("n")
        hist_freq = hm.get("freq_per_day")
        if hist_freq is None and isinstance(hist_n, (int, float)) and hist_n > 0:
            hist_freq = round(float(hist_n) / 516.8, 3)

        items.append({
            "strategy_id": sid,
            "name": spec.get("name"),
            "version": spec.get("version"),
            "category": spec.get("category"),
            "executable": is_exec,
            "running": running,
            "qualification_status": qstat,
            "actionable_in_current_config": act_now,
            "current_candidate": cand,
            "confirmation_stage": stage,
            "exact_rejection_reason": rsns[0] if rsns else ("Signal ready" if cand else "Waiting"),
            "wait_reasons": rsns[:3],
            "last_detected_setup": last_det.get(sid),
            "last_approved_signal": last_app.get(sid),
            "historical_signal_freq_per_day": hist_freq,
            "historical_metrics": hm,
            "live_metrics": {
                "metrics_isolated_from_history": True,
                "journal_signals": len(live_rows),
                "source_class": getattr(source, "feed_classification", "UNKNOWN") if source else "NONE",
            },
        })

    exec_running = [x for x in items if x["running"]]
    prod_cnt = sum(1 for x in items if x["qualification_status"] == "PRODUCTION")
    res_cnt = sum(1 for x in items if x["qualification_status"] == "RESEARCH")
    dis_cnt = sum(1 for x in items if x["qualification_status"] == "DISABLED_NO_DATA")
    return {
        "generated_at_utc": now_iso,
        "production_config": prod_cfg,
        "production_config_info": prod_info,
        "executable_running_count": len(exec_running),
        "qualified_production_count": prod_cnt,
        "actionable_in_current_config_count": sum(1 for x in items if x["actionable_in_current_config"]),
        "research_only_count": res_cnt,
        "disabled_count": dis_cnt,
        "strategies": items,
        "note": "Historical backtest metrics and live/paper journal counters are strictly separated.",
    }


class DeskRequestHandler(SimpleHTTPRequestHandler):
    """Custom HTTP handler for API requests and serving Web UI."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def end_headers(self):
        self._security_headers()
        super().end_headers()

    def _security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")

    def _client_ip(self):
        addr = getattr(self, "client_address", None)
        return str(addr[0]) if addr else "127.0.0.1"

    def _is_rate_limited(self, ip):
        now = time.time()
        with _AUTH_LOCK:
            hist = [ts for ts in _AUTH_FAILURES.get(ip, []) if (now - ts) <= 300.0]
            if hist:
                _AUTH_FAILURES[ip] = hist
            else:
                _AUTH_FAILURES.pop(ip, None)
            return len(hist) >= 10

    def _record_auth_failure(self, ip):
        now = time.time()
        with _AUTH_LOCK:
            hist = [ts for ts in _AUTH_FAILURES.get(ip, []) if (now - ts) <= 300.0]
            hist.append(now)
            _AUTH_FAILURES[ip] = hist

    def _clear_auth_failures(self, ip):
        with _AUTH_LOCK:
            _AUTH_FAILURES.pop(ip, None)

    def _has_valid_basic_auth(self):
        user = os.environ.get("GOLD_DESK_AUTH_USER", "").strip()
        passwd = os.environ.get("GOLD_DESK_AUTH_PASS", "")
        if not user or not passwd:
            return None  # Auth not enabled
        auth = (self.headers.get("Authorization") or "").strip()
        if not auth.lower().startswith("basic "):
            return False
        try:
            raw = base64.b64decode(auth[6:].strip()).decode("utf-8", errors="strict")
            u_in, p_in = raw.split(":", 1)
        except Exception:
            return False
        return hmac.compare_digest(u_in, user) and hmac.compare_digest(p_in, passwd)

    def _require_auth_if_configured(self):
        state = self._has_valid_basic_auth()
        if state is None or state is True:
            if state is True:
                self._clear_auth_failures(self._client_ip())
            return True
        ip = self._client_ip()
        if self._is_rate_limited(ip):
            self._json(429, {"error": "Too many failed login attempts. Try again in 5 minutes."})
            return False
        self._record_auth_failure(ip)
        try:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Gold Desk"')
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Authentication required"}).encode("utf-8"))
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass
        return False

    def _is_safe_origin(self):
        """Allow localhost, configured GOLD_DESK_ALLOWED_HOSTS, or same-host origin under Basic Auth."""
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return True  # Direct API calls from local python/curl allowed
        try:
            p = urlparse(origin)
            ohost = (p.hostname or "").lower()
            allowed_extra = {
                x.strip().lower()
                for x in (os.environ.get("GOLD_DESK_ALLOWED_HOSTS") or "").split(",")
                if x.strip()
            }
            if ohost in ("localhost", "127.0.0.1", "::1") or ohost in allowed_extra:
                return True
            if self._has_valid_basic_auth() is True:
                req_host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(":")[0].strip().lower()
                if req_host and ohost == req_host:
                    return True
            return False
        except Exception:
            return False

    def _is_authorized_mutation(self):
        """Enforce safe origin + Basic Auth (if configured) or localhost + optional DASHBOARD_ACCESS_TOKEN."""
        if not self._is_safe_origin():
            return False
        auth_state = self._has_valid_basic_auth()
        if auth_state is False:
            return False
        token = os.environ.get("DASHBOARD_ACCESS_TOKEN", "").strip()
        client_ip = self._client_ip()
        is_local = client_ip in ("127.0.0.1", "::1", "localhost")
        if token:
            hdr_tok = (self.headers.get("X-Desk-Token") or "").strip()
            auth = (self.headers.get("Authorization") or "").strip()
            bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if hdr_tok == token or bearer == token:
                return True
            if auth_state is True and hdr_tok == "":
                return True
            return False
        return is_local or (auth_state is True)

    def _cors_headers(self):
        origin = self.headers.get("Origin")
        if origin and self._is_safe_origin():
            self.send_header("Access-Control-Allow-Origin", origin)
        else:
            self.send_header("Access-Control-Allow-Origin", f"http://127.0.0.1:{PORT}")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, obj):
        body = json.dumps(obj, default=str).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors_headers()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/healthz":
            try:
                import alerts_email
                em_cfg = bool(alerts_email.is_configured())
            except Exception:
                em_cfg = False
            try:
                import alerts_whatsapp
                wa_prov = alerts_whatsapp.active_provider()
            except Exception:
                wa_prov = None
            try:
                import cloud_scan_and_paper as csp
                exit_pol = csp.get_exit_policy()["tp_mode"]
            except Exception:
                exit_pol = "PARTIAL_BE_V4"
            with state_lock:
                tot_scans = int(desk_state.get("total_scans") or 0)
                hb_utc = desk_state.get("scanner_heartbeat_utc")
                cp_stats = dict((desk_state.get("cloud_paper") or {}).get("stats") or {}) or None
            self._json(200, {
                "ok": True,
                "production_config": pp.get_production_config(),
                "real_money_disabled": not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
                "email_configured": em_cfg,
                "whatsapp_provider": wa_prov,
                "cloud_paper_enabled": (os.environ.get("GOLD_DESK_CLOUD_PAPER") == "1"),
                "exit_policy": exit_pol,
                "total_scans": tot_scans,
                "scanner_heartbeat_utc": hb_utc,
                "paper_stats": cp_stats,
            })
            return
        if not self._require_auth_if_configured():
            return
        if parsed.path == "/api/status":
            tick_data = None
            open_pos = None
            prov_snap = None
            dq_info = None
            src = current_source
            if src:
                try:
                    tick_data = src.get_tick()
                except Exception:
                    pass
                if hasattr(src, "get_open_positions"):
                    try:
                        open_pos = src.get_open_positions()
                    except Exception:
                        open_pos = None
                if hasattr(src, "get_status_snapshot"):
                    try:
                        prov_snap = src.get_status_snapshot()
                    except Exception:
                        prov_snap = None
                try:
                    dq_info = data_quality_info(src)
                except Exception:
                    dq_info = None
            perf_health = _get_performance_health()
            with state_lock:
                if open_pos is not None:
                    desk_state["open_positions"] = open_pos
                payload = dict(desk_state)
                payload["live_tick"] = tick_data
                payload["provider_telemetry"] = prov_snap
                if dq_info is not None:
                    payload["data_quality"] = dq_info
                payload["production_config"] = pp.get_production_config()
                payload["production_config_info"] = pp.get_production_config_info()
                payload["strategy_version"] = getattr(cfg, "STRATEGY_VERSION", "v4.1")
                payload["strategy_version_frozen"] = bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True))
                payload["oanda_env"] = str(getattr(cfg, "OANDA_ENV", "practice")).upper()
                payload["real_money_execution_disabled"] = not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False))
                src_cls = ((payload.get("data_quality") or {}).get("classification")
                           or (payload.get("data_quality") or {}).get("feed_classification")
                           or getattr(src, "feed_classification", None)
                           or ("DISCONNECTED" if desk_state.get("source_name") in ("OANDA_DISCONNECTED", "BIQUOTE_DISCONNECTED") else "PAPER_WEB_FEED"))
                if src_cls == "VERIFIED_BIQUOTE_LIVE" and prov_snap:
                    conn_st = prov_snap.get("connection_status") or prov_snap.get("transport_mode") or "BIQUOTE"
                    payload["environment_label"] = f"BIQUOTE FREE OTC ({conn_st} · PAPER SIM)"
                elif src_cls == "VERIFIED_OANDA_PRACTICE":
                    payload["environment_label"] = "OANDA PRACTICE (VERIFIED)"
                elif desk_state.get("source_type") == "biquote":
                    payload["environment_label"] = f"BIQUOTE ({desk_state.get('source_name', 'DISCONNECTED')})"
                else:
                    payload["environment_label"] = (
                        "OANDA PRACTICE (DEMO)" if desk_state.get("source_type") == "demo" else "PAPER WEB FEED (SIMULATION)"
                    )
            payload["performance_health"] = perf_health
            self._json(200, payload)
            return

        elif parsed.path == "/api/diagnostics":
            self._json(200, {"rows": diag.recent(int(getattr(cfg, "SIGNAL_DIAG_UI_ROWS", 30)))})
            return
        elif parsed.path == "/api/live_bar":
            # Real-time candle: scan_lock NAHI leta (scan block nahi hota); MT5 calls MT5_LOCK se serialize
            tf = (parse_qs(parsed.query).get("tf") or ["15m"])[0]
            try:
                payload = smc_chart.live_bar(current_source, tf)
            except Exception as e:
                payload = {"ok": False, "error": f"Live bar error: {e}"}
            payload["poll_ms"] = int(getattr(cfg, "LIVE_BAR_POLL_MS", 1000))
            self._json(200 if payload.get("ok") else 503, payload)
            return
        elif parsed.path == "/api/smc_chart":
            qs = parse_qs(parsed.query)
            tf = (qs.get("tf") or ["15m"])[0]
            with state_lock:
                ab, asl = desk_state.get("last_audit_buy"), desk_state.get("last_audit_sell")
            try:
                payload = smc_chart.build_chart(current_source, tf, ab, asl)
            except Exception as e:
                payload = {"ok": False, "error": f"SMC chart error: {e}"}
            self._json(200 if payload.get("ok") else 503, payload)
            return

        elif parsed.path == "/api/agent_comms":
            try:
                from agent_bus import bus
                self._json(200, {
                    "ok": True,
                    "messages": bus.get_history(60),
                    "total": len(bus.history)
                })
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/performance":
            self._json(200, _get_performance_health(force=True))
            return

        elif parsed.path == "/api/heatmap":
            tf = (parse_qs(parsed.query).get("tf") or ["15m"])[0]
            try:
                import heatmap_engine
                with state_lock:
                    audits_snap = {
                        "buy": desk_state.get("last_audit_buy"),
                        "sell": desk_state.get("last_audit_sell"),
                        "v3": desk_state.get("v3_fast_signal"),
                        "scalper": desk_state.get("scalper_signal"),
                    }
                payload = heatmap_engine.build_heatmap(current_source, tf, audits=audits_snap)
            except Exception as e:
                payload = {"ok": False, "error": f"Heatmap error: {e}"}
            self._json(200 if payload.get("ok") else 503, payload)
            return

        elif parsed.path == "/api/footprint":
            tf = (parse_qs(parsed.query).get("tf") or ["15m"])[0]
            try:
                import footprint_engine
                payload = footprint_engine.build_footprint(current_source, tf)
            except Exception as e:
                payload = {"ok": False, "error": f"Footprint error: {e}"}
            self._json(200 if payload.get("ok") else 503, payload)
            return

        elif parsed.path == "/api/advanced_desk":
            try:
                import advanced_desk_engine
                with state_lock:
                    audits_snap = {"buy": desk_state.get("last_audit_buy"), "sell": desk_state.get("last_audit_sell")}
                payload = advanced_desk_engine.build_advanced_desk_payload(current_source, audits=audits_snap)
            except Exception as e:
                payload = {"ok": False, "error": f"Advanced desk error: {e}"}
            self._json(200 if payload.get("ok") else 500, payload)
            return

        elif parsed.path == "/api/notifications_config":
            try:
                import advanced_desk_engine
                self._json(200, {"ok": True, "notifications": advanced_desk_engine.get_safety_state().get("notifications")})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/comex_orderflow":
            try:
                import comex_adapter
                tk = current_source.get_tick() if current_source else {}
                spot_mid = round((float(tk["bid"]) + float(tk["ask"])) / 2.0, 2) if (tk and tk.get("bid") and tk.get("ask")) else None
                payload = comex_adapter.get_comex_orderflow_snapshot(spot_price=spot_mid)
                self._json(200, payload)
            except Exception as e:
                self._json(500, {"ok": False, "available": False, "status": "UNAVAILABLE", "error": str(e)})
            return

        elif parsed.path == "/api/strategies":
            try:
                import strategy_registry as sr
                import advanced_desk_engine as ade
                with state_lock:
                    ab, asl = desk_state.get("last_audit_buy"), desk_state.get("last_audit_sell")
                    v3s, scs = desk_state.get("v3_fast_signal"), desk_state.get("scalper_signal")
                gates = ade.check_entry_gates(current_source, ignore_time=(desk_state.get("source_type") == "demo"))
                sel = (asl or {}).get("strategy_selection") or (ab or {}).get("strategy_selection") or sr.select_production_strategy({"data_quality_ok": True})
                statuses_5 = sr.evaluate_multi_strategy_dashboard(current_source, ab, asl, scalper_sig=scs, v3_sig=v3s)
                self._json(200, {
                    "ok": True,
                    "production_config": pp.get_production_config(),
                    "production_config_info": pp.get_production_config_info(),
                    "strategies": sr.list_strategies(include_research=True),
                    "selection": sel,
                    "strategy_statuses": statuses_5,
                    "buy_state_10": (ab or {}).get("state_machine_10"),
                    "sell_state_10": (asl or {}).get("state_machine_10"),
                    "active_blockers": gates.get("blocked_by", []),
                })
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/strategy_statuses":
            try:
                import strategy_registry as sr
                with state_lock:
                    ab, asl = desk_state.get("last_audit_buy"), desk_state.get("last_audit_sell")
                    v3s, scs = desk_state.get("v3_fast_signal"), desk_state.get("scalper_signal")
                self._json(200, {
                    "ok": True,
                    "statuses": sr.evaluate_multi_strategy_dashboard(current_source, ab, asl, scalper_sig=scs, v3_sig=v3s),
                    "buy_zones": ((ab or {}).get("agent_3") or {}).get("candidate_zones", []),
                    "sell_zones": ((asl or {}).get("agent_3") or {}).get("candidate_zones", []),
                })
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/strategy_diagnostics":
            try:
                with state_lock:
                    ab, asl = desk_state.get("last_audit_buy"), desk_state.get("last_audit_sell")
                    v3s, scs = desk_state.get("v3_fast_signal"), desk_state.get("scalper_signal")
                    rt = desk_state.setdefault("strategy_runtime", {})
                diag_payload = build_strategy_diagnostics(current_source, ab=ab, asl=asl, scs=scs, v3s=v3s, runtime_state=rt)
                self._json(200, {"ok": True, **diag_payload})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/missed_opportunities":
            try:
                import missed_opportunity_tracker as mot
                if current_source:
                    m5_b = current_source.get_rates("M5", 80)
                    if m5_b:
                        mot.evaluate_missed_opportunities(m5_b)
                self._json(200, {"ok": True, **mot.compute_missed_opportunity_summary()})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/forward_test":
            try:
                ft_dir = os.path.join(HERE, "logs", "forward_tests")
                runs = []
                if os.path.isdir(ft_dir):
                    for fn in sorted(os.listdir(ft_dir), reverse=True):
                        if fn.endswith(".json"):
                            with open(os.path.join(ft_dir, fn), encoding="utf-8") as f:
                                runs.append(json.load(f))
                            if len(runs) >= 5:
                                break
                self._json(200, {"ok": True, "runs": runs, "available": len(runs) > 0})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/backtest_reports":
            try:
                rep_json = os.path.join(HERE, "research", "strategy_comparison.json")
                data = json.load(open(rep_json, encoding="utf-8")) if os.path.exists(rep_json) else {}
                self._json(200, {"ok": True, "available": bool(data), "report": data})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/system_health":
            try:
                import advanced_desk_engine as ade
                import comex_adapter
                import db_store
                gates = ade.check_entry_gates(current_source, ignore_time=(desk_state.get("source_type") == "demo"))
                comex_snap = comex_adapter.get_comex_orderflow_snapshot()
                db_h = db_store.check_db_health()
                stream_h = current_source.stream_health() if current_source and hasattr(current_source, "stream_health") else (
                    (current_source.get_status_snapshot().get("stream_health") if current_source and hasattr(current_source, "get_status_snapshot") else {"connected": False, "mode": "POLLING"})
                )
                prov_snap = current_source.get_status_snapshot() if current_source and hasattr(current_source, "get_status_snapshot") else None
                self._json(200, {
                    "ok": True,
                    "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
                    "strategy_version_frozen": bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True)),
                    "production_config": pp.get_production_config(),
                    "production_config_info": pp.get_production_config_info(),
                    "provider_telemetry": prov_snap,
                    "feed": gates["feed"],
                    "broker_verification": gates["broker_verification"],
                    "entry_gates": {
                        "allowed": gates["allowed"],
                        "blocked_by": gates["blocked_by"],
                        "reasons": gates["reasons"],
                        "risk": gates["risk"],
                        "auto_real_money_locked": gates["auto_real_money_locked"],
                    },
                    "calendar_status": gates["calendar"].get("status"),
                    "calendar_coverage_warning": gates["calendar"].get("coverage_warning"),
                    "safety_controls": gates["safety"],
                    "comex_status": comex_snap.get("status", "UNAVAILABLE"),
                    "db_health": db_h,
                    "stream_health": stream_h,
                    "oanda_strict_no_fallback": True,
                    "oanda_auth_error": desk_state.get("oanda_auth_error"),
                    "silent_fallback_blocked": bool(desk_state.get("silent_fallback_blocked")),
                    "scanner_watchdog": {
                        "is_running": desk_state.get("is_running"),
                        "total_scans": desk_state.get("total_scans"),
                        "last_scan_time": desk_state.get("last_scan_time"),
                        "scanner_heartbeat_utc": desk_state.get("scanner_heartbeat_utc"),
                        "last_error": desk_state.get("error_message"),
                    },
                })
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/scan_now":
            if not self._is_safe_origin():
                self._json(403, {"error": "Forbidden"})
                return
            # Immediate manual scan trigger
            threading.Thread(target=perform_scan, daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps({"status": "scan_triggered"}).encode("utf-8"))
            return

        super().do_GET()

    def do_POST(self):
        if not self._require_auth_if_configured():
            return
        if not self._is_authorized_mutation():
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Forbidden: Unauthorized origin or missing DASHBOARD_ACCESS_TOKEN."}).encode("utf-8"))
            return

        parsed = urlparse(self.path)
        if parsed.path == "/api/set_mode":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)
            try:
                data = json.loads(body.decode("utf-8"))
                mode = data.get("mode", "auto")
                scenario = data.get("scenario", "random")
                with state_lock:
                    desk_state["source_type"] = mode
                    # Naye mode par switch hone par active signal clear karein taake demo/live mix na hon
                    desk_state["active_signal"] = None
                init_source(mode, scenario=scenario)
                threading.Thread(target=perform_scan, daemon=True).start()

                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self._cors_headers()
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok", "mode": mode}).encode("utf-8"))
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))
            return

        elif parsed.path == "/api/clear_signal":
            with state_lock:
                desk_state["active_signal"] = None
            add_log("Active signal banner cleared by user.")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps({"status": "cleared"}).encode("utf-8"))
            return

        elif parsed.path == "/api/test_email":
            try:
                import alerts_email
                import time_utils as tu
                if not alerts_email.is_configured():
                    self._json(400, {"ok": False, "error": "Email not configured (set SMTP_USER, SMTP_APP_PASSWORD, EMAIL_TO)"})
                    return
                dual = tu.format_dual_time()
                sent = bool(alerts_email.send_alert(
                    "[GOLD DESK TEST] Cloud Server Email Verified",
                    (
                        "[GOLD DESK TEST] Live Server Email Alert Verified\n"
                        f"Time   : {dual['pkt']} | {dual['ny']}\n"
                        "Config : SCALPER_ONLY v4.1 (REAL MONEY DISABLED)\n"
                        "Status : 24/7 Continuous Scanner Active\n"
                    ),
                ))
                if sent:
                    self._json(200, {"ok": True, "sent": True, "recipients_count": len(alerts_email.recipients())})
                else:
                    self._json(502, {"ok": False, "sent": False, "error": "SMTP send failed"})
            except Exception as e:
                self._json(500, {"ok": False, "sent": False, "error": str(e)})
            return

        elif parsed.path == "/api/emergency_stop":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                import advanced_desk_engine
                data = json.loads(body.decode("utf-8") or "{}")
                cur = advanced_desk_engine.get_safety_state()
                enabled = bool(data["enabled"]) if "enabled" in data else (not cur.get("emergency_stop", False))
                confirm_rec = bool(data.get("confirm_recovery", False))
                st = advanced_desk_engine.set_emergency_stop(
                    enabled,
                    data.get("reason", ""),
                    confirm_recovery=True if enabled else confirm_rec,
                )
                if enabled:
                    with state_lock:
                        desk_state["active_signal"] = None
                        desk_state["v3_fast_signal"] = None
                        desk_state["scalper_signal"] = None
                add_log(f"Safety Control: Emergency Stop {'ENABLED' if enabled else 'RESUMED'}")
                self._json(200, {"ok": True, "safety_controls": st})
            except Exception as e:
                self._json(400, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/notifications_config":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                import advanced_desk_engine
                data = json.loads(body.decode("utf-8") or "{}")
                st = advanced_desk_engine.update_notifications_config(data)
                self._json(200, {"ok": True, "notifications": st.get("notifications")})
            except Exception as e:
                self._json(400, {"ok": False, "error": str(e)})
            return

        elif parsed.path == "/api/reset_limits":
            # Safety: open trade ho to reset nahi. Aaj ke rows (daily loss/consecutive losses) kabhi delete nahi hote,
            # sirf purane dino ka record archive hota hai.
            try:
                open_pos = current_source.get_open_positions() if current_source and hasattr(current_source, "get_open_positions") else []
            except Exception as e:
                self._json(409, {"status": "error", "error": f"Open positions check nahi hua ({e})"})
                return
            if open_pos:
                add_log("Reset blocked: pehle open trades band karein.")
                self._json(409, {"status": "error", "error": "Open trades ke dauran reset allowed nahi"})
                return
            journal_path = coord.journal_for(current_source)
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            try:
                with coord._journal_lock:
                    rows = coord._read_journal(journal_path)
                    if rows:
                        import shutil
                        bk = os.path.join(HERE, f"signals_log_backup_{int(time.time())}.csv")
                        shutil.copyfile(journal_path, bk)
                        add_log(f"Journal backed up to {os.path.basename(bk)}")
                    keep = [r for r in rows if r.get("ts_utc", "")[:10] == today]
                    with open(journal_path, "w", newline="", encoding="utf-8") as f:
                        w = csv.DictWriter(f, fieldnames=coord.FIELDS, extrasaction="ignore")
                        w.writeheader()
                        w.writerows(keep)
            except Exception as e:
                add_log(f"Reset error: {e}")
                self._json(500, {"status": "error", "error": str(e)})
                return
            with state_lock:
                desk_state["signals_history"] = load_journal_history()
                desk_state["active_signal"] = None
            add_log("Purana journal archive ho gaya. Aaj ke daily-loss limits barqarar hain.")
            threading.Thread(target=perform_scan, daemon=True).start()
            self._json(200, {"status": "cleared"})
            return
        elif parsed.path == "/api/execute_trade":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
                side = str(data.get("side", "")).upper()
                req_lot = data.get("lot")
                # Client ke SL/TP par bharosa nahi: server fresh audit se nikalta hai
                if not _exec_lock.acquire(blocking=False):
                    self._json(409, {"success": False, "error": "Pichla order abhi process ho raha hai (duplicate block)"})
                    return
                try:
                    with scan_lock:
                        ok, err, prm, _audit = validate_manual_order(current_source, side, req_lot)
                    if not ok:
                        diag.record_rejection(side, "MANUAL", err, source=current_source,
                                              signal_id=(_audit or {}).get("key"))
                        add_log(f"ORDER REJECTED: {err}")
                        self._json(400, {"success": False, "error": err})
                        return
                    comment = str(data.get("comment", cfg.TRADE_COMMENT))[:31]
                    _req_px = None
                    try:
                        _tk = current_source.get_tick() or {}
                        _req_px = _tk.get("ask") if side == "BUY" else _tk.get("bid")
                    except Exception:
                        pass
                    res, tp = execute_plan(current_source, side, prm["lot"], prm["a4"], comment)
                    diag.record_execution((_audit or {}).get("key"), side, "MANUAL", res, prm["a4"],
                                          requested_price=None if prm["a4"].get("order_type") == "LIMIT" else _req_px,
                                          source=current_source)
                finally:
                    _exec_lock.release()
                add_log(f"MANUAL ORDER: {side} {prm['lot']} lot [{prm['a4'].get('order_type', 'MARKET')}] SL {prm['sl']} TP {tp} (server-validated)")
                if res.get("success"):
                    add_log(f"ORDER EXECUTED: {res.get('comment')}")
                    if res.get("order") is not None:
                        _ticket_side_adapted[res.get("order")] = prm["adapted"]
                        save_manager_state()
                    sig_key = (_audit or {}).get("key", "NA")
                    coord.log_signal({
                        "symbol": desk_state["symbol"], "side": side, "grade": "MANUAL-EXEC",
                        "entry": res.get("price"), "sl": prm["sl"], "tp1": prm["tp1"], "tp2": prm["tp2"],
                        "lot": prm["lot"], "risk_usd": prm["risk_usd"],
                        "key": f"MANUAL_{sig_key}|{int(time.time())}", "status": "PENDING" if res.get("pending") else "OPEN"
                    }, journal_path=coord.journal_for(current_source))
                    with state_lock:
                        desk_state["active_signal"] = None
                else:
                    add_log(f"ORDER FAILED: {res.get('error')}")
                self._json(200, res)
            except Exception as e:
                self._json(500, {"success": False, "error": str(e)})
            return

        elif parsed.path == "/api/toggle_auto_exec":
            with state_lock:
                desk_state["auto_execution"] = not desk_state["auto_execution"]
                new_status = desk_state["auto_execution"]
            add_log(f"Auto-Trader Mode switched to: {'ENABLED (ON)' if new_status else 'DISABLED (OFF)'}")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok", "auto_execution": new_status}).encode("utf-8"))
            return

        elif parsed.path == "/api/close_trade":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
                ticket = int(data.get("ticket"))
                add_log(f"Closing position #{ticket}...")
                if current_source and hasattr(current_source, "close_position"):
                    res = current_source.close_position(ticket)
                    add_log(f"Position #{ticket}: {res.get('comment') if res.get('success') else res.get('error')}")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self._cors_headers()
                    self.end_headers()
                    self.wfile.write(json.dumps(res).encode("utf-8"))
                else:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "error": "No close capability"}).encode("utf-8"))
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode("utf-8"))
            return

        elif parsed.path == "/api/test_whatsapp":
            try:
                import alerts_whatsapp
                alerts_whatsapp.load_dotenv_file(os.path.join(HERE, ".env"))
                prov = alerts_whatsapp.active_provider()
                if not prov:
                    self._json(400, {"ok": False, "provider": None, "error": "WhatsApp not configured in .env"})
                    return
                ok = alerts_whatsapp.send_alert("[GOLD DESK] Manual test WhatsApp alert verified.")
                self._json(200 if ok else 502, {"ok": bool(ok), "provider": prov})
            except Exception as e:
                self._json(500, {"ok": False, "error": str(e)})
            return

        self.send_response(404)
        self.end_headers()


class _DeskHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    request_queue_size = 64


def start_server():
    global PORT
    _load_dotenv_if_present()
    PORT = int(os.environ.get("PORT") or os.environ.get("GOLD_DESK_PORT", str(PORT)))
    bind_host = os.environ.get("GOLD_DESK_HOST", "127.0.0.1").strip() or "127.0.0.1"
    auth_user = os.environ.get("GOLD_DESK_AUTH_USER", "").strip()
    auth_pass = os.environ.get("GOLD_DESK_AUTH_PASS", "")
    ok_bind, err_bind = validate_bind_security(bind_host, auth_user, auth_pass)
    if not ok_bind:
        raise RuntimeError(err_bind)

    applied = cfg.load_yaml_overrides()
    if applied:
        print(f"[CONFIG] Loaded {len(applied)} live overrides from {cfg.YAML_CONFIG_FILE}")
    env_src = (os.environ.get("GOLD_DESK_SOURCE") or "").strip().lower()
    if env_src in ("biquote", "oanda", "web", "demo", "auto", "mt5"):
        desk_state["source_type"] = env_src
    os.makedirs(WEB_DIR, exist_ok=True)
    try:
        import db_store
        db_store.run_migrations()
    except Exception:
        pass
    load_manager_state()
    init_source(desk_state["source_type"])

    # Launch background agent thread
    agent_thread = threading.Thread(target=background_agent_loop, daemon=True)
    agent_thread.start()

    server = _DeskHTTPServer((bind_host, PORT), DeskRequestHandler)
    print("\n" + "=" * 60)
    print("  🚀 GOLD MT5 DESK - AUTONOMOUS WEB SERVER ACTIVE")
    print(f"  👉 Dashboard URL: http://{bind_host}:{PORT}")
    print(f"  🔐 Basic Auth   : {'ENABLED' if (auth_user and auth_pass) else 'LOCALHOST ONLY'}")
    print(f"  Auto-scanning market every {cfg.SCAN_INTERVAL_SEC} seconds in background.")
    print("=" * 60 + "\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        with state_lock:
            desk_state["is_running"] = False
        if current_source:
            current_source.shutdown()
        server.server_close()


if __name__ == "__main__":
    start_server()
