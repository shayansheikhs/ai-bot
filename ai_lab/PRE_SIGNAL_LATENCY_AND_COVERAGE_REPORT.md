# Pre-Signal Asynchronous Latency & Coverage Report

**Generated (UTC):** `2026-12-04T21:16:00Z`  
**Scripts & Evidence:**
- [pre_signal_engine.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/pre_signal_engine.py)
- [pre_signal_coverage_benchmark.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/pre_signal_coverage_benchmark.py) | [pre_signal_coverage_benchmark.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/pre_signal_coverage_benchmark.json)
- [continuous_shadow_service.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/continuous_shadow_service.py) | [continuous_shadow_comparison.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/continuous_shadow_comparison.json)

---

## 1. Zero-Delay Architecture & Separation of Concerns

1. **Deterministic Final Confirmation Never Waits for LLMs:** `continuous_shadow_service.py` computes upcoming `BUY` and `SELL` setup dossiers via `PreSignalEngine.compute_upcoming_setups(ctx)`, schedules expensive local Ollama reasoning asynchronously (`schedule_async_enrichment`), and validates entries using fast deterministic checks (`scap.evaluate_scalper_signal` + cached fresh-evidence lookup via `get_fresh_setup_evidence`) before recording paper orders.
2. **Strict Cache Invalidation Guardrails:** `get_fresh_setup_evidence` hashes `(m5_bar_time, h1_trend, h4_trend, market_regime, news_blocked, data_quality_ok, emergency_stop, production_config, is_active_session, spread_bucket)` and invalidates immediately on spread jump (`> +$0.20` or `> $0.80`), structural breach, `0.35 * ATR` drift, or `180s` TTL expiration.

---

## 2. Measured Latency Distribution (P50 / P95 / P99) & Pre-Entry Coverage

### 2.1 Live Continuous Streaming Service (`14` Phase-4 Cycles, `BiquoteSource(enable_stream=True)`)
| Pipeline Stage | P50 (ms) | P95 (ms) | P99 (ms) | Avg / Last (ms) | Blocks Signal Delivery? |
|---|---:|---:|---:|---:|---|
| Deterministic Strategy Confirmation (`det_percentiles_ms`) | **`3.12 ms`** | `5.80 ms` | `109.47 ms` | `10.96 ms` | Critical path (`< 6 ms` P95) |
| Full E2E (`obs -> setup -> cached AI lookup -> confirm -> track update`) | **`200.42 ms`** | `2,986.28 ms` | `3,133.95 ms` | Avg `1,022.38 ms` / Last **`146.21 ms`** | Critical path |
| Async Local Ollama Enrichment (`async_llm_percentiles_ms`) | `6,872.34 ms` | `8,779.54 ms` | `13,139.42 ms` | Last `6,069.77 ms` | **No (Background Thread)** |

- **Live Pre-Signal Coverage Status:** `pre_signal_cycles = 14`, `setups_prepared = 28`, `expired_or_invalidated_analyses = 0`, `actionable_candidates_seen = 0`, `missed_entries_actual_price_runaway = 0`.
- **Honest Caveat:** Because `0` live `S1` actionable triggers occurred during this post-restart observation window, `pre_signal_coverage.status` explicitly reports **`INSUFFICIENT_ACTIONABLE_EVENTS`** (`coverage_pct = null`). Zero missed entries in a 0-signal window is **not** proof of coverage under live triggers.

### 2.2 Strictly Unseen Holdout Replay Coverage (`2026-11-16 .. 2026-12-01`)
To test real actionable triggers without fabricating events, `pre_signal_coverage_benchmark.py` replayed **`3,228`** M5 bars across `STRICTLY_UNSEEN_HOLDOUT`:
- **`actionable_candidates_detected`:** `52`
- **`candidates_with_fresh_ai_before_trigger`:** **`52 / 52` (`100.0%` coverage)** when pre-signal dossiers are computed inside the active bar window (`0` expired/invalidated on identical bar snapshot).
- **Deterministic Scan Latencies:** `P50 = 0.002 ms` | `P95 = 0.011 ms` | `P99 = 0.022 ms`.
- **E2E Confirmation + Fresh Evidence Lookup:** `P50 = 0.068 ms` | `P95 = 0.084 ms` | `P99 = 0.132 ms`.
- **Remaining Async Risk:** Because local Xeon CPU `qwen2.5:1.5b` takes `~6.87s` P50 (`13.14s` P99), if an actionable breakout fires inside the *first `7–13` seconds* of a brand-new M5 candle open before the async worker completes that candle's refresh, deterministic confirmation proceeds immediately with cached heuristic/prior readiness rather than delaying entry.
