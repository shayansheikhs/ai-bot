"""Audit fixes ke tests: UTC conversion, manual order validation, fail-closed limits, partial-close side waghera."""
import csv
from datetime import datetime, timezone

import pytest

import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as srv
from agent_3_smc_structure import find_order_block
from mt5_client import DemoSource, _to_dict, broker_time_to_utc, resample_by_clock


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))
    monkeypatch.setattr(cfg, "MANAGER_STATE_FILE", str(tmp_path / "state.json"))
    coord._in_memory_keys.clear()
    srv._init_risk.clear(); srv._partial_done.clear(); srv._ticket_side_adapted.clear()
    srv.desk_state["source_type"] = "demo"


# ---------- 1. Broker time -> UTC ----------
def test_broker_time_to_utc():
    utc_ts = int(datetime(2026, 11, 4, 6, 0, tzinfo=timezone.utc).timestamp())
    assert broker_time_to_utc(utc_ts + 7200, 7200) == utc_ts      # broker UTC+2


def test_to_dict_converts_mt5_bar_times():
    utc_ts = int(datetime(2026, 11, 4, 0, 0, tzinfo=timezone.utc).timestamp())
    rates = [{"time": utc_ts + 10800 + i * 900, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "tick_volume": 10}
             for i in range(3)]
    d = _to_dict(rates, 10800)                                     # broker UTC+3
    assert d["time"][0] == utc_ts
    assert datetime.fromtimestamp(d["time"][0], tz=timezone.utc).hour == 0   # Asian session sahi ghante par


def test_h4_resample_uses_clock_buckets():
    base = int(datetime(2026, 11, 4, 1, 0, tzinfo=timezone.utc).timestamp())   # 01:00 se shuru (4H boundary nahi)
    h1 = {"time": [base + i * 3600 for i in range(9)], "open": list(range(9)), "high": [x + 1 for x in range(9)],
          "low": list(range(9)), "close": list(range(9)), "vol": [1] * 9}
    h4 = resample_by_clock(h1, 240)
    hours = [datetime.fromtimestamp(t, tz=timezone.utc).hour for t in h4["time"]]
    assert hours == [0, 4, 8]
    assert h4["open"][1] == 3 and h4["close"][1] == 6              # 04:00-07:00 bars


# ---------- 2. Manual trade validation ----------
def test_manual_order_uses_fresh_server_audit(monkeypatch):
    monkeypatch.setattr(cfg, "PRODUCTION_CONFIG", "COORDINATOR_ONLY")
    s = DemoSource(scenario="bull_setup")
    ok, err, prm, audit = srv.validate_manual_order(s, "BUY", requested_lot=5.0)
    assert ok, err
    px = s.get_tick()["ask"]
    assert prm["sl"] < px < prm["tp1"]
    assert prm["lot"] == audit["agent_4"]["lot"]                  # client ka 5 lot ignore / capped


def test_manual_order_rejects_unapproved_and_bad_side():
    s = DemoSource(scenario="bull_setup")
    assert not srv.validate_manual_order(s, "SELL")[0]            # fresh audit SELL approve nahi karta
    assert not srv.validate_manual_order(s, "HACK")[0]
    assert not srv.validate_manual_order(None, "BUY")[0]


def test_manual_order_lot_cap(monkeypatch):
    monkeypatch.setattr(cfg, "PRODUCTION_CONFIG", "COORDINATOR_ONLY")
    monkeypatch.setattr(cfg, "MAX_MANUAL_LOT", 0.001)
    ok, err, _, _ = srv.validate_manual_order(DemoSource(scenario="bull_setup"), "BUY")
    assert not ok and "Lot" in err


def test_manual_order_blocked_by_daily_loss(monkeypatch):
    monkeypatch.setattr(cfg, "PRODUCTION_CONFIG", "COORDINATOR_ONLY")
    s = DemoSource(scenario="bull_setup")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(coord.JOURNAL, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=coord.FIELDS); w.writeheader()
        w.writerow({"ts_utc": today, "side": "BUY", "risk_usd": 100, "key": "MANUAL_x|1", "status": "LOSS_SL"})
    ok, err, _, _ = srv.validate_manual_order(s, "BUY")
    assert not ok and "Daily Loss" in err


# ---------- 3. Fail-closed limits ----------
def test_unreadable_journal_fails_closed(tmp_path, monkeypatch):
    bad = tmp_path / "locked.csv"
    bad.mkdir()                                                    # directory = padhna fail
    monkeypatch.setattr(coord, "JOURNAL", str(bad))
    msg = coord._journal_limits(setup_key="BUY:1", journal_path=str(bad))
    assert msg and "fail closed" in msg
    assert coord.already_logged("anything", journal_path=str(bad)) is True
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"]


