# Multi-Track Comparative Live Paper Performance (`Tracks A–F`) & Archive Continuity Report

**Generated (UTC):** `2026-12-04T21:16:10Z`  
**Continuous Service Snapshot (`cycles = 14`, `verified_active_market_min = 3.11 min`):** [continuous_shadow_comparison.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/continuous_shadow_comparison.json)  
**7-TF Data Audit:** [data_archive_auditor.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/data_archive_auditor.py) | [data_archive_audit.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/data_archive_audit.json)

---

## 1. Live 6-Track (`A–F`) Comparative Paper Execution Under Identical Market & Risk Rules

All six tracks share `BiquoteSource(enable_stream=True)`, identical Bid/Ask fill prices (`$0.14` spread observed), `$0.37` extra slippage+commission friction (no spread double-counting), `cooldown = 600s`, and immutable setup/entry/exit snapshots via [ShadowPaperEngine](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/paper_execution_engine.py):

| Track | Strategy Scope | Live Signals / Filled / Closed | Profit Factor Label | Net R / Max DD R | Wilson 95% WR CI | Live Status |
|---|---|---:|---|---|---:|---|
| **`A_FROZEN_BASELINE`** | Frozen `v4.1` `S1_M5_DISP_ACTIVE` | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |
| **`B_DET_CORRECTED`** | `S1` + corrected det filters (`NO_LLM`) | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |
| **`C_LLM_ADVISORY`** | `B` + cached `qwen2.5:1.5b` advisory | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |
| **`D_AUTONOMOUS_SHADOW`** | `B` + 11-dim adversarial cross-check | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |
| **`E_V2_STRUCTURAL_RESEARCH`** | `V2_M5_DISP_CONT_STRUCTURAL` (`07–17 UTC`) | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |
| **`F_QUALIFIED_PORTFOLIO`** | `S1 + V2` combined (`max_open = 2`) | `0 / 0 / 0` | `UNDEFINED_INSUFFICIENT_DATA` | `0.00R / 0.00R` | `null` | `insufficient_live_sample = True` |

- **Companion 24h Baseline Forward Run (`fwd_20261204_202054_8c11c0`):** `Status = RUNNING`, `wall_clock_elapsed_min = 54.30 min`, `market_active_duration_min = 54.33 min`, `verified_observation_duration_min = 54.33 min`, `209` scans (`0 BUY / 0 SELL / 209 WAIT`).
- **Strict Non-Fabrication Statement:** Because `0` live trades have closed across `Tracks A–F` (`N < 30` minimum), no live win rate, profit factor, or AI superiority claim is made. These daemons remain running continuously to populate `24h`, `48h`, `7d`, and `30–90d` verified active-market samples.

---

## 2. Permanent 7-Timeframe Biquote Archive Continuity & Integrity Audit

Verified via [data_archive_auditor.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/data_archive_auditor.py) (`provider = "biquote"`, `symbol = "XAUUSD"`, `instrument_substituted = False`, `fabricated_candles = False`):

| Timeframe | Closed Bars | Oldest Closed (UTC) | Newest Closed (UTC) | Span (h) | Avg Range | Duplicate / Bad OHLC | Expected Closures | Unexpected Gaps |
|---|---:|---|---|---:|---:|---:|---:|---:|
| **`M1`** | `952` | `2026-12-03T17:33:00Z` | `2026-12-04T20:56:00Z` | `27.38h` | `$2.639` | `0 / 0` | `1` | `1` (`630` bars missing during 15h host suspend `00:36Z..11:07Z`) |
| **`M5`** | `544` | `2026-12-02T21:35:00Z` | `2026-12-04T20:50:00Z` | `47.25h` | `$6.329` | `0 / 0` | `2` | **`0`** |
| **`M15`** | `277` | `2026-12-01T20:30:00Z` | `2026-12-04T20:30:00Z` | `72.00h` | `$10.048` | `0 / 0` | `3` | **`0`** |
| **`M30`** | `234` | `2026-11-27T16:30:00Z` | `2026-12-04T20:00:00Z` | `171.50h` | `$14.309` | `0 / 0` | `5` | **`0`** |
| **`H1`** | `189` | `2026-11-24T09:00:00Z` | `2026-12-04T19:00:00Z` | `250.00h` | `$20.930` | `0 / 0` | `7` | `2` (`2` & `3` bars on Nov 25–26) |
| **`H4`** | `186` | `2026-10-23T16:00:00Z` | `2026-12-04T16:00:00Z` | `1,008.00h` | `$37.074` | `0 / 0` | `6` | **`0`** |
| **`D1`** | `500` | `2025-04-27T00:00:00Z` | `2026-12-03T00:00:00Z` | `14,040.00h` | `$82.266` | `0 / 0` | `80` | `3` (`2`-bar holiday/vendor gaps) |

- **Live Tick Archival Active:** Upgraded `continuous_shadow_service.py` now appends every observed live Bid/Ask tick (`time_utc`, `bid`, `ask`, `spread`, `age_sec`, `dq_ok`) to [biquote_ticks.jsonl](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/biquote_ticks.jsonl).
- **Honest Warmup Gaps Remaining:** `H4 = 186` (`14` bars remaining for EMA200), `M1 = 952` (`multi_month_feasible = False` until `>= 20,000` archived M1 bars accumulate). Zero candles were ever fabricated to backfill gaps.
