# AI vs Deterministic Quantitative Ablation & Self-Improvement Report

**Generated (UTC):** `2026-12-04T17:38:17Z`  
**Isolated Workspace:** `ai_lab/` (`gold-fix/` frozen `v4.1` `SCALPER_ONLY` baseline completely untouched; `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`)  
**Primary Artifacts:**
- [ai_vs_deterministic_study.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/ai_vs_deterministic_study.py)
- [ai_vs_deterministic.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/ai_vs_deterministic.json)
- [self_improvement_pipeline.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/self_improvement_pipeline.py)
- [self_improvement_workflow.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/self_improvement_workflow.json)

---

## 1. Executive Verdict

1. **No Unproven AI Alpha Claim:** Across the `14`-day **strictly non-overlapping unseen holdout** (`2026-11-16..2026-12-01`), live local Ollama (`qwen2.5:1.5b`, `18` sequential live evaluations on all qualified candidates) produced **`0.0000R` incremental PnL delta** over the corrected deterministic baseline (`C - B = 0.0000R`, `D - B = 0.0000R`, `cautions_triggered = 0`, `contradictions_caught = 0`).
2. **Deterministic Filter Attribution Separates Bugfixes from AI:** The gain from recovering Phase 2's erroneous hard `adx_1h < 18.0` veto (`B0_PHASE2_NAIVE_ADX_VETO -> B_DET_CORRECTED_NO_LLM`) is **100% deterministic**:
   - `IS_TRAIN` (`241d`): **`+16.2139R`** (`+36` trades, PF `1.143 -> 1.301`)
   - `OOS_WALK_1` (`150d`): **`-5.6680R`** (`+23` trades, PF `0.995 -> 0.937`)
   - `OOS_WALK_2` (`90d`): **`-3.8877R`** (`+22` trades, PF `1.391 -> 1.219`)
   - `STRICTLY_UNSEEN_HOLDOUT` (`14d`): **`+2.3845R`** (`+3` trades, PF `2.010 -> 2.267`, DD `2.4562R -> 1.6219R`)
   - Crucially, `B_DET_CORRECTED_NO_LLM` matches `A_FROZEN_BASELINE` identically (`100%` overlap on all 4 windows) because `S1_M5_DISP_ACTIVE` natively respects `risk >= $1.50`, `cost/risk <= 0.35`, and `rvol15 >= 1.0`. Thus AI cannot claim credit for removing Phase 2's naive ADX veto.
3. **Production Decision:** `KEEP_V4_1_FROZEN_IN_PROD_CONTINUE_DATA_COLLECTION`. Small local CPU LLM reasoning adds asynchronous monitoring, adversarial auditability, and structured research orchestration, **not** proven real-time filtering alpha.

---

## 2. Dataset Overlap Audit (Non-Overlapping Chronological Split)

Inspection of the historical archives in `gold-fix/data/` established:
- `xauusd-m5-bid-2025-05-01-2026-11-16.csv` spans `2025-05-01 .. 2026-11-15`.
- `xauusd-m5-recent-40d.csv` spans `2026-08-02 .. 2026-12-01` — meaning rows `<= 2026-11-15` overlap the 18M dataset and **cannot** be treated as out-of-sample.

All evaluations therefore enforce **four strictly non-overlapping chronological windows** with **Bid/Ask-correct friction** (`$0.30` London/NY spread or `$0.60` Asian spread baked once + `$0.37` slippage/commission, **zero spread double-counting**, M5 dual-hit bars conservatively resolved to `SL_HIT`):

| Window | Source CSV | Date Range (UTC) | Active Days | Live Ollama Run? | Overlap With Prior Windows |
|---|---|---|---:|---|---|
| `IS_TRAIN` | 18M CSV | `2025-05-01 .. 2026-02-05` | `241` | Deterministic proxy (`0` calls) | `0%` |
| `OOS_WALK_1` | 18M CSV | `2026-02-06 .. 2026-08-01` | `150` | Deterministic proxy (`0` calls) | `0%` |
| `OOS_WALK_2` | 18M CSV | `2026-08-02 .. 2026-11-15` | `90` | Deterministic proxy (`0` calls) | `0%` |
| `STRICTLY_UNSEEN_HOLDOUT` | Recent-40D CSV (`>= 2026-11-16`) | `2026-11-16 .. 2026-12-01` | `14` | **Yes (`18` live `qwen2.5:1.5b` calls)** | **`0%`** |

