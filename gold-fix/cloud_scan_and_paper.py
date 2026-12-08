"""
cloud_scan_and_paper.py - Serverless 5-Minute Cloud Scanner, Stateful Paper Trader & WhatsApp/Telegram Dispatcher
Designed for 100% free 24/7 execution on GitHub Actions (cron every 5 min, zero credit card) or any cron/Linux host.
Strictly enforces:
  - Frozen v4.1 SCALPER_ONLY policy (AUTO_EXEC_ALLOW_REAL_ACCOUNT = False)
  - Max 1 pending or active paper trade at any time (PROD_FORWARD_50_15R: 50%@1.5R + BE@1.5R + 50%@2.5R, $0.37 cost)
  - Bar-by-bar SL-first evaluation across closed Biquote M5 candles
  - Deduplicated WhatsApp & Telegram signal + outcome notifications
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import alerts_telegram as tg
import alerts_whatsapp as wa
import agent_scalper as scap
import biquote_client as bqc
import gold_config as cfg
import production_policy as pp
import smc_chart

DEFAULT_STATE_PATH = os.path.join(HERE, "logs", "cloud_paper_state.json")
SPREAD_COST_USD = 0.37
EXPIRY_M5_BARS = 4
MAX_HOLD_M5_BARS = 48


def _iso_utc(ts: int | float | None = None) -> str:
    if ts is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_state() -> dict:
    return {
        "version": 1,
        "production_config": "SCALPER_ONLY",
        "real_money_execution_disabled": True,
        "active_trade": None,
        "closed_trades": [],
        "seen_keys": [],
        "seen_scenarios": [],
        "stats": {
            "total_runs": 0,
            "signals_emitted": 0,
            "closed_count": 0,
            "wins": 0,
            "losses": 0,
            "net_r": 0.0,
            "last_run_utc": None,
            "last_bid": None,
            "last_ask": None,
            "last_reason": None,
        },
    }


def load_state(path: str) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                base = _default_state()
                base.update(data)
                base["stats"] = {**_default_state()["stats"], **(data.get("stats") or {})}
                return base
        except Exception:
            pass
    return _default_state()


def save_state(path: str, state: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, default=str)
    os.replace(tmp, path)


def _record_closed(state: dict, tr: dict, exit_price: float, outcome: str, gross_r: float, bar_ts: int) -> None:
    sl_dist = max(0.25, float(tr["sl_dist"]))
    unfilled = outcome in ("INVALIDATED", "EXPIRED")
    cost_r = 0.0 if unfilled else (SPREAD_COST_USD / sl_dist)
    net_r = 0.0 if unfilled else round(float(gross_r) - cost_r, 4)
    closed = {
        "key": tr["key"],
        "side": tr["side"],
        "strategy_id": tr["strategy_id"],
        "filled": not unfilled,
        "entry": tr["entry"],
        "sl": tr["sl"],
        "tp1": tr["tp1"],
        "tp2": tr["tp2"],
        "exit_price": round(float(exit_price), 2),
        "outcome": outcome,
        "gross_r": round(float(gross_r), 4),
        "cost_r": round(cost_r, 4),
        "net_r": net_r,
        "be_moved": bool(tr.get("be_moved", False)),
        "opened_utc": tr.get("opened_utc") or tr.get("created_utc"),
        "closed_utc": _iso_utc(bar_ts),
    }
    state["closed_trades"].append(closed)
    state["closed_trades"] = state["closed_trades"][-200:]
    st = state["stats"]
    filled_list = [x for x in state["closed_trades"] if x.get("filled", True)]
    st["closed_count"] = len(filled_list)
    st["wins"] = sum(1 for x in filled_list if float(x.get("net_r") or 0.0) > 0.0)
    st["losses"] = sum(1 for x in filled_list if float(x.get("net_r") or 0.0) <= 0.0)
    st["net_r"] = round(sum(float(x.get("net_r") or 0.0) for x in filled_list), 4)
    state["active_trade"] = None


def step_active_trade(state: dict, m5: dict, *, send_alerts: bool = True) -> list[str]:
    """Advance active pending/open paper trade bar-by-bar across closed M5 bars (SL-first)."""
    events: list[str] = []
    tr = state.get("active_trade")
    if not isinstance(tr, dict):
        return events

    times = m5.get("time") or []
    highs = m5.get("high") or []
    lows = m5.get("low") or []
    closes = m5.get("close") or []
    last_checked = int(tr.get("last_bar_checked") or tr.get("signal_bar_time") or 0)

    for idx in range(len(times)):
        bts = int(times[idx])
        if bts <= last_checked:
            continue
        tr["last_bar_checked"] = bts
        h = float(highs[idx])
        l = float(lows[idx])
        c = float(closes[idx])
        side = tr["side"]
        entry = float(tr["entry"])
        sl_dist = max(0.25, float(tr["sl_dist"]))

        if tr["status"] == "PENDING":
            tr["wait_bars"] = int(tr.get("wait_bars") or 0) + 1
            # 1. Conservative pre-entry SL invalidation check first
            pre_invalid = (l <= float(tr["sl"])) if side == "BUY" else (h >= float(tr["sl"]))
            if pre_invalid:
                _record_closed(state, tr, float(tr["sl"]), "INVALIDATED", 0.0, bts)
                events.append(f"INVALIDATED:{tr['key']}")
                if send_alerts:
                    tg.notify_outcome(tr["key"], "SIGNAL_INVALIDATED", price=c, r_mult=0.0)
                break
            # 2. Check limit fill
            filled = (l <= entry) if side == "BUY" else (h >= entry)
            if filled:
                tr["status"] = "OPEN"
                tr["opened_bar_time"] = bts
                tr["opened_utc"] = _iso_utc(bts)
                tr["held_bars"] = 0
                events.append(f"FILLED:{tr['key']}")
                if send_alerts:
                    tg.notify_outcome(tr["key"], "ENTRY_TRIGGERED", price=entry)
                continue
            # 3. Check 4-bar expiry
            if tr["wait_bars"] >= EXPIRY_M5_BARS:
                _record_closed(state, tr, c, "EXPIRED", 0.0, bts)
                events.append(f"EXPIRED:{tr['key']}")
                if send_alerts:
                    tg.notify_outcome(tr["key"], "SIGNAL_EXPIRED", price=c, r_mult=0.0)
                break
            continue

        if tr["status"] == "OPEN":
            tr["held_bars"] = int(tr.get("held_bars") or 0) + 1
            cur_sl = float(tr["cur_sl"])
            tp1 = float(tr["tp1"])
            tp2 = float(tr["tp2"])
            be_moved = bool(tr.get("be_moved", False))

            # 1. SL hit check FIRST (conservative)
            sl_hit = (l <= cur_sl) if side == "BUY" else (h >= cur_sl)
            if sl_hit:
                if be_moved:
                    _record_closed(state, tr, cur_sl, "BE_AFTER_TP1", 0.75, bts)
                    events.append(f"BE_AFTER_TP1:{tr['key']}")
                    if send_alerts:
                        tg.notify_outcome(tr["key"], "BREAKEVEN_EXIT", price=cur_sl, r_mult=0.75)
                else:
                    _record_closed(state, tr, cur_sl, "SL_HIT", -1.0, bts)
                    events.append(f"SL_HIT:{tr['key']}")
                    if send_alerts:
                        tg.notify_outcome(tr["key"], "SL_HIT", price=cur_sl, r_mult=-1.0)
                break

            # 2. TP1 partial (50% @ +1.5R + move SL to entry)
            tp1_hit = (not be_moved) and ((h >= tp1) if side == "BUY" else (l <= tp1))
            if tp1_hit:
                tr["be_moved"] = True
                tr["cur_sl"] = entry
                be_moved = True
                events.append(f"TP1_HIT:{tr['key']}")
                if send_alerts:
                    tg.notify_outcome(tr["key"], "TP1_HIT", price=tp1, r_mult=0.75)

            # 3. TP2 target (+2.5R on remaining 50% -> +2.0R gross)
            tp2_hit = (h >= tp2) if side == "BUY" else (l <= tp2)
            if tp2_hit:
                _record_closed(state, tr, tp2, "TP2_HIT", 2.0, bts)
                events.append(f"TP2_HIT:{tr['key']}")
                if send_alerts:
                    tg.notify_outcome(tr["key"], "TP2_HIT", price=tp2, r_mult=2.0)
                break

            # 4. Max hold exit (48 M5 bars = 4h)
            if tr["held_bars"] >= MAX_HOLD_M5_BARS:
                rem_r = ((c - entry) / sl_dist) if side == "BUY" else ((entry - c) / sl_dist)
                gross_r = (0.75 + 0.5 * rem_r) if be_moved else rem_r
                _record_closed(state, tr, c, "TIME_EXIT", gross_r, bts)
                events.append(f"TIME_EXIT:{tr['key']}")
                break

    return events


def run_once(
    state_path: str = DEFAULT_STATE_PATH,
    *,
    dry_run: bool = False,
    src=None,
    ignore_time: bool = False,
) -> dict:
    wa.load_dotenv_file(os.path.join(HERE, ".env"))
    assert not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)), "Real-money execution must stay disabled"
    prod_cfg = pp.get_production_config("SCALPER_ONLY")

    state = load_state(state_path)
    state["stats"]["total_runs"] = int(state["stats"].get("total_runs") or 0) + 1
    state["stats"]["last_run_utc"] = _iso_utc()

    if src is None:
        src = bqc.BiquoteSource(enable_stream=False)

    tk = src.get_tick() or {}
    m5 = src.get_rates("M5", 120) or {}
    state["stats"]["last_bid"] = tk.get("bid")
    state["stats"]["last_ask"] = tk.get("ask")

    trade_events = step_active_trade(state, m5, send_alerts=not dry_run)
    new_signal = None
    reason = "NO_S1_TRIGGER"

    if state.get("active_trade") is not None:
        reason = f"ACTIVE_TRADE_OPEN:{state['active_trade']['key']}"
    else:
        sig = scap.evaluate_scalper_signal(src, ignore_time=ignore_time, production_config=prod_cfg)
        if sig:
            ok_pol, _, pol_rsn = pp.is_signal_actionable(sig, mode=prod_cfg)
            skey = str(sig.get("key") or "")
            if not ok_pol:
                reason = f"POLICY_BLOCK:{pol_rsn}"
            elif skey in (state.get("seen_keys") or []):
                reason = f"DUPLICATE_KEY:{skey}"
            else:
                a4 = sig.get("agent_4") or {}
                m5_times = m5.get("time") or []
                bar_ts = int(m5_times[-1]) if m5_times else int(tk.get("time") or 0)
                otype = str(a4.get("order_type") or sig.get("order_type") or "MARKET").upper()
                status = "OPEN" if otype == "MARKET" else "PENDING"
                state["active_trade"] = {
                    "key": skey,
                    "side": sig["side"],
                    "strategy_id": sig.get("strategy_id", "S1_M5_DISP_ACTIVE"),
                    "order_type": otype,
                    "status": status,
                    "entry": float(a4.get("entry") or sig["entry"]),
                    "sl": float(a4.get("sl") or sig["sl"]),
                    "cur_sl": float(a4.get("sl") or sig["sl"]),
                    "tp1": float(a4.get("tp1") or sig["tp1"]),
                    "tp2": float(a4.get("tp2") or sig["tp2"]),
                    "sl_dist": float(a4.get("sl_distance") or sig.get("risk_usd") or 5.0),
                    "be_moved": False,
                    "wait_bars": 0,
                    "held_bars": 0,
                    "signal_bar_time": bar_ts,
                    "last_bar_checked": bar_ts,
                    "created_utc": _iso_utc(bar_ts),
                    "opened_utc": _iso_utc(bar_ts) if status == "OPEN" else None,
                }
                state["seen_keys"] = (list(state.get("seen_keys") or []) + [skey])[-200:]
                state["stats"]["signals_emitted"] = int(state["stats"].get("signals_emitted") or 0) + 1
                reason = f"NEW_SIGNAL:{skey}"
                new_signal = {
                    "key": skey,
                    "side": sig["side"],
                    "order_type": otype,
                    "entry": state["active_trade"]["entry"],
                    "sl": state["active_trade"]["sl"],
                    "tp1": state["active_trade"]["tp1"],
                    "tp2": state["active_trade"]["tp2"],
                }
                if not dry_run:
                    tg.notify_signal(sig, production_config=prod_cfg)
                    wa.notify_signal(sig, production_config=prod_cfg)
        else:
            if str(tk.get("market_state") or "").lower() == "closed":
                reason = "MARKET_CLOSED"
            elif bool(tk.get("is_stale")):
                reason = f"STALE_TICK:{tk.get('age_sec')}s"

    # Optional Scenario A/B advisory alert (strictly when WHATSAPP_NOTIFY_SCENARIOS=1)
    scenario_alerts: list[str] = []
    if not dry_run and os.environ.get("WHATSAPP_NOTIFY_SCENARIOS") == "1" and wa.is_configured():
        try:
            for sc in smc_chart.build_conditional_scenarios(src):
                if sc.get("status") == "TRIGGER_READY":
                    sc_key = f"{sc.get('id')}:{sc.get('bar_time_sec')}"
                    if sc_key not in (state.get("seen_scenarios") or []):
                        if wa.notify_scenario(sc):
                            scenario_alerts.append(sc_key)
                            state["seen_scenarios"] = (list(state.get("seen_scenarios") or []) + [sc_key])[-200:]
        except Exception:
            pass

    state["stats"]["last_reason"] = reason
    if not dry_run:
        save_state(state_path, state)

    return {
        "ok": True,
        "dry_run": dry_run,
        "production_config": prod_cfg,
        "real_money_disabled": True,
        "whatsapp_provider": wa.active_provider(),
        "tick": {k: tk.get(k) for k in ("bid", "ask", "spread", "market_state", "source_time_iso", "age_sec")},
        "reason": reason,
        "trade_events": trade_events,
        "new_signal": new_signal,
        "scenario_alerts": scenario_alerts,
        "active_trade": state.get("active_trade"),
        "stats": state.get("stats"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Serverless Cloud Gold Desk 5m Scanner & Paper Trader")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate without mutating state or sending messages")
    parser.add_argument("--send-test", action="store_true", help="Send test WhatsApp message and exit")
    parser.add_argument("--state-file", default=DEFAULT_STATE_PATH, help="Path to persistent cloud paper JSON state")
    args = parser.parse_args()

    wa.load_dotenv_file(os.path.join(HERE, ".env"))
    if args.send_test:
        prov = wa.active_provider()
        if not prov:
            print(json.dumps({"ok": False, "error": "WhatsApp provider not configured in env/secrets"}))
            return 2
        ok = wa.send_alert(f"[GOLD DESK CLOUD] Test WhatsApp alert verified via {prov} ({_iso_utc()}).")
        print(json.dumps({"ok": bool(ok), "provider": prov}))
        return 0 if ok else 1

    res = run_once(state_path=args.state_file, dry_run=bool(args.dry_run))
    print(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
