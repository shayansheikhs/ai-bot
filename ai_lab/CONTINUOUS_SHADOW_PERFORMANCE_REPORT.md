# Continuous Shadow Service Performance, Parity & Latency Report

**Generated (UTC):** `2026-12-04T17:38:30Z`  
**Service Snapshot Timestamp:** `2026-12-04T17:37:31.875444+00:00`  
**Parity Verification Timestamp:** `2026-12-04T16:52:53.951003+00:00`  
**Primary Files:**
- [continuous_shadow_service.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/continuous_shadow_service.py)
- [continuous_shadow_comparison.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/continuous_shadow_comparison.json)
- [paper_execution_engine.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/paper_execution_engine.py)
- [paper_parity_benchmark.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/paper_parity_benchmark.py)
- [paper_parity_benchmark.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/paper_parity_benchmark.json)
- [metrics_engine.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/metrics_engine.py)
- [ai_dashboard_server.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/ai_dashboard_server.py)

---

## 1. Executive Summary

- **Non-Blocking Streaming Architecture Operational:** `continuous_shadow_service.py` ran continuously (`189` cycles, `45.46` elapsed minutes since Phase 3 restart, `0` failed recovery tasks) on real `BiquoteSource(enable_stream=True)` quotes (`Bid 3764.163 / Ask 3764.303`, `spread $0.14`, `age_sec 0.77s`, `H1 BULL`, `H4 184` bars, `RVOL15 0.632`).
- **True E2E Latency Separated From Async AI:** Deterministic scan (`scanner_det_avg_ms`) averaged **`67.23 ms`**, warm end-to-end decision-to-order latency (`e2e_signal_latency_last_ms`) measured **`105.69 ms`** (`avg 2,634.25 ms` dominated by cold boot candle fetch), while heavy local Ollama calls (`async_llm_last_ms = 4,912.81 ms`) ran **strictly off the critical path** inside the persistent SQLite worker queue. **`missed_entries_actual_price_runaway = 0`**.
- **Exact Live Statistical Honesty:** Because both `BASELINE` and `SHADOW_AI` paper tracks and the active 24h continuation forward test (`fwd_20261204_173419_c435c9`: `12` scans, `12 WAIT`, `0` closed trades) currently have **`0` closed live trades**, metrics accurately report **`profit_factor = null`**, **`profit_factor_label = "UNDEFINED_INSUFFICIENT_DATA"`**, and **`insufficient_data = True`** — never `99.0` or fabricated win rates.
- **Exact Controlled Parity Verified:** Using synthetic market fixtures (`paper_parity_benchmark.py`), shared `ShadowPaperEngine` verified exact `BASELINE == SHADOW_AI` parity (`net_r = +1.9887R`, `total_cost_usd = $0.37` extra slippage+commission without spread double-counting, `max_dd_r = 0.0`, `profit_factor_label = "INFINITE_ZERO_LOSSES"`, `restart_duplicate_blocked = True`, `ambiguous_intrabar_detected = True`).

---

## 2. Live Continuous Shadow Service Measurements (`45.46` Minutes Since Phase 3 Restart)

| Metric | `BASELINE` Live Paper Track | `SHADOW_AI` Live Paper Track | Frozen 24h Baseline Forward Test (`fwd_20261204_173419_c435c9`) |
|---|---:|---:|---:|
| Status | `RUNNING` (`189` cycles) | `RUNNING` (`189` cycles) | `RUNNING` (`12` scans) |
| Active Market Minutes | `45.46 min` | `45.46 min` | Pending first closed summary |
| Signals Emitted (`BUY / SELL`) | `0` | `0` | `0 BUY / 0 SELL / 12 WAIT` |
| Filled Trades / Open Pending | `0 / 0` | `0 / 0` | `0 / 0` |
| Closed Trades | `0` | `0` | `0` |
| Expired / Invalidated / Ambiguous | `0 / 0 / 0` | `0 / 0 / 0` | `0 / 0 / 0` |
| Win Rate / SL Hit Rate | `null / null` | `null / null` | `INSUFFICIENT DATA` |
| Profit Factor & Label | `null` (`UNDEFINED_INSUFFICIENT_DATA`) | `null` (`UNDEFINED_INSUFFICIENT_DATA`) | `INSUFFICIENT DATA` |
| Net R / Chronological Max DD R | `0.0000R / 0.0000R` | `0.0000R / 0.0000R` | `0.0000R / 0.0000R` |
| Total Extra Cost USD (`$0.37` rule) | `$0.00` | `$0.00` | `$0.00` |
| Insufficient Data Flag | `True` | `True` | `True` |

