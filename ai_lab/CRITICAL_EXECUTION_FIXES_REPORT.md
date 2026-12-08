# Critical Execution & Measurement Fixes Report (Phase 3)

**Verified UTC:** `2026-12-04T16:52:54Z` (`ai_lab/logs/paper_parity_benchmark.json` & `ai_lab/logs/continuous_shadow_comparison.json`)

---

## 1. Chronological Performance Metrics Fix (`ai_lab/metrics_engine.py`)

Phase 2's `compute_track_metrics` previously returned a hardcoded `max_dd_r = 0.0` stub and `99.0` for infinite profit factor.

**Implemented Corrections:**
- **Chronological Sorting:** Closed trades (`TP_HIT`, `SL_HIT`, `EXPIRED_CLOSED`) are sorted strictly by `(closed_utc, exit_idx, created_utc, id)` before accumulating `equity_curve_r`.
- **True Peak-to-Trough Drawdown:** Tracks running peak equity and records exact maximum drawdown (`max_dd_r`), `max_consecutive_losses`, `sl_hit_rate_pct`, `win_rate_pct`, `expectancy_r`, `net_r`, `avg_exposure_min`, and sweep-line `max_concurrent_positions`.
- **Honest Profit Factor Labeling (No Arbitrary `99`):**
  - `closed == 0` -> `profit_factor = None`, `profit_factor_label = "UNDEFINED_INSUFFICIENT_DATA"`
  - `gross_win > 0 and gross_loss == 0` -> `profit_factor = None`, `profit_factor_label = "INFINITE_ZERO_LOSSES"` *(verified in parity test)*
  - `gross_win == 0 and gross_loss == 0` -> `profit_factor = None`, `profit_factor_label = "UNDEFINED_ZERO_PNL"`
  - `gross_loss > 0` -> finite `round(gross_win / gross_loss, 3)`, `profit_factor_label = "FINITE"`.

---

## 2. Pre-Signal Cache Invalidation & Probability Honesty (`ai_lab/pre_signal_engine.py`)

- Every prepared BUY and SELL setup carries a unique `setup_id`, `strategy_id`, `market_snapshot_fingerprint` (SHA-256 of M5 closed bar timestamp, H1/H4 trend, market regime, news blackout, data quality, spread bucket, emergency stop, production config), structural invalidation price, trigger level, bull/bear cases, independent counterargument, and `evidence_age_sec`.
- **Strict Multi-Axis Invalidation:** `get_fresh_setup_evidence(side, ctx)` invalidates cached analysis whenever candle timestamp, H1/H4 structure, regime, news blackout, data quality, emergency stop, production config, spread jump (`> +$0.20` or `> $0.80`), structural invalidation breach, or TTL changes — never reusing stale cache solely because spot price remained close to `ref_price`.
- **Probability Discipline:** Explicitly distinguishes `preliminary_readiness_score` (`0..1` heuristic) from `win_probability_estimate = None` (`win_probability_note = "PRELIMINARY_READINESS_NOT_WIN_PROBABILITY"`).

---

## 3. Decoupled Non-Blocking Continuous Service (`ai_lab/continuous_shadow_service.py`)

- Removed synchronous Ollama calls (`run_shadow_committee(..., allow_llm_network=True)`) from the signal-trigger critical path and moved SL root-cause investigations onto persistent SQLite `task_queue` drained by a dedicated background worker thread (`_bg_task_worker`).
- Upgraded `BiquoteSource(enable_stream=True)` with rolling timestamped tick observations and M1 bar boundary checks.
