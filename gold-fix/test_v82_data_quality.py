"""v8.2 data quality flags + gating (delayed proxy feed par plans/orders blocked) + SpotWebSource."""
import time
import mt5_client as mc
import gold_ui_server as srv
import smc_chart as sc


def test_flags():
    assert mc.LiveWebSource.data_quality == "delayed_proxy" and mc.LiveWebSource.is_delayed and mc.LiveWebSource.is_proxy
    assert mc.SpotWebSource.data_quality == "spot_web" and not mc.SpotWebSource.is_delayed
    assert mc.MT5Source.data_quality == "broker_live" and not mc.MT5Source.is_proxy
    assert mc.DemoSource.data_quality == "synthetic"


def test_gate_blocks_delayed_approved_plan():
    src = mc.LiveWebSource()
    r = mc.gate_audit(src, {"approved": True, "decision": "APPROVED A+", "side": "BUY"})
    assert r["approved"] is False and r["decision"].startswith("BLOCKED") and "GC=F" in r["decision"]
    assert "Connect MT5" in r["data_quality_block"]
    p = sc._plan_from_audit(r)
    assert p["data_quality_block"] and not p["approved"]


def test_gate_passes_spot_and_mt5_quality():
    r = mc.gate_audit(mc.SpotWebSource(), {"approved": True, "decision": "APPROVED"})
    assert r["approved"] is True and "data_quality_block" not in r
    assert mc.data_quality_block(mc.DemoSource()) is None


def test_manual_and_auto_order_blocked_on_delayed_feed():
    src = mc.LiveWebSource()
    ok, err, prm, _ = srv.validate_manual_order(src, "BUY")
    assert not ok and "BLOCKED" in err and prm is None
    allowed, why = srv.auto_exec_allowed(src)
    assert not allowed and "GC=F" in why


def test_make_web_source_falls_back_when_spot_unavailable(monkeypatch):
    monkeypatch.setattr(mc.SpotWebSource, "check", lambda self: False)
    assert type(mc.make_web_source(lambda m: None)) is mc.LiveWebSource
    monkeypatch.setattr(mc.SpotWebSource, "check", lambda self: True)
    assert type(mc.make_web_source(lambda m: None)) is mc.SpotWebSource


def test_spot_rates_only_closed_bars_and_parse(monkeypatch):
    now = int(time.time()) // 900 * 900
    rows = [[(now - (40 - i) * 900) * 1000, 4000 + i, 4002 + i, 3998 + i, 4001 + i, 0.5] for i in range(41)]  # last = forming
    body = "_cb(" + __import__("json").dumps(rows) + ");"

    class R:
        text = body
    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: R())
    s = mc.SpotWebSource()
    r = s.get_rates("M15", 100)
    assert r["time"][-1] == now - 900 and len(r["time"]) == 40 and r["vol"][0] == 0.5
    assert s.basis()[0] == 0.0


def test_data_quality_info_text():
    i = mc.data_quality_info(mc.LiveWebSource())
    assert i["quality"] == "delayed_proxy" and not i["actionable"] and "DELAYED" in i["text"]
