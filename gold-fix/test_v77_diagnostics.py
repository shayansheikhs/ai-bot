"""v7.7 Signal Diagnostics journal + report tests."""
import csv
import json
import os
from datetime import datetime, timezone

import gold_config as cfg
import gold_coordinator as coord
import signal_diagnostics as diag
import signal_report
from mt5_client import DemoSource


def rows():
    with open(diag.paths()[0], encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_real_audit_logged_once_per_state(monkeypatch, tmp_path):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"), raising=False)
    src = DemoSource(scenario="bull_setup")
    r = coord.audit_trade_setup(src, "BUY", ignore_time=True)
    coord.audit_trade_setup(src, "BUY", ignore_time=True)  # same setup dobara -> duplicate nahi
    rs = [x for x in rows() if x["event"] == "SIGNAL" and x["side"] == "BUY"]
    assert len(rs) == 1
    x = rs[0]
    assert x["signal_id"] == r["key"] and x["state"] == ("APPROVED" if r["approved"] else x["state"])
    for k in ("logged_utc", "logged_pkt", "broker_time", "sweep_age_min", "sl_usd", "sl_atr_h1", "spread", "a4_reason", "lot"):
        assert x[k] != "", k
    # JSONL mein poori detail
    with open(diag.paths()[1], encoding="utf-8") as f:
        j = json.loads(f.readline())
    assert "agent_3" in j["detail"] and "agent_4" in j["detail"]
    # PKT = UTC + 5
    u = datetime.strptime(x["logged_utc"], "%Y-%m-%d %H:%M:%S")
    p = datetime.strptime(x["logged_pkt"], "%Y-%m-%d %H:%M:%S")
    assert (p - u).total_seconds() == 5 * 3600


def test_logging_never_crashes_trading(monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(diag, "_append", boom)
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True)
    assert "approved" in r  # decision phir bhi aata hai
    assert diag.record_execution("X", "BUY", "MANUAL", {"success": True}) is None
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_DIR", "/proc/forbidden_dir_x")
    assert diag.update_outcomes(DemoSource(scenario="bull_setup")) == 0


def test_decision_unchanged_with_logging_off(monkeypatch):
    a = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True)
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_ENABLED", False)
    b = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True)
    assert a["approved"] == b["approved"] and a["agent_4"].get("sl") == b["agent_4"].get("sl")
    assert not os.path.exists(diag.paths()[0]) or all(r["event"] == "SIGNAL" for r in rows())


def _res(side="BUY", key="BUY:1000", approved=True, hard=None):
    return {"side": side, "key": key, "approved": approved, "grade": "GRADE A", "hard_failures": hard or [],
            "confirm_failures": [], "lessons": {"block": [], "warn": [], "flip": []},
            "agent_1": {"passed": True, "session": {"name": "LONDON", "in_killzone": True, "reason": "kz"}, "macro_news": {"reason": "ok"}},
            "agent_2": {"usd_gate_pass": True, "status_reason": "ok"},
            "agent_3": {"data_ok": True, "tradable": True, "sweep_bar_time": 1000, "atr_1h": 10.0, "trend_4h": "BULL",
                        "trend_ok": True, "zone_ok": True, "sweep_reclaimed": True, "mss_confirmed": True,
                        "daily_bias": {"daily_bias": "BEAR"}},
            "agent_4": {"risk_pass": True, "entry": 2000.0, "sl": 1990.0, "tp1": 2020.0, "tp2": 2040.0, "lot": 0.01,
                        "risk_usd": 10, "spread": 0.3, "plan_type": "SWING_1H", "order_type": "MARKET"}}


class Src:
    broker_offset_sec, broker_offset_known = 7200, True
    def __init__(self, m5=None): self.m5 = m5
    def get_rates(self, tf, n, symbol=None): return self.m5
    def get_account(self): return {"balance": 150, "equity": 140}
    def get_tick(self): return {"bid": 2000, "ask": 2000.3}


def _m5(start, bars):
    d = {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}
    for i, (h, l) in enumerate(bars):
        d["time"].append(start + i * 300); d["high"].append(h); d["low"].append(l)
        d["open"].append((h + l) / 2); d["close"].append((h + l) / 2); d["vol"].append(1)
    return d


