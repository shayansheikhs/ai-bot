# Autonomous Multi-Agent AI Implementation Plan

**Scope:** Isolated execution in `ai_lab/` alongside empirical feasibility validation before any production cutover.

---

## Phase 1 — Telemetry & Baseline Validation (Executed)
- Preserve live 4-hour Biquote paper forward test (`fwd_20261203_233538_40c8b9`) uninterrupted under `SCALPER_ONLY` (`v4.1`).
- Document H4 warmup (`180 / 200` bars), H1 EMA20/50 fallback behavior, and per-strategy rejection diagnostics (`ai_lab/H4_WARMUP_AND_REJECTION_AUDIT.md`).
- Complete 25-module AST capability audit (`ai_lab/EXISTING_AGENT_CAPABILITY_AUDIT.md`).

## Phase 2 — Persistent Memory & Tool-Calling Runtime (`ai_lab/`)
- Implement `ai_lab/memory_store.py` managing SQLite schema (`shadow_validations`, `incident_logs`, `qa_verdicts`) in `ai_lab/ai_memory.db`.
- Implement `ai_lab/llm_client.py` supporting:
  - Local Ollama `/api/chat` and OpenAI-compatible JSON/tool-calling payloads (`tools`, `tool_calls` multi-turn dispatch).
  - Read-only analytical tool registry (`get_market_snapshot`, `query_past_incidents`, `check_risk_invariants`).
  - Fail-closed explicit fallback (`DETERMINISTIC_SHADOW_ENGINE`) when Ollama is unreachable.

## Phase 3 — 10-Role Shadow Committee, Devil's Advocate & Independent QA Gate (`ai_lab/`)
- Implement `ai_lab/shadow_agents.py` executing Roles 1–10 in strict sequence:
  - Roles 1–8 generate normalized feature & confluence checks with explicit reason codes.
  - Role 9 generates adversarial invalidation thesis (`devils_advocate_risks`, `adverse_score`).
  - Role 10 (**Independent QA Gatekeeper**) issues final `APPROVED_SHADOW` vs `VETOED_SHADOW` verdict and logs full audit trace into `ai_memory.db`.
- Include **Autonomous Incident Self-Healer (`investigate_and_propose_remediation`)** that matches operational incidents (e.g., `H4_WARMUP_DEFICIT`, `BIQUOTE_WS_DISCONNECT`, `CALENDAR_STALE`, `RVOL_DROUGHT`) against SQLite incident memory and outputs non-destructive sandbox remediation plans.

## Phase 4 — Shadow Runner, Multi-Strategy Empirical Research & Verification Gate
- Run `ai_lab/research_10_signals_daily.py` across untouched `18M` (`2025-05-01–2026-11-16`) IS/OOS splits and `40D` datasets to test whether 8–12 unique quality signals/day is empirically achievable with positive expectancy under realistic costs & `+1` bar delay.
- Run `ai_lab/shadow_runner.py` to evaluate both live Biquote state and identical historical `S1_M5_DISP_ACTIVE` trades (Baseline vs. Shadow-AI Veto).
- Verify all unit/integration behavior with `python -m pytest ai_lab/test_ai_lab.py -v` without disturbing any existing `gold-fix/` tests or daemons.

## Phase 5 — Optional Local Ollama Cutover (Host Prerequisite)
- Once the user installs Ollama on Windows and runs `ollama pull qwen2.5:1.5b` (or `qwen2.5:3b`), `ai_lab/llm_client.py` automatically switches from `DETERMINISTIC_SHADOW_ENGINE` to live Ollama tool-calling mode via `http://127.0.0.1:11434/api/chat`.
