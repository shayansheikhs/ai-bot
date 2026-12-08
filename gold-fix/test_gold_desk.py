"""pytest test_gold_desk.py  - logic tests (MT5 ki zaroorat nahi)."""
import sys
from datetime import datetime, timezone

try:
    import pytest
except ImportError:  # pytest ke baghair bhi chalne do
    import types
    pytest = types.ModuleType("pytest"); pytest.fixture = lambda autouse=False: (lambda f: f)

import gold_config as cfg
import gold_coordinator as coord
from agent_1_session_news import check_session, check_news
from agent_3_smc_structure import find_sweep, find_mss
from indicators import atr, ema, rvol
from mt5_client import DemoSource


@pytest.fixture(autouse=True)
def tmp_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))


def utc(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


def test_forming_candle_dropped():
    s = DemoSource(scenario="bull_setup")
    assert s.get_rates("M15", 5)["vol"][-1] != 10.0  # forming candle (vol 10) nahi aani chahiye


def test_bull_setup_is_approved():
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY", ignore_time=True, production_config="COORDINATOR_ONLY")
    assert r["approved"], r["decision"]
    a4 = r["agent_4"]
    assert a4["sl"] < a4["entry"] < a4["tp1"] < a4["tp2"]
    assert a4["risk_usd"] <= a4["allowed_risk_usd"] * cfg.MAX_LOT_RISK_OVERSHOOT
    assert a4["net_rr_tp1"] >= cfg.MIN_NET_RR


def test_bull_setup_sell_not_approved():
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "SELL", ignore_time=True)
    assert not r["approved"]


def test_small_account_blocked_not_silently_capped():
    s = DemoSource(scenario="bull_setup"); s.balance = 20.0  # v8.4: 17% risk par $100 ab allowed; $20 abhi bhi chhota
    r = coord.audit_trade_setup(s, "BUY", ignore_time=True)
    assert not r["approved"] and "risk" in r["decision"].lower()


def test_no_data_fails_closed():
    class Dead(DemoSource):
        def get_rates(self, *a, **k): return None
    r = coord.audit_trade_setup(Dead(), "BUY", ignore_time=True)
    assert not r["approved"] and not r["agent_3"]["data_ok"]


def test_stale_tick_blocks():
    class Stale(DemoSource):
        def get_tick(self):
            t = super().get_tick(); t["age_sec"] = 9999; return t
    r = coord.audit_trade_setup(Stale(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"] and "purana" in r["decision"]


def test_wide_spread_blocks():
    class Wide(DemoSource):
        def get_tick(self):
            t = super().get_tick(); t["ask"] += 5; return t
    r = coord.audit_trade_setup(Wide(scenario="bull_setup"), "BUY", ignore_time=True)
    assert not r["approved"] and "Spread" in r["decision"]


def test_sweep_needs_reclaim():
    n = 40
    m = {"high": [10.5] * n, "low": [10.0] * n, "close": [10.2] * n, "open": [10.2] * n, "vol": [1] * n, "time": list(range(n))}
    m["low"][-1] = 9.0; m["close"][-1] = 9.2          # tora lekin reclaim nahi (close level ke neeche)
    assert find_sweep(m, "BUY") is None
    m["close"][-1] = 10.2                               # reclaim
    assert find_sweep(m, "BUY") is not None


def test_mss_must_come_after_sweep():
    n = 40
    m = {"high": [10.5] * n, "low": [10.0] * n, "close": [10.2] * n, "open": [10.2] * n, "vol": [1] * n, "time": list(range(n))}
    ok, lvl, idx = find_mss(m, "BUY", n - 1)            # sweep aakhri candle par: baad mein koi candle nahi
    assert not ok


def test_session_weekend_and_killzone():
    assert check_session(utc(2026, 10, 17, 10, 0))["blocked"]            # Saturday
    assert check_session(utc(2026, 10, 14, 8, 0))["in_killzone"]         # Wed London
    assert check_session(utc(2026, 10, 14, 13, 0))["in_killzone"]        # Wed NY
    assert not check_session(utc(2026, 10, 14, 4, 0))["blocked"]         # Asia allowed when REQUIRE_KILLZONE=False
    assert check_session(utc(2026, 10, 14, 22, 0))["blocked"]            # rollover


def test_news_fail_closed_and_blackout(tmp_path):
    p = tmp_path / "c.json"
    now = utc(2026, 11, 6, 13, 20)
    assert check_news(now, str(tmp_path / "missing.json"))["blocked"]
    p.write_text('{"last_verified": "", "events": []}')
    assert check_news(now, str(p))["blocked"]                            # last_verified khali
    p.write_text('{"last_verified": "2026-10-01", "events": []}')
    assert check_news(now, str(p))["blocked"]                            # purani
    p.write_text('{"last_verified": "2026-11-06", "events": [{"time_utc": "2026-11-06T13:30:00Z", "title": "NFP", "impact": "high"}]}')
    assert check_news(now, str(p))["blocked"]                            # 10 min pehle
    assert not check_news(utc(2026, 11, 6, 16, 0), str(p))["blocked"]    # door


def test_journal_limits_and_dedupe():
    s = DemoSource(scenario="bull_setup")
    r = coord.audit_trade_setup(s, "BUY", ignore_time=True)
    coord.log_signal(r)
    assert coord.already_logged(r["key"])
    # Daisy Issue 1 fix: Same setup re-evaluation is NOT self-blocked by cooldown
    r_same = coord.audit_trade_setup(s, "BUY", ignore_time=True)
    assert "Cooldown" not in r_same["decision"]
    # New setup with different key within 5 min IS blocked by cooldown
    r_diff = dict(r)
    r_diff["key"] = "BUY:diff_sweep_key"
    coord.log_signal(r_diff)
    r_blocked = coord.audit_trade_setup(s, "BUY", ignore_time=True)
    assert not r_blocked["approved"] and "Cooldown" in r_blocked["decision"]


def test_indicators_sane():
    c = list(range(1, 60))
    assert ema(c, 10) < c[-1]
    assert atr([x + 1 for x in c], c, c, 14) > 0
    assert rvol([1] * 20 + [3], 20) == 3


def test_offsession_adapted_tp(tmp_path):
    # Wednesday 04:00 UTC = Asian Session (off-session)
    now = utc(2026, 10, 14, 4, 0)
    s = DemoSource(scenario="bull_setup")
    cal = tmp_path / "cal.json"   # asli calendar.json ko test overwrite na kare
    cal.write_text('{"last_verified": "2026-10-14", "events": []}')
    r = coord.audit_trade_setup(s, "BUY", now=now, ignore_time=False, calendar_path=str(cal), production_config="COORDINATOR_ONLY")
    # Off-session mein trade reject nahi honi chahiye balki realistic TP ke sath approve honi chahiye
    assert r["agent_4"]["risk_pass"], r["agent_4"].get("status_reason")
    assert r["approved"], r["decision"]


if __name__ == "__main__":
    import inspect, tempfile, pathlib, traceback
    ok = bad = 0
    for name, fn in sorted(inspect.getmembers(sys.modules[__name__], inspect.isfunction)):
        if not name.startswith("test_"):
            continue
        tmp = pathlib.Path(tempfile.mkdtemp())
        coord.JOURNAL = str(tmp / "j.csv")
        kw = {"tmp_path": tmp} if "tmp_path" in inspect.signature(fn).parameters else {}
        try:
            fn(**kw); ok += 1; print("PASS", name)
        except Exception:
            bad += 1; print("FAIL", name); traceback.print_exc()
    print(ok, "pass,", bad, "fail")
