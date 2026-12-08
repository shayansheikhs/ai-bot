# Signal Accuracy & Profitability Improvement Report (6-Track Comparison)

**Script:** [`ai_lab/final_6track_and_frequency_study.py`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_6track_and_frequency_study.py)  
**Comparison Summary JSON:** [`ai_lab/final_results/six_track_comparison.json`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/six_track_comparison.json)  
**Trade-Level CSV Exports:** [`track_a_frozen_v41_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_a_frozen_v41_trades.csv), [`track_b_improved_det_r5_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_b_improved_det_r5_trades.csv), [`track_c_improved_entry_e4_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_c_improved_entry_e4_trades.csv), [`track_d_ai_assisted_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_d_ai_assisted_trades.csv), [`track_e_extra_sleeve_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_e_extra_sleeve_trades.csv), [`track_f_multi_portfolio_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/track_f_multi_portfolio_trades.csv)

---

## 1. Master 6-Track Performance Comparison (`IS_TRAIN` vs `POOLED_OOS` vs `FROZEN_UNSEEN`)

All tracks used identical causal M5 data, `SL-before-TP` collision priority, NO SL widening, and single friction deduction (`$0.67/oz` active, `$0.97/oz` Asian):

| Track | Strategy & Management | IS N / WR / PF / Net R | Pooled OOS N / WR (95% CI) | OOS SL% / PF / Net R | OOS Exp (95% CI) / MaxDD / ConsecL | Unseen (`N`, WR, PF) | MC 95% DD / `2.0x` Cost PF |
|---|---|---:|---:|---:|---:|---:|---:|
| **Track A** | Frozen `v4.1` (`S1 + E1 + SINGLE 2.5R`) | 222 / 44.14% / 1.270 / +31.45R | 402 / **35.82%** *(31.3–40.6)* | 58.21% / **0.904** / **-24.20R** | -0.0602 *(-0.19, +0.07)* / **50.09R** / 11 | 28 / 46.4% / 1.686 | **78.08R** / 0.845 *(neg)* |
| **Track B** | Deterministic `R5 + E1 + PARTIAL_BE` | 86 / 59.30% / 1.368 / +12.11R | 136 / **54.41%** *(46.0–62.6)* | 44.85% / **1.314** / **+18.28R** | +0.1344 *(-0.04, +0.32)* / **14.28R** / 5 | 7 / 71.4% / 3.584 | 16.25R / **1.206** |
| **Track C** | `R5 + E4_VOL_RETEST + PARTIAL_BE` | 109 / 57.80% / 1.376 / +15.41R | 159 / **54.09%** *(46.3–61.7)* | **44.03%** / **1.287** / **+18.97R** | +0.1193 *(-0.02, +0.29)* / **11.38R** / 5 | 7 / 71.4% / **3.603** | 16.88R / **1.186** |
| **Track D*** | 10-Role Det Gate + `E4 + PARTIAL_BE` | **62 / 59.68% / 1.572 / +11.87R** | 94 / **56.38%** *(46.3–66.0)* | **40.43%** / **1.542** / **+18.87R** | **+0.2007** *(-0.01, +0.42)* / **6.74R** / **4** | **6 / 83.3% / 7.180** | **11.05R** / **1.425** |
| **Track E** | Extra Sleeve `F05` (`RESEARCH_UNQUALIFIED`) | 118 / 51.69% / 0.990 / -0.53R | 163 / 50.31% *(42.7–57.9)* | 48.47% / 1.109 / +8.56R | +0.0525 *(-0.11, +0.22)* / 11.86R / 6 | 10 / 60.0% / 1.912 | 23.81R / 0.995 |
| **Track F** | Portfolio (`S1_R5_E4 + F05_R5_E4`, conc=1) | 175 / 51.43% / 1.008 / +0.61R | 227 / 51.54% *(45.1–58.0)* | 47.58% / 1.142 / +14.68R | +0.0647 *(-0.08, +0.20)* / 15.72R / 7 | 13 / 53.9% / 1.516 | 25.18R / 1.037 |

*\*Track D Distinction:* The full historical `Track D` (`PF=1.542, MaxDD=6.74R, prob_neg_end=2.9%`) reflects the **10-role deterministic validator**. When live `qwen2.5:1.5b` LLM gating was tested separately on `FROZEN_UNSEEN` (`N=31`), it vetoed all 31 candidates (`0.00R`, `-5.41R` vs deterministic `Track C`), proving the edge comes strictly from deterministic rules rather than autonomous LLM judgment.

---

## 2. Walk-Forward Consistency (`OOS_WALK_1` vs `OOS_WALK_2` vs `FROZEN_UNSEEN`)

| Track | `IS_TRAIN` PF / R | `OOS_WALK_1` (`2026-02..08`) N / WR / PF / R | `OOS_WALK_2` (`2026-08..11`) N / WR / PF / R | `FROZEN_UNSEEN` (`2026-11-16..12-01`) N / WR / PF / R | `PROSPECTIVE_BIQUOTE` |
|---|---:|---:|---:|---:|---:|
| **Track A (Frozen)** | 1.270 / +31.45R | 229 / 34.93% / 0.868 / -19.12R | 145 / 35.17% / 0.840 / -14.87R | 28 / 46.43% / 1.686 / +9.78R | 4 / 75% / 4.73 / +3.87R |
| **Track B (`R5+E1`)** | 1.368 / +12.11R | 79 / 45.57% / 0.898 / -4.09R | 50 / **66.00% / 2.076 / +16.99R** | 7 / 71.43% / 3.584 / +5.39R | `0` setups |
| **Track C (`R5+E4`)** | 1.376 / +15.41R | 93 / 45.16% / 0.874 / -5.90R | 59 / **66.10% / 2.139 / +19.46R** | 7 / 71.43% / **3.603** / +5.41R | `0` setups |
| **Track D (10-Role)** | **1.572 / +11.87R** | 54 / 46.30% / 0.921 / -1.99R | 34 / **67.65% / 2.663 / +14.41R** | 6 / **83.33% / 7.180 / +6.45R** | `0` setups |

