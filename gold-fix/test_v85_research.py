"""v8.5 research config: ALLOWED_SESSIONS gate."""
from datetime import datetime, timezone
import gold_config as cfg
import gold_coordinator as coord
from mt5_client import DemoSource


def test_allowed_sessions_blocks_london(monkeypatch):
    monkeypatch.setattr(cfg, "ALLOWED_SESSIONS", ("NEW YORK", "ASIAN"))
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY",
                                now=datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc))
    assert not r["approved"] and "allowed list" in r["decision"]


def test_allowed_sessions_none_is_noop(monkeypatch):
    monkeypatch.setattr(cfg, "ALLOWED_SESSIONS", None)
    r = coord.audit_trade_setup(DemoSource(scenario="bull_setup"), "BUY",
                                now=datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc))
    assert "allowed list" not in r["decision"]
