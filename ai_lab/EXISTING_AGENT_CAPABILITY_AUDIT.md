# Existing Agent & Engine Capability Audit (`gold-fix/`)

**Audit UTC:** `2026-12-04T00:00:06Z` (`ai_lab/logs/existing_agents_audit.json`)
**Modules Audited:** **`25`** (`0` missing)
**Total Code Size:** **`9,946` lines** | **`147` top-level functions** | **`10` classes**
**Real LLM / Tool-Calling Modules Currently Present:** **`0 / 25`** (`100% DETERMINISTIC_RULES_PYTHON`)

---

## 1. Module Inventory Summary

Every agent, engine, orderflow helper, registry, and learning module inside `gold-fix/` was parsed via Python `ast` (`ai_lab/audit_existing_agents.py`):

| Module | Lines | Classes | Top-Level Functions | Primary Role | Runtime Paradigm |
|---|---:|---|---:|---|---|
| `advanced_desk_engine.py` | 1022 | `—` | 20 | Multi-TF ATR, 8-state regime, fail-closed safety & entry gates | Deterministic Python |
| `agent_1_session_news.py` | 278 | `—` | 7 | Session killzones & calendar news blocking | Deterministic Python |
| `agent_2_usd_gate.py` | 223 | `—` | 4 | USD rolling macro context & US10Y gate | Deterministic Python |
| `agent_3_smc_structure.py` | 1955 | `—` | 32 | Multi-TF swings, FVG, OB, sweep, MSS/BOS, 7-tier H4 | Deterministic Python |
| `agent_4_quant_risk.py` | 296 | `—` | 2 | ATR SL, lot sizing, spread/margin, net R:R | Deterministic Python |
| `agent_bus.py` | 79 | `AgentMessage`, `AgentMessageBus` | 0 | Thread-safe in-memory event bus | Deterministic Python |
| `agent_correlation.py` | 74 | `CorrelationBot` | 0 | Cross-asset SMT divergence & macro proxy | Deterministic Python |
| `agent_flow.py` | 87 | `FlowMaster` | 0 | Order-flow & volume profile specialist | Deterministic Python |
| `agent_ict_strategy.py` | 165 | `IctStrategist` | 0 | Institutional ICT/SMC setup synthesizer & scorer | Deterministic Python |
| `agent_inspector.py` | 171 | `QualityInspector` | 0 | Structural quality checker | Deterministic Python |
| `agent_liquidity.py` | 186 | `LiquidityMapper` | 0 | Liquidity pool & runway guard | Deterministic Python |
| `agent_scalper.py` | 328 | `—` | 6 | Production `S1_M5_DISP_ACTIVE` (H4+H1 fallback + M5 displacement) | Deterministic Python |
| `agent_scout.py` | 138 | `PatternScout` | 0 | Maker pattern scout | Deterministic Python |
| `agent_sniper.py` | 63 | `SniperExec` | 0 | 5M micro-structure entry refinement | Deterministic Python |
| `footprint_engine.py` | 122 | `—` | 1 | Honest volume-node / footprint availability adapter | Deterministic Python |
| `gold_coordinator.py` | 800 | `JournalReadError` | 14 | Track A coordinator, confirmation state, journal & outcomes | Deterministic Python |
| `heatmap_engine.py` | 1041 | `—` | 14 | Session VWAP, liquidity walls, sweep & absorption engine | Deterministic Python |
| `lesson_learning.py` | 161 | `—` | 7 | Signal feature persistence & loss log pattern analyzer | Deterministic Python |
| `lessons_guard.py` | 74 | `—` | 5 | `lessons.json` deterministic block/warn/flip rule evaluator | Deterministic Python |
| `missed_opportunity_tracker.py` | 290 | `—` | 5 | Two-phase rejected candidate & missed move diagnostics | Deterministic Python |
| `orderflow.py` | 179 | `—` | 7 | Proxy volume profile & tick-delta calculations | Deterministic Python |
| `performance_tracker.py` | 421 | `—` | 7 | Per-setup attribution & rolling edge-decay monitor | Deterministic Python |
| `strategy_families.py` | 555 | `—` | 11 | 7 canonical executable strategy families | Deterministic Python |
| `strategy_registry.py` | 1033 | `—` | 5 | Strategy qualification tiering, selector & 10-state machine | Deterministic Python |
| `test_production_strategy_audit.py` | 205 | `TestProductionStrategyAudit` | 0 | Behavioral integration test suite | Deterministic Python |

---

## 2. Strengths vs. Gaps Against Master Prompt Upgrade Goals

### What Is Already Strong (Do Not Re-Implement)
1. **Deterministic Risk & Policy Enforcement:** `production_policy.py`, `advanced_desk_engine.py`, and `agent_4_quant_risk.py` enforce `SCALPER_ONLY`, emergency stop, daily drawdown caps, session windows, calendar blocking, quote staleness, spread limits, and permanent disabled real-money execution (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`).
2. **Unified Execution Strategy Engine:** `strategy_families.py` already provides causal evaluation across 7 canonical strategy families using shared `agent_3_smc_structure` and `agent_scalper` primitives.
3. **Diagnostic Attribution Hooks:** `missed_opportunity_tracker.py`, `performance_tracker.py`, and `lesson_learning.py` already capture baseline metrics and rejected setups.

### Critical Architectural Gaps Requiring Shadow AI Upgrade (`ai_lab/`)
1. **Zero Genuine Agentic LLM / Tool-Calling Runtime:** All 25 modules are static Python rule graphs (`real_llm_modules_count = 0`). None invoke local LLM reasoning, structured JSON tool calls, or external reasoning graphs.
2. **Missing Pre-Signal Adversarial & Independent QA Roles:** No module performs Role 9 (**Devil's Advocate / Contrarian thesis stress-testing**) or Role 10 (**Independent QA Gatekeeper** separated from signal emitters).
3. **No Autonomous Incident Self-Healing Loop:** Existing `agent_inspector.py` checks static setup quality; there is no event-driven Watchdog -> Investigator -> Root-Cause Analyzer -> Git/Sandbox Patch Proposer -> Re-Test Verifier workflow for provider disconnects, H4 warmup gaps, calendar staleness, or silent signal droughts.
4. **Flat File Learning vs. Queryable Episodic/Semantic Memory:** `lesson_learning.py` appends CSV/JSON files; it lacks a structured SQLite memory database (`ai_memory.db`) linking pre-signal critiques, market regime snapshots, incident diagnostics, and QA promotion verdicts across runs.
5. **Dual-Track Regime Separation:** Track A remains blocked during `< 200` H4 bars while `S1_M5_DISP_ACTIVE` operates in `SCALPER_ONLY`. Shadow multi-agent scoring must preserve deterministic risk rails as hard non-negotiable vetoes (`Shadow/Veto-Only`, never forcing entries).