def test_broker_history_error_fails_closed():
    class S(DemoSource):
        def get_today_realized_pnl(self):
            raise RuntimeError("terminal disconnected")
    r = coord.audit_trade_setup(S(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"] and "fail closed" in r["decision"]


def test_broker_daily_loss_blocks():
    class S(DemoSource):
        def get_today_realized_pnl(self):
            return -cfg.MAX_DAILY_LOSS_USD - 1, 2, 1
    r = coord.audit_trade_setup(S(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"] and "Daily Loss" in r["decision"]


def test_executed_trade_not_double_counted(monkeypatch):
    monkeypatch.setattr(cfg, "MAX_DAILY_LOSS_USD", 60.0)  # test double-count ka hai, limit value ka nahi
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(coord.JOURNAL, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=coord.FIELDS); w.writeheader()
        w.writerow({"ts_utc": today, "side": "BUY", "risk_usd": 35, "key": "BUY:1", "status": "LOSS_SL"})
        w.writerow({"ts_utc": today, "side": "BUY", "risk_usd": 35, "key": "AUTO_EXEC_BUY:1", "status": "LOSS_SL"})
    assert coord._journal_limits(setup_key="BUY:2") is None or "Daily Loss" not in coord._journal_limits(setup_key="BUY:2")


# ---------- 4. Partial close / trade manager ----------
class FakeBroker:
    def __init__(self, positions, step=0.01):
        self.positions, self.step, self.closed, self.modified = positions, step, [], []

    def get_symbol_info(self):
        return {"volume_step": self.step, "volume_min": self.step}

    def close_partial_position(self, ticket, vol):
        self.closed.append((ticket, vol)); return {"success": True}

    def modify_position_sl(self, ticket, sl):
        self.modified.append((ticket, sl)); return {"success": True}


def test_partial_close_respects_position_side():
    sell_win = {"ticket": 1, "type": "SELL", "price_open": 4000.0, "price_current": 3970.0, "sl": 4010.0, "volume": 0.04}
    buy_lose = {"ticket": 2, "type": "BUY", "price_open": 4000.0, "price_current": 3995.0, "sl": 3990.0, "volume": 0.04}
    b = FakeBroker([sell_win, buy_lose])
    srv.manage_positions(b, b.positions, log=lambda m: None)
    assert (1, 0.02) in b.closed                                   # SELL +3R par 50% band
    assert all(t != 2 for t, _ in b.closed)                        # BUY loss mein - kuch nahi
    b2 = FakeBroker([sell_win])
    srv.manage_positions(b2, b2.positions, log=lambda m: None)
    assert not b2.closed                                           # dobara partial nahi


def test_partial_close_uses_volume_step_and_adapted_target():
    pos = {"ticket": 7, "type": "BUY", "price_open": 4000.0, "price_current": 4015.0, "sl": 3990.0, "volume": 0.3}
    srv._ticket_side_adapted[7] = True                             # session-adapted TP (1.3R)
    b = FakeBroker([pos], step=0.1)
    srv.manage_positions(b, b.positions, log=lambda m: None)       # +1.5R
    assert b.closed == [(7, 0.1)]                                  # 0.15 -> 0.1 (step 0.1)


def test_manager_state_survives_restart():
    pos = {"ticket": 9, "type": "BUY", "price_open": 4000.0, "price_current": 4001.0, "sl": 3990.0, "volume": 0.02}
    srv.manage_positions(FakeBroker([pos]), [pos], log=lambda m: None)
    srv._init_risk.clear()
    srv.load_manager_state()
    assert srv._init_risk.get(9) == 10.0


# ---------- 5. Strategy logic ----------
def test_order_block_not_faked():
    n = 30
    m = {"open": [1.0] * n, "close": [2.0] * n, "high": [2.5] * n, "low": [0.5] * n}   # sab bullish candles
    assert not find_order_block(m, "BUY", 20, 24)["ob_found"]


def test_outcome_breakeven_after_1r():
    m5 = {"time": [100, 200, 300], "high": [4011, 4005, 4001], "low": [4001, 3999, 3985], "close": [0, 0, 0]}
    st = coord._resolve_outcome("BUY", 4000.0, 3990.0, 4025.0, 4040.0, 0, m5)
    assert st == "BREAKEVEN"                                       # +1R ke baad entry par stop


def test_demo_sources_use_demo_journal(monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", coord.os.path.join(coord.HERE, cfg.JOURNAL_FILE))
    assert coord.journal_for(DemoSource()).endswith(cfg.DEMO_JOURNAL_FILE)


def test_auto_exec_blocked_on_real_account():
    class Real:
        is_demo = False
        def execute_order(self, *a, **k): pass
        def get_account(self): return {"is_demo_account": False}
    assert not srv.auto_exec_allowed(Real())[0]
    assert srv.auto_exec_allowed(DemoSource())[0]
