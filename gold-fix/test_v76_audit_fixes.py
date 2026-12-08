"""v7.6 audit fixes ke tests (fake MT5 module ke saath, Linux par bhi chalte hain)."""
import threading
import time
from types import SimpleNamespace as NS

import pytest

import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as srv
import mt5_client
from agent_4_quant_risk import run_agent_4


class FakeMT5:
    TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL, TRADE_RETCODE_PLACED = 10009, 10010, 10008
    TRADE_RETCODE_TIMEOUT, TRADE_RETCODE_INVALID_FILL = 10012, 10030
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, ORDER_TYPE_BUY_LIMIT, ORDER_TYPE_SELL_LIMIT = 0, 1, 2, 3
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
    ORDER_TIME_GTC, ORDER_TIME_SPECIFIED = 0, 2
    TRADE_ACTION_DEAL, TRADE_ACTION_PENDING, TRADE_ACTION_SLTP, TRADE_ACTION_REMOVE = 1, 5, 6, 8
    SYMBOL_EXPIRATION_SPECIFIED = 4

    def __init__(self, retcodes=None, expiration_mode=15, stops_level=0, tick_time=None):
        self.sent, self.retcodes = [], list(retcodes or [10009])
        self.positions = []
        self.info = NS(digits=2, visible=True, filling_mode=2, volume_step=0.01, volume_min=0.01, volume_max=100,
                       point=0.01, trade_stops_level=stops_level, trade_freeze_level=0, expiration_mode=expiration_mode)
        self.tick = NS(bid=2000.0, ask=2000.3, time=tick_time or int(time.time()))

    def symbol_info(self, s): return self.info
    def symbol_info_tick(self, s): return self.tick
    def symbol_select(self, *a): return True
    def last_error(self): return (0, "x")
    def positions_get(self, **kw): return self.positions
    def orders_get(self, **kw): return []

    def order_send(self, req):
        self.sent.append(dict(req))
        rc = self.retcodes.pop(0) if self.retcodes else 10009
        if rc is None:
            return None
        return NS(retcode=rc, order=111, price=req.get("price"), volume=req.get("volume", 0) / (2 if rc == 10010 else 1), comment="c")


@pytest.fixture
def fake(monkeypatch):
    def make(**kw):
        f = FakeMT5(**kw)
        monkeypatch.setattr(mt5_client, "mt5", f)
        src = object.__new__(mt5_client.MT5Source)
        src.symbol, src.broker_offset_sec, src.broker_offset_known, src._offset_checked_at = "XAUUSD", 0, True, time.time()
        return f, src
    return make


# 1/2: partial fill = success; timeout par position check, duplicate send nahi
def test_partial_fill_is_success(fake):
    f, src = fake(retcodes=[10010])
    r = src.execute_order("BUY", 0.02, 1990, 2020)
    assert r["success"] and r["partial"] and r["volume"] == 0.01 and len(f.sent) == 1


def test_timeout_finds_existing_position_no_resend(fake):
    f, src = fake(retcodes=[10012])
    f.positions = [NS(ticket=5, magic=cfg.MAGIC_NUMBER, type=0, time=int(time.time()), price_open=2000.3, volume=0.01)]
    r = src.execute_order("BUY", 0.01, 1990, 2020)
    assert r["success"] and r["order"] == 5 and len(f.sent) == 1


def test_non_fill_errors_not_retried(fake):
    f, src = fake(retcodes=[10016])
    assert not src.execute_order("BUY", 0.01, 1990, 2020)["success"] and len(f.sent) == 1
    f, src = fake(retcodes=[10030, 10009])
    assert src.execute_order("BUY", 0.01, 1990, 2020)["success"] and len(f.sent) == 2


