"""Order-flow proxy tests."""
import pytest

import gold_config as cfg
import gold_coordinator as coord
import orderflow as of
from mt5_client import DemoSource


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))


def bars(rows):
    return {"time": list(range(len(rows))), "open": [r[2] for r in rows], "high": [r[0] for r in rows],
            "low": [r[1] for r in rows], "close": [r[2] for r in rows], "vol": [r[3] for r in rows]}


def test_volume_profile_poc_and_value_area():
    b = bars([(101, 100, 100.5, 10), (101, 100, 100.5, 10), (110, 100, 105, 5)] + [(101, 100, 100.8, 50)])
    p = of.volume_profile(b, bin_size=1.0)
    assert 100 <= p["poc"] <= 101.5
    assert p["val"] <= p["poc"] <= p["vah"]
    assert abs(p["total_volume"] - 75) < 0.01


def test_bar_delta_sign_and_cvd():
    b = bars([(10, 0, 10, 100), (10, 0, 0, 100), (10, 0, 5, 100)])
    d = of.bar_delta(b)
    assert d == [100.0, -100.0, 0.0]
    assert of.cvd(d) == [100.0, 0.0, 0.0]


def test_filters_off_by_default_and_block_when_on(monkeypatch):
    info = {"available": True, "sweep_rvol_ok": False, "delta_div_ok": False, "zone_ok": False, "sweep_rvol": 1.0}
    assert of.filter_failures(info) == []
    monkeypatch.setattr(cfg, "OF_REQUIRE_SWEEP_RVOL", True)
    monkeypatch.setattr(cfg, "OF_REQUIRE_DELTA_DIV", True)
    monkeypatch.setattr(cfg, "OF_REQUIRE_VOLUME_ZONE", True)
    assert len(of.filter_failures(info)) == 3


def test_pipeline_has_orderflow_and_still_signals():
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True, production_config="COORDINATOR_ONLY")
    assert r["approved"], r["decision"]
    o = r["agent_3"]["orderflow"]
    assert o["available"] and o["profile_ui"]["poc"] > 0 and len(o["cvd_series"]) > 10
    assert "approx" in o["label"]


def test_filter_on_can_block_signal(monkeypatch):
    monkeypatch.setattr(cfg, "OF_REQUIRE_SWEEP_RVOL", True)
    monkeypatch.setattr(cfg, "OF_SWEEP_RVOL_MIN", 99.0)
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"] and "OF: sweep candle RVOL" in r["decision"]