### Persistent Memory & Async AI Worker Telemetry
From `ai_lab/ai_memory.db` (`memory_stats`):
- `ollama_probe`: `available = True`, `engine_mode = "OLLAMA_LIVE"`, models `['qwen2.5:3b', 'qwen2.5:0.5b', 'qwen2.5:1.5b']` at `http://127.0.0.1:11434`.
- `validations_total`: `277` (`approved_shadow = 213`, `vetoed_shadow = 23` legacy/Phase 2 cumulative audit rows).
- `upcoming_setups_total`: `598` pre-computed directional setups stored in `upcoming_setups`.
- `task_queue`: `tasks_total = 7`, `tasks_done = 7` (non-blocking worker thread drained all queued LLM jobs cleanly).
- `tool_executions_total`: `63` verified calls logged in [ai_tool_execution_logs.jsonl](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/ai_tool_execution_logs.jsonl).
- `sl_investigations_total`: `11` | `incidents_logged`: `3` | `findings_total`: `2` | `patch_proposals_total`: `2`.

---

## 3. End-to-End Latency & Off-Critical-Path Separation

| Stage / Probe | Measured Latency (ms) | Data Source | Critical Path? |
|---|---:|---|---|
| Pre-signal Setup Prep (`pre_signal_setup_prep_ms`) | `0.49 ms` | `paper_parity_benchmark.json` | Background (`30s` refresh) |
| Cached AI Freshness Lookup (`cached_ai_freshness_lookup_ms`) | `0.043 ms` | `paper_parity_benchmark.json` | **Yes** (`< 0.1 ms`) |
| Cold Boot Candle Fetch (`runtime_ctx_and_candles_ms`) | `7,310.16 ms` | `paper_parity_benchmark.json` | Startup / cold fetch |
| Deterministic Signal Scan (`scanner_det_avg_ms`) | `67.23 ms` | Live `189`-cycle average | **Yes** |
| Warm E2E Signal-to-Paper-Order (`e2e_signal_latency_last_ms`) | **`105.69 ms`** | Live continuous service | **Yes** |
| Service E2E Average Including Cold Boot (`e2e_signal_latency_avg_ms`) | `2,634.25 ms` | Live `189`-cycle average | Startup amortized |
| Async Local Ollama Enrichment (`async_llm_last_ms`) | `4,912.81 ms` | Live `OLLAMA_LIVE` worker | **No (Async Worker)** |
| Missed Entries From Price Runaway | **`0`** | Continuous price-move guard | — |

---

## 4. Controlled Execution Parity, Bid/Ask Accounting & Edge-Case Verification

Executed via [paper_parity_benchmark.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/paper_parity_benchmark.py) (`paper_parity_benchmark.json`):

1. **Identical Shared Simulation Engine (`parity_exact_baseline_vs_shadow = True`):**
   - Given identical BUY LIMIT signal (`entry = 3750.00`, `sl = 3742.00`, `tp = 3766.00`, `risk = $8.00`), both `BASELINE` and `SHADOW_AI` tracks filled on `ask <= 3750.00` (with Bid/Ask spread already baked into execution prices, plus `$0.37` extra slippage+commission = `0.04625R` / `0.0466R` rounded after fill adjustment) and closed identically at TP:
     - `closed_trades = 1`, `win_rate_pct = 100.0%`, `sl_hit_rate_pct = 0.0%`
     - `profit_factor = null`, `profit_factor_label = "INFINITE_ZERO_LOSSES"`
     - `net_r = +1.9887R`, `max_dd_r = 0.0`, `total_cost_usd = $0.37`, `avg_exposure_min = 0.50 min`.
2. **Restart-Safe Duplicate Signal Prevention (`restart_duplicate_blocked = True`):**
   - Instantiating a fresh `ShadowMemoryStore` + `ShadowPaperEngine` against the same SQLite database blocked a duplicate signal sharing the same deterministic `signal_key` (`DUPLICATE_SIGNAL_KEY`).
3. **Intrabar Ambiguity & Exposure Cap (`ambiguous_intrabar_detected = True`):**
   - Confirmed `MAX_OPEN_POSITIONS_REACHED` (`max_open_positions = 1`) enforcement, and on an isolated M1 fixture where `[low, high]` pierced both SL and TP inside the same bar (`bar_low=3740.0 <= sl`, `bar_high=3768.0 >= tp`), recorded `status = "AMBIGUOUS"` (`ambiguous_count = 1`, conservative `-1.0 - cost_r` net accounting).

---

## 5. Control Center UI & Safety Invariants

- **AI Control Center (`http://127.0.0.1:8086`, `ai_dashboard_server.py`):** Exposes chronological equity curves, `profit_factor_label`, `e2e_signal_latency_last_ms`, `async_llm_last_ms`, `missed_entries_actual_price_runaway`, `ai_tool_execution_logs.jsonl` stream, `11` SL root-cause investigations, and `7`-stage self-improvement workflow audit cards (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False` permanently enforced).
- **Production Separation Verified:** No file inside `gold-fix/` was modified; the Gold UI (`http://127.0.0.1:8085`) and 24h baseline forward tester (`task-4475`) remain completely isolated from `ai_lab/`.