---

## 3. Five-Track Quantitative Ablation Results

### Track Definitions
- **`A_FROZEN_BASELINE`:** Unmodified frozen `v4.1` `S1_M5_DISP_ACTIVE` (`detect_s1_m5_disp_candidate`).
- **`B0_PHASE2_NAIVE_ADX_VETO`:** Phase 2 erroneous deterministic filter enforcing hard `adx_1h >= 18.0` veto on top of `B`.
- **`B_DET_CORRECTED_NO_LLM`:** Corrected deterministic rules (`risk >= $1.50`, `cost/risk <= 0.35`, `rvol15 >= 1.0`, ADX advisory-only, **zero LLM calls**).
- **`C_DET_PLUS_LLM_ADVISORY`:** Track B + live local `qwen2.5:1.5b` 11-dimension adversarial critique on `STRICTLY_UNSEEN_HOLDOUT` (`avoid` / `do not take` / `high risk` triggers advisory block).
- **`D_FULL_AUTONOMOUS_SHADOW`:** Track B + full 11-dimension `adversarial_analyzer.py` + live `qwen2.5:1.5b` + deterministic cross-checker (`verify_ai_claim_against_facts`) gating via verified mandatory safety rules.

### 3.1 `IS_TRAIN` (`2025-05-01 .. 2026-02-05`, `241` Active Days)

| Track | N | Win Rate | SL Hit Rate | PF (Label) | Expectancy | Net R | Max DD R | Max Loss Streak | Total Cost | Avg Exp (min) | Sig/Day |
|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| `A_FROZEN_BASELINE` | 177 | 44.07% | 44.63% | `1.301` (`FINITE`) | `+0.1521R` | `+26.9268R` | `13.7871R` | 7 | `$118.59` (`8.8702R`) | 321.19 | 0.73 |
| `B0_PHASE2_NAIVE_ADX_VETO` | 141 | 41.13% | 47.52% | `1.143` (`FINITE`) | `+0.0760R` | `+10.7129R` | `11.1294R` | 7 | `$94.47` (`6.8331R`) | 299.72 | 0.59 |
| `B_DET_CORRECTED_NO_LLM` | 177 | 44.07% | 44.63% | `1.301` (`FINITE`) | `+0.1521R` | `+26.9268R` | `13.7871R` | 7 | `$118.59` (`8.8702R`) | 321.19 | 0.73 |
| `C_DET_PLUS_LLM_ADVISORY` | 177 | 44.07% | 44.63% | `1.301` (`FINITE`) | `+0.1521R` | `+26.9268R` | `13.7871R` | 7 | `$118.59` (`8.8702R`) | 321.19 | 0.73 |
| `D_FULL_AUTONOMOUS_SHADOW` | 177 | 44.07% | 44.63% | `1.301` (`FINITE`) | `+0.1521R` | `+26.9268R` | `13.7871R` | 7 | `$118.59` (`8.8702R`) | 321.19 | 0.73 |

### 3.2 `OOS_WALK_1` (`2026-02-06 .. 2026-08-01`, `150` Active Days — Regime Shift Window)

| Track | N | Win Rate | SL Hit Rate | PF (Label) | Expectancy | Net R | Max DD R | Max Loss Streak | Total Cost | Avg Exp (min) | Sig/Day |
|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| `A_FROZEN_BASELINE` | 159 | 34.59% | 56.60% | `0.937` (`FINITE`) | `-0.0383R` | `-6.0942R` | `18.3757R` | 9 | `$106.53` (`5.6503R`) | 242.74 | 1.06 |
| `B0_PHASE2_NAIVE_ADX_VETO` | 136 | 34.56% | 56.62% | `0.995` (`FINITE`) | `-0.0031R` | `-0.4262R` | `13.1090R` | 7 | `$91.12` (`4.8427R`) | 243.27 | 0.91 |
| `B_DET_CORRECTED_NO_LLM` | 159 | 34.59% | 56.60% | `0.937` (`FINITE`) | `-0.0383R` | `-6.0942R` | `18.3757R` | 9 | `$106.53` (`5.6503R`) | 242.74 | 1.06 |
| `C_DET_PLUS_LLM_ADVISORY` | 159 | 34.59% | 56.60% | `0.937` (`FINITE`) | `-0.0383R` | `-6.0942R` | `18.3757R` | 9 | `$106.53` (`5.6503R`) | 242.74 | 1.06 |
| `D_FULL_AUTONOMOUS_SHADOW` | 159 | 34.59% | 56.60% | `0.937` (`FINITE`) | `-0.0383R` | `-6.0942R` | `18.3757R` | 9 | `$106.53` (`5.6503R`) | 242.74 | 1.06 |