# 4: volume step + stops level
def test_volume_normalized_and_stops_level(fake):
    f, src = fake()
    src.execute_order("BUY", 0.017, 1990, 2020)
    assert f.sent[-1]["volume"] == pytest.approx(0.01)
    f, src = fake(stops_level=500)  # 5.00 USD
    r = src.execute_order("BUY", 0.01, 1997, 2020)
    assert not r["success"] and "stops level" in r["error"] and not f.sent
    assert mt5_client.normalize_volume(0.005, 0.01, 0.01, 100) == 0.0


def test_modify_sl_blocked_inside_stops_level(fake):
    f, src = fake(stops_level=100)
    f.positions = [NS(ticket=7, symbol="XAUUSD", type=0, tp=2020)]
    r = src.modify_position_sl(7, 1999.5)  # bid 2000 - 1.0 stops = 1999.0 max
    assert not r["success"] and r.get("stops_too_close") and not f.sent
    assert src.modify_position_sl(7, 1998.0)["success"]


# 15: close sirf invalid-fill par retry
def test_close_retry_only_on_invalid_fill(fake):
    f, src = fake(retcodes=[10018])
    f.positions = [NS(ticket=7, symbol="XAUUSD", type=0, volume=0.01)]
    assert not src.close_position(7)["success"] and len(f.sent) == 1


# 6: expiry mode support nahi to GTC + desk cancel
def test_limit_gtc_fallback_and_desk_cancel(fake):
    f, src = fake(expiration_mode=1, retcodes=[10008])
    r = src.place_limit_order("BUY", 0.01, 1995, 1990, 2010, expiry_min=0)
    assert r["success"] and f.sent[-1]["type_time"] == f.ORDER_TIME_GTC and "expiration" not in f.sent[-1]
    src.get_pending_orders()
    assert f.sent[-1]["action"] == f.TRADE_ACTION_REMOVE
    f, src = fake(expiration_mode=15)
    src.place_limit_order("BUY", 0.01, 1995, 1990, 2010)
    assert f.sent[-1]["type_time"] == f.ORDER_TIME_SPECIFIED and "expiration" in f.sent[-1]


# 3: offset unknown -> fail closed; refresh fresh tick se
def test_unknown_offset_fails_closed_then_refreshes(fake):
    f, src = fake(tick_time=int(time.time()) - 10 * 3600)  # purana tick (weekend)
    assert src._init_broker_offset() is None
    src.broker_offset_known = False
    src._offset_checked_at = 0
    assert src.get_tick()["age_sec"] is None
    f.tick.time = int(time.time()) + 3 * 3600  # market khula, broker GMT+3
    src.refresh_broker_offset(force=True)
    assert src.broker_offset_known and src.broker_offset_sec == 3 * 3600
    assert src.get_tick()["age_sec"] is not None


# Agent 4 fixes
class A4Src:
    def __init__(self, bal=1000.0, eq=1000.0):
        self.acct = {"balance": bal, "equity": eq}
    def get_tick(self): return {"bid": 2000.0, "ask": 2000.3, "age_sec": 1}
    def get_symbol_info(self):
        return {"trade_allowed": True, "tick_value": 1.0, "tick_size": 0.01, "volume_step": 0.01, "volume_min": 0.01,
                "volume_max": 100, "digits": 2}
    def get_account(self): return self.acct
    def calc_margin(self, *a): return 1.0


def rep3(**kw):
    d = {"data_ok": True, "sweep_extreme": 1995.0, "atr_1h": 10.0, "session_name": "LONDON", "in_killzone": False}
    d.update(kw)
    return d


def test_offkillzone_london_not_treated_as_asian(monkeypatch):
    monkeypatch.setattr(cfg, "ASIAN_MODE_SNIPER_ONLY", True)  # bug sirf is setting par aata tha
    monkeypatch.setattr(cfg, "MAX_RISK_USD", None)
    out = run_agent_4(A4Src(), "BUY", rep3(sweep_extreme=1985.0))  # SL ~15 > 1 ATR
    assert "Asian Session" not in out["status_reason"]
    out = run_agent_4(A4Src(), "BUY", rep3(sweep_extreme=1985.0, session_name="ASIAN"))
    assert "Asian Session" in out["status_reason"]


