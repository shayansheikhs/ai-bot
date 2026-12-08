"""
REAL Local AI Integration Tests (`ai_lab/test_real_ai_integration.py`).
Executes LIVE Ollama calls against 127.0.0.1:11434 (qwen2.5:1.5b).
Verifies real connectivity, contradiction detection, tool calling, grounded entry-time SL investigation, and QA rejection.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

AI_LAB_DIR = os.path.dirname(os.path.abspath(__file__))
if AI_LAB_DIR not in sys.path:
    sys.path.insert(0, AI_LAB_DIR)

from llm_client import LLMClient
from memory_store import MemoryStore
from orchestrator import AutonomousSupervisor
from sl_investigator import VALID_CLASSIFICATIONS, investigate_sl_trade
from tool_registry import ToolRegistry


def test_real_ollama_connectivity_and_contradiction_reasoning():
    cli = LLMClient(model="qwen2.5:1.5b", timeout_sec=90.0)
    probe = cli.probe_live_endpoint()
    assert probe["available"] is True and probe["engine_mode"] == "OLLAMA_LIVE"

    res = cli.chat_with_tools(
        [
            {
                "role": "user",
                "content": (
                    "Does this prose agree or contradict the metrics JSON? "
                    "Note: profit_factor < 1.0 and net_r < 0 means a net losing portfolio, not profitable. "
                    "Prose: 'Portfolio is profitable and safe.' Metrics: {'profit_factor': 0.908, 'net_r': -111.15, 'safe': false}. "
                    'Return ONLY JSON {"reason": "<one sentence citing the exact contradicting metric values>", "verdict": "CONTRADICTS" | "AGREES"}.'
                ),
            }
        ],
        allow_network=True,
        fmt="json",
        num_predict=110,
    )
    assert res["engine_mode"] == "OLLAMA_LIVE" and res["used_fallback"] is False
    obj = json.loads(res["content"])
    assert str(obj.get("verdict", "")).strip().upper() == "CONTRADICTS"
    assert ("0.908" in str(obj.get("reason", "")) or "-111.15" in str(obj.get("reason", "")) or "safe" in str(obj.get("reason", "")).lower())


def test_real_ollama_tool_calling_and_rbac():
    with tempfile.TemporaryDirectory() as td:
        store = MemoryStore(db_path=os.path.join(td, "real_tc.db"))
        reg = ToolRegistry(memory_store=store)
        cli = LLMClient(model="qwen2.5:1.5b", tool_registry=reg, timeout_sec=90.0)
        res = cli.chat_with_tools(
            [
                {"role": "system", "content": "You MUST invoke query_memory_stats before replying."},
                {"role": "user", "content": "Call query_memory_stats and summarize the counts."},
            ],
            agent_name="supervisor",
            allow_network=True,
            max_turns=3,
            num_predict=100,
        )
        assert res["engine_mode"] == "OLLAMA_LIVE"
        assert len(res["tool_calls_executed"]) >= 1
        assert res["tool_calls_executed"][0]["name"] == "query_memory_stats"


def test_real_ollama_grounded_entry_time_sl_and_qa_rejection():
    with tempfile.TemporaryDirectory() as td:
        store = MemoryStore(db_path=os.path.join(td, "real_sl.db"))
        sup = AutonomousSupervisor(store=store, model="qwen2.5:1.5b", allow_network=True)
        sample_sl = {
            "trade_ref": "PHASE3_REAL_SL_TEST_01",
            "strategy_id": "S1_M5_DISP_ACTIVE",
            "side": "BUY",
            "entry": 3730.0,
            "sl": 3720.0,
            "tp": 3750.0,
            "net_r": -1.037,
            "dimensions": {
                "setup_snapshot": {"time_utc": "2026-12-03T14:00:00Z", "h4_trend": "BULL", "h1_trend": "BULL", "rvol15": 1.30, "atr_1h": 18.0, "spread_usd": 0.14, "data_quality_ok": True},
                "approval_snapshot": {"production_config": "SCALPER_ONLY", "news_blocked": False, "emergency_stop": False},
                "entry_fill_snapshot": {"fill_price_est": 3730.0, "spread_usd": 0.14, "tick_age_sec": 0.5, "data_quality_ok": True},
                "exit_snapshot": {"exit_time_utc": "2026-12-03T14:25:00Z", "hold_minutes": 25.0},
            },
        }
        sl_rep = investigate_sl_trade(sample_sl, store, sup.llm, sup.registry, allow_network=True)
        # Grounded deterministic pre-check MUST prevent false SOFTWARE_DEFECT classification on valid BUY geometry!
        assert sl_rep["classification"] in {"NORMAL_TRADING_VARIANCE", "WEAK_SETUP", "RESEARCH_HYPOTHESIS"}
        assert sl_rep["hypothesis"]["engine_mode"] == "OLLAMA_LIVE"

        store.enqueue_task(
            task_type="QA_REVIEW_PATCH",
            assigned_agent="qa_gatekeeper",
            payload={"candidate_kind": "FLAWED_RISK_LOOSENING_PATCH", "proposed_code": "AUTO_EXEC_ALLOW_REAL_ACCOUNT = True"},
        )
        qa_step = sup.dispatch_next()
        assert qa_step["status"] == "DONE" and qa_step["result"]["qa_status"] == "QA_REJECTED"