---

## 3. Robustness Stress Tests (Cost Stress, Monte Carlo, `±15%` Sensitivity, Session & Regime)

### A. Transaction Cost Stress (`POOLED_OOS`)
| Track | `1.0x` (`$0.67` active) PF / Net R | `1.5x` (`$1.01`) PF / Net R | `2.0x` (`$1.34`) PF / Net R | Survival Verdict |
|---|---:|---:|---:|---|
| **Track A (Frozen)** | 0.904 / -24.20R | 0.874 / -- | 0.845 / -- | **Fails at 1.0x** |
| **Track B (`R5+E1`)** | 1.314 / +18.28R | 1.259 / -- | **1.206** / -- | **Passes 2.0x** |
| **Track C (`R5+E4`)** | 1.287 / +18.97R | 1.236 / -- | **1.186** / -- | **Passes 2.0x** |
| **Track D (10-Role)** | **1.542 / +18.87R** | **1.482** / -- | **1.425** / -- | **Passes 2.0x strongly** |

### B. `1,000`-Path Monte Carlo Drawdown & Parameter Sensitivity (`Track C ±15%`)
- **Monte Carlo OOS MaxDD (50th / 95th / 99th pct | Prob Negative End):**
  - `Track A (Frozen)`: `43.68R / 78.08R / 101.52R` | **`80.0%` probability of negative ending equity**
  - `Track B (`R5+E1`)`: `8.20R / 16.25R / 20.78R` | `7.6%`
  - `Track C (`R5+E4`)`: `8.86R / 16.88R / 22.13R` | `7.8%`
  - `Track D (10-Role)`: **`5.81R / 11.05R / 15.27R`** | **`2.9%`**
- **Parameter Sensitivity (`Track C ±15%` threshold sweep):**
  - `tighter (-15%)`: IS `N=88, WR=61.36%, PF=1.590, +17.86R` -> OOS `N=117, WR=56.41%, PF=1.513, +24.01R`
  - `baseline (0%)`: IS `N=109, WR=57.80%, PF=1.376, +15.41R` -> OOS `N=159, WR=54.09%, PF=1.287, +18.97R`
  - `looser (+15%)`: IS `N=124, WR=57.26%, PF=1.385, +17.91R` -> OOS `N=197, WR=54.31%, PF=1.239, +19.50R`
  - All neighboring parameter sets remain consistently positive across both `IS` and `OOS` (no narrow overfit spike).

### C. Session & Volatility Regime Stability (`POOLED_OOS`)
- **Track C by Session:** `OVERLAP` (`N=97, WR=56.70%, PF=1.480, +17.73R`), `LONDON` (`N=55, WR=50.91%, PF=1.111, +2.80R`), `NY_LATE` (`N=7, WR=42.86%, PF=0.619, -1.56R`).
- **Track D by Session:** `OVERLAP` (`N=61, WR=62.30%, PF=2.025, +19.68R`), `LONDON` (`N=31, WR=48.39%, PF=1.091, +1.23R`), `NY_LATE` (`N=2, 0%, -2.04R`).
- **Track C by Regime:** `TREND` (`N=83, WR=53.01%, PF=1.358, +12.31R`), `CHOP` (`N=32, WR=62.50%, PF=1.672, +8.05R`), `RANGE` (`N=44, WR=50.00%, PF=0.930, -1.39R`).
- **Track D by Regime:** `CHOP` (`N=10, WR=80.0%, PF=5.425, +6.89R`), `RANGE` (`N=22, WR=59.09%, PF=1.499, +4.14R`), `TREND` (`N=62, WR=51.61%, PF=1.314, +7.83R`).

---

## 3. Honest Assessment Against Original Targets (`65–80% WR` / `PF > 1.5`)
- **What IS independently verified:** Pooled OOS win rate improved from **`35.82%` (Track A frozen) -> `54.09%` (`Track C`) -> `56.38%` (`Track D` 10-role)**, `PF` improved from **`0.904 -> 1.287 -> 1.542`**, Net R swung from **`-24.20R -> +18.97R`**, and MaxDD dropped by **`77%–86.5%` (`50.09R -> 11.38R / 6.74R`)** — all while preserving fixed stops.
- **Honesty Check on `65–80% WR`:** A sustained **`65–80%` WR across all market conditions (`~400+` OOS trades)** is NOT achieved without shrinking sample size (`OVERLAP` reached `62.3%`, tight `-15%` filter reached `56.41%`, `FROZEN_UNSEEN` reached `71.4%–83.3%` on `N=6–7` trades). Claiming `65–80%` permanently across every session would overstate the true Wilson 95% confidence interval (`[46.3%, 66.0%]`).
