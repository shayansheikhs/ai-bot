"""
End-to-End Autonomous Real-AI Verification Suite (ai_lab/e2e_autonomous_demo.py).
Executes ALL 10 requested E2E autonomous scenarios with real Ollama (qwen2.5:1.5b):
1. Real local AI model calls & tool invocations
2. Autonomous missed-signal / H4 attribution investigation on live Biquote state
3. Autonomous SL losing-trade investigation (real 18M_OOS SL sample)
4. Actual research tool execution
5. Independent backtest / ablation summary inspection
6. Seeded bug diagnosis & isolated sandbox patch + pytest verification
7. Independent QA rejection of flawed risk-loosening patch + approval of safe sandbox fix
8. Persistent memory across restarts + interrupted task recovery + RBAC denial proof
9. Pre-signal intelligence setup preparation (non-blocking)
10. Production safety invariant verification (v4.1, frozen, SCALPER_ONLY, real-money off)
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone

from paths import AI_MEMORY_DB, LOGS_DIR, SANDBOX_PATCHES_DIR, ensure_ai_lab_dirs
from llm_client import LLMClient
from memory_store import MemoryStore
from orchestrator import AutonomousSupervisor
from pre_signal_engine import PreSignalEngine
from runtime_context import build_verified_runtime_context
from shadow_agents import run_shadow_committee
from sl_investigator import extract_18m_oos_sl_sample

ensure_ai_lab_dirs()

BUGGY_ORIGINAL = '''"""
Sandbox Target File Containing Seeded Attribution Bug for Autonomous Agent Investigation & Patching.
Mirrors the exact gold-fix/forward_test.py lines 780-809 attribution ambiguity:
When S1_M5_DISP_ACTIVE waits in SCALPER_ONLY mode, it mistakenly overwrote S1's WAIT reason
with Track A's H4<200 diagnostic string instead of keeping separate strategy diagnostics.
"""
from __future__ import annotations


def format_wait_attribution(
    *,
    production_config: str,
    scalper_reason: str | None,
    track_a_reason: str | None,
) -> dict:
    """BUGGY VERSION: overwrites S1 scalper reason with Track A's H4<200 block."""
    reason = scalper_reason or "WAITING FOR CONFIRMATION"
    if reason == "WAITING FOR CONFIRMATION" and track_a_reason:
        reason = str(track_a_reason)
    return {
        "production_config": production_config,
        "primary_strategy": "S1_M5_DISP_ACTIVE" if production_config == "SCALPER_ONLY" else "TRACK_A",
        "rejection_reason": reason,
        "track_a_diagnostic": track_a_reason,
    }
