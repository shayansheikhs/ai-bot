# AI Architecture Research Report: Autonomous Self-Healing & 10-Role Shadow Multi-Agent System

**Status:** Shadow-Mode Isolation Design (`ai_lab/` only — frozen `v4.1` & `SCALPER_ONLY` untouched)

---

## 1. Unified Architecture Synthesizing the Three Master Prompts

```
LIVE DATA (Biquote / OANDA / Desk DB)
   │
   ├──► Deterministic Core Guardrails (Immutable Hard Rails in gold-fix/)
   │       • Emergency Stop, Drawdown Cap, Session Killzone, News Calendar,
   │       • Quote Freshness (< MAX_TICK_AGE_SEC), Spread (<= MAX_SPREAD_USD)
   │
   ├──► Signal Candidate Emitter (v4.1 S1_M5_DISP_ACTIVE + Research Multi-Sleeve Shadow)
   │
   └──► Isolated AI Lab Layer (ai_lab/) — SHADOW / VETO-ONLY
           │
           ├── A. LLM + Tool Runtime (ai_lab/llm_client.py)
           │      • Local Ollama `/api/chat` + OpenAI-compatible JSON tool calling
           │      • Explicit `DETERMINISTIC_SHADOW_ENGINE` fallback when Ollama absent
           │
           ├── B. Persistent Memory (ai_lab/ai_memory.db)
           │      • `shadow_validations`: per-candidate 10-role audit & VETO/APPROVE decisions
           │      • `incident_logs`: self-healing root cause + remediation tracking
           │      • `qa_verdicts`: independent gatekeeper ledger & drift metrics
           │
           ├── C. 10-Role Pre-Signal Validation Graph (ai_lab/shadow_agents.py)
           │      1. Market Regime Agent
           │      2. SMC & MTF Structure Agent
           │      3. Liquidity & Tick-Volume Proxy Agent
           │      4. Session & Macro/News Agent
           │      5. Early Entry Intelligence Agent
           │      6. Execution Feasibility & Spread/Slippage Agent
           │      7. Risk & Position Sizing Invariant Agent
           │      8. Lesson-Memory & Mistake-Prevention Agent
           │      9. Pre-Signal Devil's Advocate / Contrarian Agent
           │     10. Independent Supervisor & QA Gatekeeper (No signal-generation conflict)
           │
           └── D. Autonomous Incident Watchdog & Self-Healing Loop
                  Watchdog Event -> Root-Cause Analyzer -> Memory Recall -> Patch Proposal -> Automated Pytest Verify
```

---

## 2. Hard Safety & Governance Invariants

1. **No Auto-Loosening / No Forced Signals:** The AI layer may **VETO** (`shadow_action = VETO`) weak or late setups in shadow mode; it can **never** override deterministic spread, news, emergency stop, or stop-distance caps, nor force trades in quiet markets.
2. **Clean Separation of Duty:** Roles 1–8 score confluence; Role 9 deliberately constructs the **strongest counter-case** (`bull/bear invalidation risks`); Role 10 (**Independent QA Gatekeeper**) checks structural invariants (`min R:R`, no chasing far past displacement impulse, regime alignment) independently of candidate generation.
3. **LLM Honesty & Reproducibility:** Whenever live Ollama is offline (`BLOCKED_OLLAMA_NOT_INSTALLED`), `LLMClient` labels every trace `engine_mode = DETERMINISTIC_SHADOW_ENGINE` — zero simulated tok/s, zero hidden cloud calls.
4. **Promotion Rule:** Before any shadow rule, LLM veto filter, or candidate strategy sleeve could ever leave `ai_lab/` for `gold-fix/`, it must clear IS/OOS positive expectancy under `+$0.30/$0.60` spread + `$0.15` slippage + `$0.07` commission, `+1` bar execution latency stress test, zero regression across all `gold-fix` unit tests, and human sign-off.