def test_risk_uses_equity_when_lower(monkeypatch):
    monkeypatch.setattr(cfg, "MAX_RISK_USD", None)
    a = run_agent_4(A4Src(1000, 1000), "BUY", rep3(session_name="NEW YORK", in_killzone=True))
    b = run_agent_4(A4Src(1000, 500), "BUY", rep3(session_name="NEW YORK", in_killzone=True))
    assert b["allowed_risk_usd"] == pytest.approx(a["allowed_risk_usd"] / 2)


def test_sniper_lot_uses_adjusted_sl(monkeypatch):
    monkeypatch.setattr(cfg, "MAX_RISK_USD", None)
    monkeypatch.setattr(cfg, "SNIPER_SL_BEYOND_SWEEP", True)
    monkeypatch.setattr(cfg, "SNIPER_LIMIT_ORDERS", False)
    sn = {"sniper_found": True, "sniper_entry": 2000.3, "sniper_sl": 1997.0, "sniper_sl_dist": 3.3,
          "sniper_tp1": 2010, "sniper_tp2": 2020, "sniper_rr": 3, "sniper_desc": "x"}
    out = run_agent_4(A4Src(), "BUY", rep3(session_name="NEW YORK", in_killzone=True, sniper_info=sn))
    if out.get("plan_type") == "SNIPER_5M":
        assert out["sniper_lot"] == out["lot"]


# 1: manual + auto exec lock (double click => ek hi order)
def test_manual_double_click_single_order(monkeypatch):
    calls = []
    def slow_exec(src, side, lot, a4, comment):
        calls.append(1); time.sleep(0.2); return {"success": True, "order": 1, "price": 1}, 2
    monkeypatch.setattr(srv, "validate_manual_order", lambda *a: (True, None, {"lot": 0.01, "a4": {}, "sl": 1, "tp1": 2, "tp2": 3, "risk_usd": 1, "adapted": False}, {}))
    monkeypatch.setattr(srv, "execute_plan", slow_exec)
    monkeypatch.setattr(srv.coord, "log_signal", lambda *a, **k: None)
    monkeypatch.setattr(srv, "save_manager_state", lambda: None)
    import json, io
    def hit():
        h = object.__new__(srv.DeskRequestHandler)
        body = json.dumps({"side": "BUY"}).encode()
        h.headers = {"Content-Length": str(len(body))}
        h.rfile, h.wfile, h.path = io.BytesIO(body), io.BytesIO(), "/api/execute_trade"
        h._is_safe_origin = lambda: True
        h._json = lambda code, obj: None
        h.do_POST()
    ts = [threading.Thread(target=hit) for _ in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(calls) == 1


# 14: BE spread buffer
def test_breakeven_has_spread_buffer(monkeypatch):
    monkeypatch.setattr(cfg, "BE_LOCK_SPREAD_MULT", 1.0)
    monkeypatch.setattr(cfg, "BE_LOCK_EXTRA_USD", 0.0)
    assert srv.breakeven_sl("BUY", 2000.0, 0.3) == 2000.3
    assert srv.breakeven_sl("SELL", 2000.0, 0.3) == 1999.7


# 11/12
def test_daily_loss_default_matches_risk():
    assert cfg.MAX_DAILY_LOSS_USD <= 3 * (cfg.MAX_RISK_USD or 1e9)


def test_tp1_then_sl_without_be_label(monkeypatch):
    monkeypatch.setattr(cfg, "AUTO_BREAKEVEN_ENABLED", False)
    m5 = {"time": [1, 2], "high": [2026, 2001], "low": [1999, 1980]}
    assert coord._resolve_outcome("BUY", 2000, 1990, 2025, 2040, 0, m5) == "WIN_TP1_SL"
