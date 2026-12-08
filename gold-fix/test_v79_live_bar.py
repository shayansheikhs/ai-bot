"""v7.9 real-time live bar endpoint tests."""
import io
import json
import time

import gold_ui_server as srv
import mt5_client
import smc_chart
from mt5_client import DemoSource


def test_demo_live_bar_matches_chart_time_and_moves():
    s = DemoSource(scenario="bull_setup")
    closed = s.get_rates("M15", 300)
    a = smc_chart.live_bar(s, "15m")
    assert a["ok"] and a["tf"] == "M15"
    assert a["bar"]["time"] == closed["time"][-1] + 900  # forming bar = aakhri closed ke baad
    closes = {smc_chart.live_bar(s, "15m")["bar"]["close"] for _ in range(10)}
    assert len(closes) > 1
    b = smc_chart.live_bar(s, "15m")["bar"]
    assert b["low"] <= b["close"] <= b["high"]


class TickOnly:
    def __init__(self): self.bid = 2000.0
    def get_tick(self): return {"bid": self.bid, "ask": self.bid + 0.3}


def test_generic_tick_bar_builds_ohlc():
    s = TickOnly()
    r1 = smc_chart.live_bar(s, "5m")
    s.bid = 2003.0; smc_chart.live_bar(s, "5m")
    s.bid = 1998.0; r3 = smc_chart.live_bar(s, "5m")
    b = r3["bar"]
    assert b["time"] == int(time.time()) // 300 * 300 == r1["bar"]["time"]
    assert (b["open"], b["high"], b["low"], b["close"]) == (2000.0, 2003.0, 1998.0, 1998.0)
    assert smc_chart.live_bar(s, "7m")["ok"] is False and smc_chart.live_bar(None, "5m")["ok"] is False


def test_mt5_forming_bar_offset_and_bid(monkeypatch):
    class F:
        def copy_rates_from_pos(self, *a): return [{"time": 10_000 + 7200, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5}]
        def symbol_info_tick(self, s): return type("T", (), {"bid": 2.5, "ask": 2.6})()
    monkeypatch.setattr(mt5_client, "mt5", F())
    src = object.__new__(mt5_client.MT5Source)
    src.symbol, src.broker_offset_sec, src.tf = "XAUUSD", 7200, {"M5": 5}
    b = src.get_forming_bar("M5")
    assert b["time"] == 10_000 and b["close"] == 2.5 and b["high"] == 2.5 and b["low"] == 0.5


def test_locked_mt5_wrapper_serializes():
    class M:
        X = 5
        def f(self): return mt5_client.MT5_LOCK._is_owned()
    w = mt5_client._LockedMT5(M())
    assert w.X == 5 and w.f() is True


def test_endpoint_does_not_take_scan_lock(monkeypatch):
    monkeypatch.setattr(srv, "current_source", DemoSource(scenario="bull_setup"))
    got = {}
    h = object.__new__(srv.DeskRequestHandler)
    h.path, h.headers, h.wfile = "/api/live_bar?tf=5m", {}, io.BytesIO()
    h._json = lambda code, obj: got.update(code=code, obj=obj)
    assert srv.scan_lock.acquire(blocking=False)
    try:
        h.do_GET()  # scan chal raha ho tab bhi foran jawab
    finally:
        srv.scan_lock.release()
    assert got["code"] == 200 and got["obj"]["ok"] and got["obj"]["poll_ms"] >= 250
    json.dumps(got["obj"])
