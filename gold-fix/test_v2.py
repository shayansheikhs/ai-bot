"""v2 tests: sniper LIMIT, ATR floor, paper SL/TP simulation, pending expiry, D1 bias filter, '#H' fix."""
import pytest

import gold_config as cfg
import gold_coordinator as coord
from agent_4_quant_risk import run_agent_4
from mt5_client import DemoSource
import replay_backtest as rb


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))


class Px(DemoSource):
    """Fixed tick price wala demo source."""
    def __init__(self, px):
        super().__init__(); self.px = px
    def get_tick(self):
        return {"bid": self.px - 0.15, "ask": self.px + 0.15, "time": 0, "age_sec": 0}


def rep3(ext, s_entry, s_sl, atr=14.0):
    return {"data_ok": True, "sweep_extreme": ext, "atr_1h": atr, "in_killzone": True, "session_name": "LONDON",
            "ideal_entry": s_entry,
            "sniper_info": {"sniper_found": True, "sniper_entry": s_entry, "sniper_sl": s_sl,
                            "sniper_sl_dist": abs(s_sl - s_entry), "sniper_tp1": 0, "sniper_tp2": 0,
                            "sniper_rr": 4.0, "sniper_desc": "t"}}


def test_sniper_becomes_limit_at_own_entry():
    # SELL: market 4195 neeche, sniper entry 4201 upar -> SELL LIMIT @ 4201, SL 4207 ($6 >= 0.35*14=4.9)
    a4 = run_agent_4(Px(4195.0), "SELL", rep3(4213.0, 4201.0, 4207.0))
    assert a4["plan_type"] == "SNIPER_5M" and a4["order_type"] == "LIMIT"
    assert a4["entry"] == 4201.0 and a4["sl"] == 4207.0 and a4["tp1"] < a4["entry"]


def test_sniper_rejected_when_sl_too_tight_vs_atr():
    # Oct 16 jaisa: market 4202.85 already OB ke andar, SL 4205.10 -> $2.25 < 0.35 ATR -> swing plan
    a4 = run_agent_4(Px(4203.0), "SELL", rep3(4213.3, 4201.0, 4205.1))
    assert a4["plan_type"] == "SWING_1H" and a4["order_type"] == "MARKET"
    assert "Sniper skip" in (a4.get("sniper_note") or "")
    assert a4["sl_distance"] >= 0.35 * 14.0


def test_sniper_sl_beyond_sweep_option(monkeypatch):
    monkeypatch.setattr(cfg, "SNIPER_SL_BEYOND_SWEEP", True)
    a4 = run_agent_4(Px(4195.0), "SELL", rep3(4213.0, 4201.0, 4207.0))
    assert a4["sl"] > 4213.0


def test_paper_limit_fill_then_sl_hit():
    s = DemoSource()
    r = s.place_limit_order("SELL", 0.01, 4201.0, 4207.0, 4190.0, expiry_min=45)
    assert r["success"] and r["pending"]
    t0 = s.get_pending_orders()[0]["time"]
    s.paper_update([(t0 + 60, 4199.0, 4195.0)])           # entry touch nahi
    assert s.get_pending_orders() and not s._sim_positions
    s.paper_update([(t0 + 360, 4202.0, 4198.0)])          # fill
    assert not s.get_pending_orders() and len(s._sim_positions) == 1
    s.paper_update([(t0 + 660, 4207.5, 4200.0)])          # SL hit
    assert not s._sim_positions
    c = s.paper_closed_trades()[0]
    assert c["reason"] == "SL" and c["profit"] == pytest.approx(-6.0)


def test_paper_tp_hit_and_same_bar_sl_first():
    s = DemoSource()
    s.execute_order("BUY", 0.02, 3990.0, 4020.0)
    t0 = s._sim_positions[0]["time"]
    s.paper_update([(t0 + 10, 4021.0, 3995.0)])           # sirf TP
    assert s.paper_closed_trades()[-1]["reason"] == "TP"
    s.execute_order("BUY", 0.02, 3990.0, 4020.0)
    t1 = s._sim_positions[0]["time"]
    s.paper_update([(t1 + 10, 4021.0, 3989.0)])           # dono ek bar mein -> SL pehle
    assert s.paper_closed_trades()[-1]["reason"] == "SL"


def test_pending_order_expires():
    s = DemoSource()
    s.place_limit_order("BUY", 0.01, 3900.0, 3890.0, 3930.0, expiry_min=1)
    exp = s.get_pending_orders()[0]["expiry"]
    s.paper_update([], now=exp + 1)
    assert not s.get_pending_orders()


def test_pending_counts_as_open_position():
    s = DemoSource(scenario="bull_setup")
    s.place_limit_order("BUY", 0.01, 3000.0, 2990.0, 3050.0)
    r = coord.audit_trade_setup(s, "BUY", ignore_time=True)
    assert not r["approved"] and "pending" in r["decision"]


def test_outcome_pending_expired_and_filled():
    m5 = {"time": [100, 400, 700, 4000], "high": [4199, 4199, 4199, 4199], "low": [4190] * 4, "close": [0] * 4}
    assert coord._resolve_outcome("SELL", 4201.0, 4207.0, 4190.0, 4180.0, 0, m5, pending_expiry_ts=2700) == "EXPIRED"
    m5["high"][1] = 4202.0; m5["low"][2] = 4185.0
    assert coord._resolve_outcome("SELL", 4201.0, 4207.0, 4190.0, 4180.0, 0, m5, pending_expiry_ts=2700) == "WIN_TP1"


def test_bull_setup_still_produces_signal():
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True, production_config="COORDINATOR_ONLY")
    assert r["approved"], r["decision"]


def test_norm_reason_keeps_timeframes():
    out = rb.norm_reason("4H trend BEAR - BUY; 1H range position 36.5%; 15m 4029.22")
    assert out.startswith("4H trend") and "1H range" in out and "15m" in out and "36.5" not in out
