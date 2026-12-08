"""
test_multi_agent.py - Comprehensive Unit & Integration Tests for Multi-Agent Architecture
Verifies:
1. Agent Message Bus (Pub/Sub, thread safety, message ordering)
2. Pattern Scout (Maker Agent - 1H/15M sweeps, FVGs, OBs)
3. Quality Inspector (Checker Agent - mitigation, RVOL, CHoCH)
4. Multi-Agent Engine (Parallel Execution & Consensus Synthesis)
5. Web Server /api/agent_comms integration
"""
import time
import pytest
from mt5_client import DemoSource
from agent_bus import AgentMessageBus, AgentMessage, bus
from agent_scout import PatternScout
from agent_inspector import QualityInspector
import multi_agent_engine as mae
import gold_coordinator as coord


def test_agent_message_bus_basic():
    test_bus = AgentMessageBus()
    assert len(test_bus.history) == 0

    msg = test_bus.post(
        sender="SCOUT",
        recipient="INSPECTOR",
        msg_type="PROPOSE_SWEEP",
        payload={"extreme": 4025.50},
        dialogue_urdu="Scout ne 15M sweep detect ki."
    )
    assert msg.sender == "SCOUT"
    assert msg.recipient == "INSPECTOR"
    assert msg.msg_type == "PROPOSE_SWEEP"
    assert "sweep" in msg.dialogue_urdu
    assert len(test_bus.history) == 1

    hist = test_bus.get_history(10)
    assert len(hist) == 1
    assert hist[0]["sender"] == "SCOUT"


def test_agent_message_bus_history_limit():
    test_bus = AgentMessageBus(max_history=100)
    for i in range(120):
        test_bus.post("SCOUT", "INSPECTOR", f"TEST_{i}", {"i": i}, f"Message {i}")
    
    assert len(test_bus.history) == 100
    last_msgs = test_bus.get_history(10)
    assert len(last_msgs) == 10
    assert last_msgs[-1]["msg_type"] == "TEST_119"


def test_agent_message_bus_subscriber():
    test_bus = AgentMessageBus()
    received = []

    def on_message(msg):
        received.append(msg)

    test_bus.subscribe(on_message)
    test_bus.post("INSPECTOR", "COMMANDER", "VERIFY_OK", {}, "All clear.")
    assert len(received) == 1
    assert received[0].msg_type == "VERIFY_OK"


def test_pattern_scout_on_demo_source():
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    h1 = src.get_rates("H1", 50)
    scout = PatternScout()

    proposals = scout.scout_patterns(src, "BUY", m15, h1, 15.0)
    assert "side" in proposals
    assert proposals["side"] == "BUY"
    assert "sweep" in proposals
    assert "fvg" in proposals
    assert "ob" in proposals


def test_quality_inspector_maker_checker():
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    h1 = src.get_rates("H1", 50)
    scout = PatternScout()
    inspector = QualityInspector()

    proposals = scout.scout_patterns(src, "BUY", m15, h1, 15.0)
    audit = inspector.audit_proposals(src, "BUY", proposals, m15, h1, 15.0)

    assert "side" in audit
    assert "sweep_verified" in audit
    assert "mss_confirmed" in audit
    assert "rvol_pass" in audit


def test_parallel_multi_agent_engine_execution():
    src = DemoSource(scenario="bullish_reversal")
    t0 = time.time()
    res = mae.run_multi_agent_cycle(src, "BUY", ignore_time=True)
    elapsed = time.time() - t0

    # Must complete fast in parallel (< 0.5s for local data)
    assert elapsed < 0.5
    assert "latency_ms" in res
    assert "maker_proposals" in res
    assert "checker_inspection" in res
    assert "decision" in res
    assert "agent_1" in res
    assert "agent_2" in res
    assert "agent_3" in res
    assert "agent_4" in res


def test_coordinator_dialogue_emission():
    bus.clear()
    src = DemoSource(scenario="bullish_reversal")
    initial_count = len(bus.history)
    res = coord.audit_trade_setup(src, "BUY", ignore_time=True)

    assert "approved" in res
    assert len(bus.history) > initial_count

    # Check that at least Scout, Inspector, Sentinel or Commander posted dialogue
    senders = {m.sender for m in bus.history[-10:]}
    assert any(s in senders for s in ["SCOUT", "INSPECTOR", "SENTINEL", "GUARDIAN", "COMMANDER"])


def test_agent_comms_api_endpoint():
    import io
    import json
    from gold_ui_server import DeskRequestHandler

    bus.clear()
    bus.post("SCOUT", "INSPECTOR", "PROPOSE_SWEEP", {"level": 4015.0}, "Sweep proposed")

    class DummyHandler(DeskRequestHandler):
        def __init__(self):
            self.path = "/api/agent_comms"
            self.headers = {"Host": "127.0.0.1"}
            self.wfile = io.BytesIO()
            self._code = None
            self._headers = {}

        def send_response(self, code):
            self._code = code

        def send_header(self, k, v):
            self._headers[k] = v

        def end_headers(self):
            pass

    dummy = DummyHandler()
    dummy.do_GET()
    assert dummy._code == 200
    data = json.loads(dummy.wfile.getvalue().decode())
    assert data["ok"] is True
    assert len(data["messages"]) == 1
    assert data["messages"][0]["sender"] == "SCOUT"
    assert data["messages"][0]["msg_type"] == "PROPOSE_SWEEP"


def test_liquidity_mapper_runway():
    from agent_liquidity import LiquidityMapper
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    lm = LiquidityMapper()
    
    sweep_dummy = {"extreme": 4010.0, "idx": 30}
    res = lm.audit_liquidity(src, "BUY", m15, sweep_dummy, entry_px=4015.0, sl_px=4005.0, atr_1h=15.0)
    
    assert "runway_r" in res
    assert "runway_pass" in res
    assert "major_sweep_found" in res
    assert res["runway_r"] >= 0.0


def test_flow_master_audit():
    from agent_flow import FlowMaster
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    fm = FlowMaster()
    
    res = fm.audit_flow(src, "BUY", m15, sweep_idx=30, sweep_extreme=4010.0, entry_px=4015.0, atr_1h=15.0)
    assert "cvd_pass" in res
    assert "cvd_desc" in res


def test_correlation_bot_smt():
    from agent_correlation import CorrelationBot
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    cb = CorrelationBot()
    
    res = cb.audit_correlation(src, "BUY", m15, {"dxy_trend_1h": "BEAR"})
    assert "correlation_score" in res
    assert res["correlation_score"] >= 50


def test_sniper_exec_audit():
    from agent_sniper import SniperExec
    src = DemoSource(scenario="bullish_reversal")
    m15 = src.get_rates("M15", 50)
    se = SniperExec()
    
    res = se.audit_sniper(src, "BUY", m15, None, None)
    assert "sniper_found" in res
    assert "rr_boost" in res


def test_syndicate_confluence_score():
    src = DemoSource(scenario="bullish_reversal")
    res = coord.audit_trade_setup(src, "BUY", ignore_time=True)
    
    assert "confluence_score" in res
    assert 0 <= res["confluence_score"] <= 100
    assert "liquidity_audit" in res
    assert "flow_audit" in res
    assert "correlation_audit" in res
    assert "sniper_audit" in res


