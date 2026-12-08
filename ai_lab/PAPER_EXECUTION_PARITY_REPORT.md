# Paper Execution Parity & Bid/Ask Verification Report

**Verified UTC:** `2026-12-04T16:52:54Z` (`ai_lab/paper_parity_benchmark.py` -> `ai_lab/logs/paper_parity_benchmark.json`)

---

## 1. Shared Execution Engine Parity (`ShadowPaperEngine` in `ai_lab/paper_execution_engine.py`)

Both `BASELINE` and `SHADOW_AI` tracks route through identical order validation, tick/M1 lifecycle evaluation, risk bounds, and cost accounting:

- **Persistent Duplicate Protection Across Restarts:** `signal_key = "{track}|{strategy_id}|{side}|{m5_bar_time}"` saved in SQLite `shadow_paper_trades` and reloaded on startup (`restart_duplicate_blocked = True`).
- **Pending LIMIT Lifecycle:** `20 min` order expiration (`EXPIRED`), pre-entry structural stop breach invalidation (`INVALIDATED`), `MAX_OPEN_POSITIONS = 1` exposure limit (`MAX_OPEN_POSITIONS_REACHED` verified), and `600 s` post-close strategy cooldown.
- **Stale-Data Fail-Closed Guard:** Blocks order submission and lifecycle advancement whenever `tick_age_sec > MAX_TICK_AGE_SEC (20s)` or `not data_quality_ok`.
- **Immutable Snapshots Stored at Every Stage:** `setup_snapshot`, `approval_snapshot`, `entry_fill_snapshot`, and `exit_snapshot` persisted inside `meta_json`.

---

## 2. Zero Double-Counted Spread & Gap Ambiguity Proof

- **Bid/Ask-Correct Accounting Verified:**
  - Parity scenario (`BUY` LIMIT `3750.20`, SL `3742.20`, TP `3766.20`, spread `$0.14`):
    - Filled at `Ask = 3750.14` (`risk = 3750.14 - 3742.20 = $7.94`), closed at `Bid = 3766.30`.
    - Spread (`$0.14`) is naturally captured in Ask-in / Bid-out execution (`3766.30 - 3750.14 = +$16.16`).
    - Incremental transaction friction deducted **only** `2 * slippage ($0.15) + commission ($0.07) = $0.37` (`total_cost_r = 0.0466`).
    - Both `BASELINE` and `SHADOW_AI` produced bit-identical results: `net_r = +1.9887R`, `closed_trades = 1`, `profit_factor = None`, `profit_factor_label = "INFINITE_ZERO_LOSSES"`, `max_dd_r = 0.0`.
- **Gap & Intrabar Dual-Hit Ambiguity Protection:** Tested with synthetic M1 candle enclosing both SL (`3768.00`) and TP (`3744.00`) -> engine recorded **`AMBIGUOUS`** without fabricating a win or loss (`ambiguous_intrabar_detected = True`).