def test_fields_alignment_and_offset():
    now = datetime(2026, 11, 5, 10, 0, tzinfo=timezone.utc)
    row = diag.record_audit(_res(), Src(), now=now)
    assert row["htf_aligned"] is True and row["d1_aligned"] is False
    assert row["broker_offset_h"] == 2 and row["broker_time"] == "2026-11-05 12:00:00"
    assert row["sl_atr_h1"] == 1.0 and row["equity"] == 140


def test_virtual_outcome_sl_then_tp(monkeypatch):
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_TRACK_HOURS", 1)
    t0 = 1_800_000_000
    now = datetime.fromtimestamp(t0, tz=timezone.utc)
    diag.record_audit(_res(approved=False, hard=["Killzone ke bahar"]), Src(), now=now)
    bars = [(2001, 1995)] * 2 + [(1999, 1989)] + [(2025, 1995)] + [(2000, 1999)] * 10
    src = Src(_m5(t0, bars))
    n = diag.update_outcomes(src, now=datetime.fromtimestamp(t0 + 7200, tz=timezone.utc))
    assert n == 1
    o = [r for r in rows() if r["event"] == "OUTCOME"][0]
    assert o["result"] == "SL" and o["tp_after_sl"] == "True" and o["outcome_basis"] == "virtual"
    assert float(o["r_mult"]) == -1.0 and o["minutes_to_exit"] == "15"


def test_execution_slippage_and_tp1_outcome(monkeypatch):
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_TRACK_HOURS", 1)
    t0 = 1_800_000_000
    diag.record_audit(_res(), Src(), now=datetime.fromtimestamp(t0, tz=timezone.utc))
    ex = diag.record_execution("BUY:1000", "BUY", "AUTO", {"success": True, "order": 9, "price": 2000.5, "volume": 0.01},
                               _res()["agent_4"], requested_price=2000.3)
    assert ex["slippage"] == 0.2 and ex["ticket"] == 9
    tr = diag._load_tracking(); tr["BUY:1000"]["ts"] = t0; diag._save_tracking(tr)
    src = Src(_m5(t0, [(2010, 1999), (2021, 2005)] + [(2010, 2009)] * 12))
    diag.update_outcomes(src, now=datetime.fromtimestamp(t0 + 7200, tz=timezone.utc))
    o = [r for r in rows() if r["event"] == "OUTCOME"][0]
    assert o["result"] == "TP1" and o["executed"] == "True" and float(o["r_mult"]) == 1.86  # fill 2000.5 se R


def test_rotation_bounded(monkeypatch):
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_MAX_MB", 0.0005)  # 500 bytes
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_BACKUPS", 2)
    for i in range(40):
        diag.record_rejection("BUY", "MANUAL", "x" * 50)
    p = diag.paths()[0]
    assert os.path.exists(p + ".1") and not os.path.exists(p + ".3")
    assert os.path.getsize(p) < 2000


def test_report_prints_stats(monkeypatch, capsys):
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_TRACK_HOURS", 1)
    t0 = 1_800_000_000
    now = datetime.fromtimestamp(t0, tz=timezone.utc)
    diag.record_audit(_res(key="BUY:1"), Src(), now=now)
    diag.record_audit(_res(key="BUY:2", approved=False, hard=["Spread $2 > limit"]), Src(), now=now)
    diag.update_outcomes(Src(_m5(t0, [(1999, 1985)] + [(1990, 1989)] * 13)),
                         now=datetime.fromtimestamp(t0 + 7200, tz=timezone.utc))
    out = signal_report.report()
    txt = capsys.readouterr().out
    assert out["approved"] == 1 and out["blocked"] == 1
    assert "Session" in txt and "Spread $# > limit" in txt and "D1 bias ke khilaf" in txt
    assert "SL=100.0%" in txt


def test_report_empty(capsys, tmp_path):
    assert signal_report.report(str(tmp_path / "none.csv")) == {}
    assert "Koi signal" in capsys.readouterr().out