### 3.3 `OOS_WALK_2` (`2026-08-02 .. 2026-11-15`, `90` Active Days)

| Track | N | Win Rate | SL Hit Rate | PF (Label) | Expectancy | Net R | Max DD R | Max Loss Streak | Total Cost | Avg Exp (min) | Sig/Day |
|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| `A_FROZEN_BASELINE` | 104 | 44.23% | 49.04% | `1.219` (`FINITE`) | `+0.1178R` | `+12.2522R` | `9.1699R` | 6 | `$69.68` (`4.6584R`) | 220.43 | 1.16 |
| `B0_PHASE2_NAIVE_ADX_VETO` | 82 | 47.56% | 45.12% | `1.391` (`FINITE`) | `+0.1968R` | `+16.1399R` | `9.6535R` | 5 | `$54.94` (`3.6690R`) | 220.73 | 0.91 |
| `B_DET_CORRECTED_NO_LLM` | 104 | 44.23% | 49.04% | `1.219` (`FINITE`) | `+0.1178R` | `+12.2522R` | `9.1699R` | 6 | `$69.68` (`4.6584R`) | 220.43 | 1.16 |
| `C_DET_PLUS_LLM_ADVISORY` | 104 | 44.23% | 49.04% | `1.219` (`FINITE`) | `+0.1178R` | `+12.2522R` | `9.1699R` | 6 | `$69.68` (`4.6584R`) | 220.43 | 1.16 |
| `D_FULL_AUTONOMOUS_SHADOW` | 104 | 44.23% | 49.04% | `1.219` (`FINITE`) | `+0.1178R` | `+12.2522R` | `9.1699R` | 6 | `$69.68` (`4.6584R`) | 220.43 | 1.16 |

### 3.4 `STRICTLY_UNSEEN_HOLDOUT` (`2026-11-16 .. 2026-12-01`, `14` Active Days — Live Ollama Evaluated)

| Track | N | Win Rate | SL Hit Rate | PF (Label) | Expectancy | Net R | Max DD R | Max Loss Streak | Total Cost | Avg Exp (min) | Sig/Day |
|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|
| `A_FROZEN_BASELINE` | 18 | 55.56% | 33.33% | `2.267` (`FINITE`) | `+0.4892R` | `+8.8059R` | `1.6219R` | 2 | `$12.06` (`0.6820R`) | 206.94 | 1.29 |
| `B0_PHASE2_NAIVE_ADX_VETO` | 15 | 53.33% | 40.00% | `2.010` (`FINITE`) | `+0.4281R` | `+6.4214R` | `2.4562R` | 2 | `$10.05` (`0.5595R`) | 189.00 | 1.07 |
| `B_DET_CORRECTED_NO_LLM` | 18 | 55.56% | 33.33% | `2.267` (`FINITE`) | `+0.4892R` | `+8.8059R` | `1.6219R` | 2 | `$12.06` (`0.6820R`) | 206.94 | 1.29 |
| `C_DET_PLUS_LLM_ADVISORY` | 18 | 55.56% | 33.33% | `2.267` (`FINITE`) | `+0.4892R` | `+8.8059R` | `1.6219R` | 2 | `$12.06` (`0.6820R`) | 206.94 | 1.29 |
| `D_FULL_AUTONOMOUS_SHADOW` | 18 | 55.56% | 33.33% | `2.267` (`FINITE`) | `+0.4892R` | `+8.8059R` | `1.6219R` | 2 | `$12.06` (`0.6820R`) | 206.94 | 1.29 |

