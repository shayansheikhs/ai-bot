# Gold Trading Bot — Validation and Release Report

**Date:** 2026-12-05 (PKT / UTC)  
**Production Baseline Status:** Frozen **`v4.1` (`SCALPER_ONLY`)** preserved (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`, `signals_only_mode: true`). No alternative track qualified to replace the frozen baseline.  
**Live Forward Sample Verdict:** **`INSUFFICIENT_LIVE_SAMPLE`** (`closed_trades = 0`; live market closed on weekend at audit time).

---

## 1. Real Chrome Browser Regression Verification

Verified using real installed Google Chrome via Playwright (`ai_lab/chrome_regression_test.py`) against live local servers (`:8085` `GOLD_DESK_SOURCE=biquote`, `:8086` AI Control Center with live Ollama) across `1920x1080`, `1366x768`, and `1024x768` viewports.

### Controls & Views Verified
- **Main SMC Chart (`:8085`)**: Chart rendering, timeframe controls, overlays, zero `undefined`/`NaN` text in all 16 cards.
- **Agents / Diagnostics (`:8085`)**: Diagnostics panels, live telemetry, engine status (`SCALPER_ONLY`).
- **Agent Floor (`:8085`)**: Studio and Dark themes plus Agent Inspector clicks (`SENTINEL`, `SCOUT`, `COMMANDER`, `VAULT`).
- **Heatmap (`:8085`)**: Timeframes `1m` through `D`, 7 visualization layers, and Emergency Stop button toggle (tested and restored OFF).
- **Settings (`:8085`)** and **AI Control Center (`:8086`)**: Confirmed `OLLAMA LIVE` status, non-overlapping responsive layout at `1024x768`, `1366x768`, and `1920x1080`.

### Console, Network & Layout Telemetry
- **Local console errors:** `0`
- **Uncaught `page_errors`:** `0`
- **Local HTTP 4xx/5xx network errors:** `0`
- **Layout issues (`1920x1080`, `1366x768`, `1024x768`):** `0`
- **Third-party console warnings:** `2` errors from `tradingview-widget.com` (`Permissions policy violation: unload`).

### UI & Server Regressions Fixed
- `gold-fix/web/heatmap_view.js`: Resolved vertical label collision for close liquidity walls (sorted screen `y`, enforced `12px` spacing clamped within plot bounds) and eliminated double-click/async race in `toggleEmergencyStop()` (disabled button during POST, synced state from JSON response, forced `refreshHeatmap(true)`).
- `gold-fix/tests/test_dashboard_isolation.js`: Added regression check for close liquidity wall label separation (`>= 10px`).
- `gold-fix/gold_ui_server.py` & `ai_lab/ai_dashboard_server.py`: Added `_DeskHTTPServer` / `ThreadingHTTPServer` `allow_reuse_address = True` and `request_queue_size = 64` to eliminate transient Winsock `ERR_CONNECTION_REFUSED` during concurrent Heatmap fetches.
- `ai_lab/ai_dashboard_server.py`: Added a 10-second cache on `_get_host_telemetry()` to avoid spawning PowerShell on every 5-second UI poll.
- `gold-fix/web/index.html` & `ai_lab/web/index.html`: Added `<link rel="icon" href="data:,">` to eliminate `/favicon.ico` 404 console errors.

### Captured Screenshots (`ai_lab/final_results/screenshots/`)
1. `01_main_smc_chart_1920.png`
2. `02_agents_diagnostics_1920.png`
3. `03_floor_studio_1920.png`
4. `04_floor_dark_1366.png`
5. `05_heatmap_15m_1920.png`
6. `06_heatmap_1366.png`
7. `07_settings_1920.png`
8. `08_ai_control_center_1920.png`
9. `09_responsive_1024.png`

Full JSON telemetry: `ai_lab/final_results/chrome_regression_report.json`.

---

## 2. Backtesting & Live Paper Execution Parity

Engine fixes implemented in `ai_lab/final_quant_core.py`, `ai_lab/paper_execution_engine.py`, `ai_lab/memory_store.py`, `ai_lab/continuous_shadow_service.py`, and `ai_lab/runtime_context.py`:
- **Single-Position Chronological Loop (`run_chronological_backtest`)**: Enforces `max_pending_or_active == 1` with `released_idx`, post-close cooldown, and duplicate `signal_key` guard (`overlaps = 0` verified across every track, policy, and split).
- **Zero Look-Ahead Bias**: `_enrich_cache()` and `F07_LONDON_NY_SESSION` use strictly causal `asian_hi_so_far` and `asian_lo_so_far`; `simulate_trade()` enforces `split_end_idx` hard boundaries.
- **Exact Lifecycle & Cost Parity (`ExecutionPolicy`, `policy_for_mode`)**: Unified `SINGLE_TP2`, `PROD_FORWARD_50_15R`, and `PARTIAL_BE_V4` between backtesting and `ShadowPaperEngine` (including pre-entry SL invalidation, Bid/Ask fills/exits, single `$0.37` friction charge without double-counting spread, and `max_hold_bars` checks after SL/TP checks).

### Prospective Biquote Exact Parity Replay (`ai_lab/final_results/biquote_prospective_parity_replay.json`)
Comparing `run_chronological_backtest()` against bar-by-bar `ShadowPaperEngine` on unseen prospective Biquote data:

| Policy | Backtest Filled / Net R | ShadowPaperEngine Closed / Net R | Exact Trade & 4-Decimal R Match |
| --- | --- | --- | --- |
| `SINGLE_TP2` | 2 / `+2.7428R` | 2 / `+2.7428R` | Yes (`0` overlaps) |
| `PROD_FORWARD_50_15R` | 2 / `+2.855R` | 2 / `+2.855R` | Yes (`0` overlaps) |
| `PARTIAL_BE_V4` | 2 / `+2.1812R` | 2 / `+2.1812R` | Yes (`0` overlaps) |

---

## 3. Independent Strategy Comparison, Ablation & Frequency Study

Script: `ai_lab/run_verified_parity_validation.py` (`overlaps = 0` across all runs). Refreshed `gold-fix/data/biquote_archive/` prior to run (`M1`: 1012 bars to `2026-12-04T21:56:00Z`; `M5`: 556 bars to `2026-12-04T21:50:00Z`).

### Unconfounded `POOLED_OOS` Track Comparison (1-Position Parity)

| Policy | Track | Filled / Raw | Win Rate | Profit Factor | Net R | Max DD | Sig/Day |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SINGLE_TP2` | `Track_A_Frozen_S1` | 247 / 350 | 38.87% | 1.144 | `+20.24R` | 14.37R | 1.37 |
| `SINGLE_TP2` | `Track_B_Det_R5` | 117 / 172 | 39.32% | 1.216 | `+15.08R` | 13.01R | — |
| `SINGLE_TP2` | `Track_C_R5_E4` | 140 / 171 | 38.57% | 0.995 | `-0.45R` | 18.24R | — |
| `SINGLE_TP2` | `Track_D_Det_Role10_E4` | 84 / 100 | 42.86% | 1.094 | `+4.31R` | 20.76R | — |
| `PROD_FORWARD_50_15R` | `Track_A_Frozen_S1` | 259 / 364 | 41.31% | 1.273 | `+30.40R` | 13.97R | 1.43 |
| `PROD_FORWARD_50_15R` | `Track_B_Det_R5` | 118 / 173 | 45.76% | 1.423 | `+22.84R` | 9.25R | — |
| `PROD_FORWARD_50_15R` | `Track_C_R5_E4` | 140 / 171 | 42.86% | 1.187 | `+12.40R` | 13.57R | — |
| `PROD_FORWARD_50_15R` | `Track_D_Det_Role10_E4` | 85 / 101 | 44.71% | 1.286 | `+10.51R` | 9.13R | — |
| `PARTIAL_BE_V4` | `Track_A_Frozen_S1` | 262 / 371 | 53.82% | 1.333 | `+33.78R` | 11.19R | — |
| `PARTIAL_BE_V4` | `Track_B_Det_R5` | 119 / 174 | 50.42% | 1.251 | `+13.10R` | 15.40R | — |
| `PARTIAL_BE_V4` | `Track_C_R5_E4` | 140 / 171 | 50.71% | 1.191 | `+11.44R` | 14.53R | — |
| `PARTIAL_BE_V4` | `Track_D_Det_Role10_E4` | 85 / 101 | 55.29% | 1.483 | `+15.19R` | 5.24R | — |

### Chronological Walk-Forward & Prospective Splits (`PROD_FORWARD_50_15R`)

| Track | `IS_TRAIN` | `OOS_WALK_1` | `OOS_WALK_2` | `FROZEN_UNSEEN` | `PROSPECTIVE_BIQUOTE` |
| --- | --- | --- | --- | --- | --- |
| `Track_A_Frozen_S1` | N=155, PF=1.075 (`+5.25R`) | N=143, PF=1.115 (`+7.49R`) | N=98, PF=1.399 (`+15.96R`) | N=18, PF=2.131 (`+6.95R`) | N=2, WR=100% (`+2.85R`) |
| `Track_B_Det_R5` | `+2.58R` | PF=0.947 (`-2.05R`) | `+19.03R` | `+5.85R` | N=0 |
| `Track_C_R5_E4` | `+9.33R` | PF=0.796 (`-9.69R`) | `+16.23R` | `+5.86R` | N=0 |
| `Track_D_Det_Role10_E4` | `+10.17R` | PF=0.7 (`-8.11R`) | `+11.74R` | `+6.88R` | N=0 |

`Track_A_Frozen_S1` is the **only** track profitable across all five chronological splits.

### 4-Factor Isolated Ablation (`ai_lab/final_results/ablation_summary.json`)
1. **Entry (`S1 + R5 + PROD_FORWARD_50_15R`, `POOLED_OOS`)**: `E1_EXISTING_LIMIT` (`+22.84R`, PF `1.423`) outperformed `E4` (`+12.40R`), `E2` (`+11.61R`), `E5` (`+11.42R`), `E3` (`+8.87R`), and `E6` (`+8.47R`).
2. **Exit / SL Management (`S1 + R5 + E4`, `POOLED_OOS`)**: `SINGLE_TP2` (`-0.45R`, PF `0.995`) vs `PROD_FORWARD_50_15R` (`+12.40R`, PF `1.187`) vs `PARTIAL_BE_V4` (`+11.44R`, PF `1.191`). Prior apparent superiority of Track C/D came from exit management and overlapping positions rather than `E4` entry optimization.
3. **Deterministic Filters (`S1 + E4 + PROD_FORWARD_50_15R`, `POOLED_OOS`)**: `UNFILTERED` (`+19.27R`, PF `1.151`, DD `22.30R`) vs `R5` (`+12.40R`, PF `1.187`, DD `13.57R`) vs `ROLE10` (`+10.51R`, PF `1.286`, DD `9.13R`). Filters cut drawdown but produced negative `OOS_WALK_1` expectancy and rejected recent Biquote winners.
4. **Live Ollama `qwen2.5:1.5b` (`FROZEN_UNSEEN + PROSPECTIVE_BIQUOTE`, N=20)**: 100% schema/math fidelity, avg `7356.6ms` latency, vetoed `20/20` signals (12 winners and 7 SL losers -> `0` trades, `+0.00R` vs Base `+8.14R`, Det R5 `+3.89R`, Det Role10 `+4.91R`).

### Timing & Missed-Moves Diagnostics (`ai_lab/final_results/missed_moves_and_timing_audit.csv`)
- `Track_A_Frozen_S1` (OOS): premature SL = 5, late/extended = 110, expired = 102 (`missed_winners = 55`), missed major moves = 1611 (834 off-hours, 327 counter-H4, 220 low RVOL, 230 no trigger).
- `Track_C_R5_E4` (OOS): premature SL = 1, late/extended = 27, expired = 31 (`missed_winners = 18`), missed major moves = 1894.

### 8–12 Signals/Day Feasibility (`ai_lab/final_results/frequency_feasibility_summary.json`)
Under strictly 1-position parity and in-sample-only family qualification (only `F01_FROZEN_V41_S1` and `F10_INTRADAY_TREND_TRANSITION` qualified on `IS_TRAIN`), enabling **all 10 candidate families** (`T4_ALL_10_FAMILIES_1POS`) reached only **`2.80` raw signals/day** (`2.34` filled/day) OOS with **PF `0.974`**, **Net `-8.09R`**, and **Max DD `30.41R`**. Verdict: **`safely_achievable_under_1pos_and_unweakened_risk: false`**.

---

## 4. Live Forward Testing & Synchronization

- **Timestamp Synchronization (`ai_lab/final_results/timestamp_sync_audit.json`)**:
  - Live tick (`BIQUOTE_STREAMING`): `2026-12-04T21:57:39Z`, `bid=3795.01`, `ask=3795.15`, `spread=0.14`, `market_state: closed`, `real_money_execution_disabled: true`, `production_config: SCALPER_ONLY`.
  - `smc_chart_5m` (300 bars) and `heatmap_5m` (120 bars) both end at `2026-12-04T21:50:00+00:00` (`chart_vs_heatmap_bar_delta_sec: 0`, `monotonic_strictly_increasing: true`, `no_future_bars: true`, `sync_ok: true`).
- **5-Cycle Live Biquote Shadow Run (`python ai_lab\continuous_shadow_service.py 5`)**:
  - Exited `0` and wrote `20` logged decision rows (4 tracks x 5 cycles) to `ai_lab/final_results/live_signal_decisions.csv`.
  - Every cycle recorded `REJECTED` with exact reason `DATA_QUALITY_BLOCK:BIQUOTE_MARKET_CLOSED` (`marketState=closed`, `quote_age=8144.7s`).
  - Live `closed_trades = 0` -> strictly classified `INSUFFICIENT_LIVE_SAMPLE`.

---

## 5. Automated Test Results & Release Qualification

### Automated Test Runs (Executed After Final Code Edits)
- `gold-fix/tests/test_dashboard_isolation.js`: **PASSED** (`PASS: grid rows, independent chart rendering, duplicate refresh, failure status, wall label separation`).
- `gold-fix` `pytest -q --tb=short`: **`228 passed, 2 skipped`** in `53.19s`.
  - Exact skip reasons verified via `pytest -q -rs test_biquote.py`:
    - `test_biquote.py:497` (`Live Biquote external API tests require RUN_LIVE_BIQUOTE_TESTS=1`)
    - `test_biquote.py:521` (`Live Biquote external API tests require RUN_LIVE_BIQUOTE_TESTS=1`)
- `ai_lab` `pytest -q --tb=short` (includes `test_backtest_live_parity.py` & live Ollama integration): **`20 passed`** in `80.54s`.

### Release Qualification Decision
Keep frozen **`v4.1` (`SCALPER_ONLY`)** (`gold-fix/agent_scalper.py`, `gold-fix/production_policy.py`, `gold-fix/gold_coordinator.py`, `gold-fix/gold_config.py`, `gold-fix/config.yaml`) unchanged as the production baseline with real-money execution disabled (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`, `signals_only_mode: true`). None of the experimental tracks (`Track B`, `Track C`, `Track D`, or multi-family `8-12/day`) met multi-split qualification to replace it.

### Key Deliverables & CSVs
- `Gold-Desk-Independent-UI-Audit-Patch-Validated.zip` (clean release archive excluding `.env` secrets)
- `ai_lab/final_results/track_a_parity_trades.csv`
- `ai_lab/final_results/track_b_parity_trades.csv`
- `ai_lab/final_results/track_c_parity_trades.csv`
- `ai_lab/final_results/track_d_det_parity_trades.csv`
- `ai_lab/final_results/track_d_ai_live_decisions.csv`
- `ai_lab/final_results/missed_moves_and_timing_audit.csv`
- `ai_lab/final_results/live_signal_decisions.csv`
- `ai_lab/final_results/parity_validation_summary.json`
- `ai_lab/final_results/ablation_summary.json`
- `ai_lab/final_results/frequency_feasibility_summary.json`

### Remaining Failures, Skips & Limitations
1. **Live market closed (0 live closed trades)**: Prospective forward run occurred on weekend (`market_state: closed`, `2026-12-04T21:57:39Z`), so live closed-trade accuracy remains unverified (`INSUFFICIENT_LIVE_SAMPLE`). Must collect `>= 30` closed live Biquote paper trades during active trading sessions before claiming live accuracy.
2. **Third-party TradingView widget console errors (2)**: External `tradingview-widget.com` iframe emits `Permissions policy violation: unload`; cannot be eliminated without removing or replacing the embedded widget.
3. **Live Ollama (`qwen2.5:1.5b`) over-veto & latency**: Vetoed `20/20` unseen/prospective signals (`+0.00R`) at `~7.36s` average per call; unsuitable as a live execution gate in current form.
4. **8–12 signals/day target infeasible safely**: Strict 1-position chronological simulation yields at most `2.80` raw signals/day across all 10 tested families at negative expectancy (`-8.09R`, PF `0.974`).
5. **External live Biquote pytest cases skipped (2)**: `test_biquote.py:497` and `test_biquote.py:521` are gated by `RUN_LIVE_BIQUOTE_TESTS=1` (live endpoints were separately exercised directly via `BiquoteSource`, `verify_live_sync_and_replay.py`, and `continuous_shadow_service.py`).
6. **COMEX L2 order book unavailable**: Heatmap liquidity walls remain derived from Biquote/synthetic candle/volume structure rather than exchange-level L2 DOM without a licensed COMEX data feed.