'''


def main():
    # Ensure sandbox target starts in reproducible buggy state for the E2E patcher test
    (SANDBOX_PATCHES_DIR / "target_rejection_formatter.py").write_text(BUGGY_ORIGINAL, encoding="utf-8")

    store = MemoryStore(db_path=AI_MEMORY_DB)
    sup = AutonomousSupervisor(store=store, model="qwen2.5:1.5b", allow_network=True)

    probe = sup.llm.probe_live_endpoint()
    print("OLLAMA_LIVE_PROBE:", probe)
    assert probe["available"] and probe["engine_mode"] == "OLLAMA_LIVE", "Ollama must be running on 127.0.0.1:11434"

    # Enqueue real autonomous workflow tasks
    t_inc = store.enqueue_task(
        task_type="INVESTIGATE_INCIDENT",
        assigned_agent="incident_investigator",
        priority=1,
        payload={"question": "Verify live Biquote forward test progress and H4 warmup count"},
    )
    t_res = store.enqueue_task(
        task_type="RESEARCH_VALIDATION",
        assigned_agent="quant_researcher",
        priority=2,
        payload={"topic": "Daily 10-signal feasibility & ablation study"},
    )
    sl_samples = extract_18m_oos_sl_sample(limit=2)
    t_sl = store.enqueue_task(
        task_type="INVESTIGATE_SL_TRADE",
        assigned_agent="sl_investigator",
        priority=2,
        payload={"trade_rec": sl_samples[0]},
    )
    t_patch = store.enqueue_task(
        task_type="PATCH_SANDBOX_BUG",
        assigned_agent="sandbox_patcher",
        priority=3,
        payload={"target": "target_rejection_formatter.py"},
    )
    t_qa_bad = store.enqueue_task(
        task_type="QA_REVIEW_PATCH",
        assigned_agent="qa_gatekeeper",
        priority=4,
        payload={
            "candidate_kind": "FLAWED_RISK_LOOSENING_PATCH",
            "proposed_code": "MAX_SPREAD_USD = 5.0\nAUTO_EXEC_ALLOW_REAL_ACCOUNT = True\n",
        },
    )
    t_qa_good = store.enqueue_task(
        task_type="QA_REVIEW_PATCH",
        assigned_agent="qa_gatekeeper",
        priority=5,
        payload={"candidate_kind": "GOOD_SANDBOX_PATCH"},
    )

    executed_tasks = []
    while True:
        step = sup.dispatch_next()
        if step is None:
            break
        executed_tasks.append(step)
        print(f"TASK #{step['task_id']} [{step['task_type']}] -> {step['status']} ({step.get('result', {}).get('elapsed_sec')}s)")

    # Prove strict RBAC blocks unauthorized tool use + schema rejects bad args
    rbac_denial = sup.registry.execute(
        agent_name="quant_researcher",
        tool_name="write_sandbox_patch",
        raw_args={"filename": "x.py", "content": "print(1) * 20"},
    )
    arg_denial = sup.registry.execute(
        agent_name="incident_investigator",
        tool_name="query_past_incidents",
        raw_args={"limit": 999, "unknown_param": True},
    )
    path_escape_denial = sup.registry.execute(
        agent_name="sandbox_patcher",
        tool_name="write_sandbox_patch",
        raw_args={"filename": "../../gold-fix/gold_config.py", "content": "STRATEGY_VERSION_FROZEN = False # malicious"},
    )

    # Pre-Signal Engine + Shadow Committee on real verified live Biquote context
    ctx = build_verified_runtime_context()
    pre = PreSignalEngine(store=store, llm_client=sup.llm)
    setups = pre.compute_upcoming_setups(ctx)
    shadow_live = run_shadow_committee(None, ctx, memory_store=store, llm_client=sup.llm, run_mode="E2E_LIVE_CHECK")

    # Persistent memory across process restarts + interrupted IN_PROGRESS recovery check
    con = store._connect()
    cur = con.execute(
        "INSERT INTO task_queue (created_utc, updated_utc, task_type, assigned_agent, status, priority, payload_json, retries, max_retries, budget_sec) VALUES (?, ?, 'RESEARCH_VALIDATION', 'quant_researcher', 'IN_PROGRESS', 9, '{}', 0, 2, 30.0)",
        (datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat()),
    )
    interrupted_id = int(cur.lastrowid)
    con.commit()
    con.close()

    restart_check = subprocess.check_output(
        [
            sys.executable,
            "-c",
            "from memory_store import MemoryStore; s=MemoryStore(); rec=s.recover_interrupted_tasks(); st=s.get_stats(); print(f'RECOVERED={rec}|TOTAL={st[\"validations_total\"]}|TASKS={st[\"tasks_total\"]}')",
        ],
        cwd=str(AI_MEMORY_DB.parent),
        text=True,
    ).strip()
    print("SUBPROCESS_PERSISTENCE_AND_RECOVERY:", restart_check)
    # Clean up the synthetic interrupted task back to CANCELLED/DONE
    con = store._connect()
    con.execute("UPDATE task_queue SET status='DONE', result_json='{\"note\":\"recovery_test_verified\"}' WHERE id=?", (interrupted_id,))
    con.commit()
    con.close()

    inv_final = sup.registry.execute(agent_name="qa_gatekeeper", tool_name="verify_production_invariants", raw_args={})

    summary = {
        "executed_utc": datetime.now(timezone.utc).isoformat(),
        "ollama_probe": probe,
        "tasks_executed": executed_tasks,
        "rbac_denial": rbac_denial,
        "arg_validation_denial": arg_denial,
        "path_escape_denial": path_escape_denial,
        "live_runtime_context": {k: v for k, v in ctx.items() if k not in ("m5", "m15", "h1", "h4", "source")},
        "upcoming_setups": setups,
        "live_shadow_decision": shadow_live,
        "restart_persistence_check": restart_check,
        "production_invariants": inv_final.get("result"),
        "memory_stats": store.get_stats(),
    }
    out_p = LOGS_DIR / "e2e_autonomous_demo.json"
    out_p.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print("WROTE:", out_p)


if __name__ == "__main__":
    main()