- **Live Ollama (`qwen2.5:1.5b`) Stats on `STRICTLY_UNSEEN_HOLDOUT`:** `calls = 18`, `cautions_triggered = 0`, `contradictions_caught = 0`, incremental Net R (`C - B` and `D - B`) = **`+0.0000R`**.
- **Sample-Size Caution:** `18` trades across `14` days is encouraging (`PF 2.267`, `+8.8059R`), **not** sufficient standalone statistical power (`< 30` closed trades), and `OOS_WALK_1` shows `S1_M5_DISP_ACTIVE` had a negative `150d` regime (`PF 0.937`, `-6.0942R`). Moreover, `B0_PHASE2_NAIVE_ADX_VETO` accidentally outperformed on `OOS_WALK_1` and `OOS_WALK_2` while underperforming sharply on `IS_TRAIN` (`+10.71R` vs `+26.93R`) and `STRICTLY_UNSEEN_HOLDOUT` (`+6.42R` vs `+8.81R`), confirming single-threshold ADX filtering is unstable across regimes.

---

## 4. End-to-End Autonomous 7-Stage Self-Improvement Workflow (`workflow_id = 1`)

Executed cleanly via [self_improvement_pipeline.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/self_improvement_pipeline.py) and persisted in `improvement_workflows` inside `ai_lab/ai_memory.db` + [self_improvement_workflow.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/self_improvement_workflow.json):

1. **Detect:** `trigger_code = "REPEATED_LOSS_AND_SIGNAL_FREQUENCY_GAP"`, `forward_run_status = "RUNNING"`, `h4_bars = 185`, `sl_investigations_in_memory = 11`.
2. **Investigate:** Retrieved `past_incidents_count = 3` (`H4_WARMUP_DEFICIT`, `RVOL_DROUGHT`, `H4_WARMUP_DEFICIT`) and `m1_bars_archived = 749` from durable SQLite memory.
3. **Research:** Pulled walk-forward IS-qualified sleeves (`['S1_M5_DISP_ACTIVE', 'V2_M5_DISP_CONT_STRUCTURAL', 'V3_VOL_ADAPTIVE_ENTRY']`), genuine Biquote M1 depth (`708` archived bars at research snapshot, `23.32h`, avg range `$2.749`, `18.6%` friction share, `multi_month_backtest_feasible = False`), and `UNSEEN_HOLDOUT conc=2` portfolio metrics (`N=36`, `PF 1.829 FINITE`, `Net +14.1951R`, `MaxDD 3.73R`, `2.57 sig/day`).
4. **Hypothesis (`OLLAMA_LIVE`, `qwen2.5:1.5b`, `13.94 tok/s`, `auto_edit_prod = False`):**
   - Exact live LLM output snippet: `"Reducing the number of bars in the M1 timeframe from 749 to 185 will improve the performance of the scalper strategy without..."`
   - **Critical Finding:** The `1.5B` CPU model hallucinated by conflating `H4=185` with `M1=749`! This provides direct empirical justification for **never** allowing unverified LLM text to modify production or bypass deterministic validation.
5. **Experiment (Sandbox-Only):** Executed sandbox pytest validation (`ai_lab/sandbox_patches/test_sandbox_experiment.py` & `test_target_rejection_formatter.py`) -> **`2 passed in 0.10s`** (`sandbox_pytest_passed = True`), testing strictly inside `ai_lab/sandbox_patches/` with zero production file writes.
6. **Independent QA:** Verified `strategy_version = "v4.1"`, `strategy_version_frozen = True`, `production_config = "SCALPER_ONLY"`, `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`, `replay_cache_valid = True`, `sandbox_pytest_passed = True` -> Verdict: **`APPROVED_FOR_HUMAN_REVIEW_ONLY`**.
7. **Recommendation:** **`KEEP_V4_1_FROZEN_IN_PROD_CONTINUE_DATA_COLLECTION`** (`requires_human_approval = True`), listing M1 depth, H4 `< 200` warmup, and `0` live closed forward trades as hard prerequisites before any promotion.
