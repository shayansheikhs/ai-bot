# Strategy Research and Backtest Report

**Script:** [`ai_lab/final_strategy_research.py`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_strategy_research.py)  
**Trade-Level Export:** [`ai_lab/final_results/strategy_research_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/strategy_research_trades.csv)  
**Machine-Readable Summary:** [`ai_lab/final_results/strategy_research_summary.json`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/strategy_research_summary.json)  
**Experiment Registry:** Registered in `ai_lab/logs/experiment_registry.json` & `ai_memory.db::experiment_registry`.

---

## 1. Chronological Dataset Splits & Friction Model

All tests used strictly non-overlapping UTC windows with zero lookahead, conservative `SL-before-TP` intrabar collision ordering, fixed or tighter stops (never widened), and single transaction-cost deduction (`$0.30` active / `$0.60` Asian spread + `$0.37` slippage & commission = **`$0.67/oz` active**, **`$0.97/oz` Asian**):

| Split Name | Date Range (UTC) | Source Archive | Role |
|---|---|---|---|
| `IS_TRAIN` | `2025-05-01` – `2026-02-05` | `xauusd-m5-bid-2025-05-01-2026-11-16.csv` | In-sample rule discovery & screening |
| `OOS_WALK_1` | `2026-02-06` – `2026-08-01` | `xauusd-m5-bid-2025-05-01-2026-11-16.csv` | Out-of-sample walk-forward fold 1 |
| `OOS_WALK_2` | `2026-08-02` – `2026-11-15` | `xauusd-m5-bid-2025-05-01-2026-11-16.csv` | Out-of-sample walk-forward fold 2 |
| `FROZEN_UNSEEN` | `2026-11-16` – `2026-12-01` | `xauusd-m5-recent-40d.csv` (tail `>= 2026-11-16`) | Unseen holdout evaluation |
| `PROSPECTIVE_BIQUOTE` | `2026-12-02` – `2026-12-04` | `gold-fix/data/biquote_archive/xauusd_m5.csv` (+ `h1`) | Live prospective OTC feed check |

---

## 2. Independent Strategy Family Performance (`SINGLE` All-or-Nothing vs `PARTIAL_BE`)

| Family ID | Management Mode | IS N / WR / PF / Net R | OOS1 PF / OOS2 PF / Unseen PF | Pooled OOS N / WR / SL% / PF / Net R / MaxDD | Verdict |
|---|---|---:|---:|---:|---|
| `F01_FROZEN_V41_S1` | `SINGLE (2.5R)` | 222 / 44.14% / **1.27** / **+31.45R** | 0.868 / 0.840 / **1.686** | 402 / 35.82% / 58.21% / 0.904 / -24.20R / 50.09R | `FROZEN_BASELINE` |
| `F01_FROZEN_V41_S1` | `PARTIAL_BE (1.0R+BE)` | 222 / 52.70% / 1.106 / +10.11R | 1.117 / 0.904 / 1.864 | 402 / **51.00%** / **45.77%** / **1.071** / **+12.46R** / **15.43R** | Candidate for SL/Entry Refinement |
| `F02_SMC_ICT_BOS_CHOCH` | `SINGLE (2.0R)` | 157 / 37.58% / 0.953 / -4.67R | 0.754 / 1.025 / 6.416 | 182 / 35.71% / 58.79% / 0.960 / -4.64R / 28.77R | `REJECTED` |
| `F02_SMC_ICT_BOS_CHOCH` | `PARTIAL_BE` | 157 / 48.41% / 0.849 / -12.44R | 0.747 / 1.107 / 4.904 | 182 / 47.25% / 51.10% / 0.978 / -1.89R / 20.28R | `REJECTED` |
| `F03_LIQ_SWEEP_REVERSAL` | `SINGLE` | 22 / 22.73% / 0.495 / -9.32R | 0.248 / 1.409 / 0.000 | 29 / 24.14% / 75.86% / 0.549 / -10.99R / 12.56R | `REJECTED` |
| `F04_FVG_OB_RETEST` | `SINGLE` | 197 / 37.06% / 0.901 / -13.60R | 0.844 / 1.178 / 2.019 | 255 / 37.25% / 61.18% / 1.020 / +3.48R / 26.78R | `REJECTED` |
| `F04_FVG_OB_RETEST` | `PARTIAL_BE` | 197 / 51.27% / 0.869 / -12.21R | 0.992 / 1.126 / 2.016 | 255 / 52.55% / 47.06% / 1.097 / +10.15R / 11.79R | `REJECTED` |
| `F05_M5_MOMENTUM_SCALP` | `SINGLE` | 182 / 39.01% / 1.013 / +1.59R | 1.076 / 0.955 / 2.190 | 242 / 37.19% / 59.50% / **1.078** / **+12.17R** / 21.95R | `MARGINAL` (`OOS2` decay) |
| `F06_BREAKOUT_RETEST` | `PARTIAL_BE` | 85 / 45.88% / 0.836 / -7.35R | **1.639** / **1.249** / **1.836** | 113 / **55.75%** / **44.25%** / **1.447** / **+19.31R** / **8.15R** | `IS_NEGATIVE / OOS_POSITIVE` (regime shift) |
| `F07_LONDON_NY_SESSION` | `SINGLE` | 432 / 32.41% / 0.777 / -71.51R | **1.210** / **1.333** / **1.641** | 423 / 42.55% / 56.50% / **1.279** / **+71.92R** / 16.58R | `IS_NEGATIVE / OOS_POSITIVE` (chop sensitivity) |
| `F08_VOL_ADAPTIVE` | `SINGLE` | 0 / -- / -- / 0.00R | 0.942 / 1.679 / -- | 5 / 40.00% / 60.00% / 1.204 / +0.65R / 2.18R | `REJECTED` (`low_IS_n`) |
| `F09_RANGE_REVERSAL` | `SINGLE` | 33 / 39.39% / 0.786 / -4.83R | 2.167 / 0.817 / 0.000 | 25 / 48.00% / 48.00% / 1.282 / +3.78R / 4.85R | `REJECTED` (`weak_IS_PF`, sample `< 30` OOS) |
| `F10_INTRADAY_TREND_TRANSITION` | `SINGLE` | 74 / 43.24% / **1.224** / +10.48R | 0.751 / 0.609 / -- | 87 / 28.74% / 71.26% / 0.720 / -18.72R / 26.22R | `REJECTED` (`severe OOS decay`) |
| `F11_M1_MICROSTRUCTURE` | Biquote M1 Archive | -- | -- | 31 trades / 45.16% WR / PF 1.006 / +0.092R (`28.33h`, `1,009` bars) | `REJECTED_DATA_AND_COST` |

---

## 3. Root-Cause Explanation for Rejected & Regime-Dependent Strategies

1. **Why Pure `F01_FROZEN_V41_S1 SINGLE (2.5R)` Struggled Out-of-Sample (`-24.20R`, `DD=50.09R`, `WR=35.82%`):**
   - Although strong in `IS_TRAIN` (`PF=1.27, +31.45R`), an all-or-nothing `2.5R` target lets winning `+1.0R..+2.0R` impulses reverse back to a full `-1.0R` stop loss.
   - Simply adding **conservative `PARTIAL_BE` (`1.0R` TP1 on 55% + breakeven protection on remaining 45%, NO SL widening)** flipped `POOLED_OOS` from **`-24.20R` to `+12.46R`**, raised `WR` from **`35.82% -> 51.00%`**, cut `SL` rate from **`58.21% -> 45.77%`**, and reduced `MaxDD` by **69%** (`50.09R -> 15.43R`).
   - Further improvement requires filtering avoidable stop-loss entries directly (investigated in `STOP_LOSS_REDUCTION_REPORT.md`).
2. **`F02_SMC_ICT_BOS_CHOCH` (`POOLED_OOS PF=0.960`):** Unfiltered M5 swing breaks frequently trigger right after short-term exhaustion, getting wicked out before continuation (`58.79%` SL rate).
3. **`F03_LIQ_SWEEP_REVERSAL` (`IS PF=0.495`, `POOLED_OOS PF=0.549`, `SL=75.86%`):** Counter-trend fading M5 sweep highs/lows without higher-timeframe reversal confirmation gets run over during Gold momentum trends.
4. **`F04_FVG_OB_RETEST` (`IS PF=0.901`, `POOLED_OOS PARTIAL_BE PF=1.097`):** `401` IS setups generated `182` unfilled missed winners (`> 50%` limit non-fill rate!), leaving mostly deeper adverse pullbacks that hit SL (`61.18%` SL rate).
5. **`F05_M5_MOMENTUM_SCALP` (`IS PF=1.013`, `POOLED_OOS PF=1.078`, `+12.17R`):** Positive out-of-sample expectancy (`UNSEEN PF=2.190`), but borderline IS PF (`1.013`) due to choppy low-ADX and counter-H4 entries.
6. **`F06_BREAKOUT_RETEST` & `F07_LONDON_NY_SESSION` (`IS PF=0.777–0.863`, `OOS PF=1.279–1.447`):** Both failed strict `IS_TRAIN` qualification (`-71.51R` on `F07` IS!) because `2025-05..2026-02` had smaller Gold ranges where breakout fades cost `$0.114R`/trade in friction, whereas `2026-02..2026-12` trending volatility rewarded session breakouts (`+71.92R` `F07` / `+19.31R` `F06 PARTIAL_BE`). Promoting them solely on OOS strength without fixing their `IS` failure mode would be **OOS curve-fitting** — therefore BOTH remain **`REJECTED` in raw unfiltered form** until tested with IS-derived regime filters in subsequent studies.
7. **`F08_VOL_ADAPTIVE` (`IS N=0`):** The joint condition `atr5 <= 0.95*ma24` AND single-bar `body >= 1.4*atr5` with `eff >= 0.62` and `rvol >= 1.15` was mutually self-contradictory on compressed volatility regimes (`N=0` IS).
8. **`F09_RANGE_REVERSAL` (`IS PF=0.786`):** In `IS_TRAIN`, low-ADX RSI extremes frequently preceded trend breakouts; small sample (`N=25` OOS) is insufficient for standalone deployment.
9. **`F10_INTRADAY_TREND_TRANSITION` (`IS PF=1.224` -> `OOS PF=0.720, -18.72R`):** Early H1 `EMA20/EMA50` flips generated heavy whipsaw stops (`71.26%` SL rate OOS).
10. **`F11_M1_MICROSTRUCTURE` (`REJECTED_DATA_AND_COST`):** Genuine archived Biquote M1 depth is only **`1,009` bars (`28.33 hours`**, `2026-12-03T17:33Z..2026-12-04T21:53Z`). With average 1-minute bar range `$2.587` and active friction `$0.51–$0.67/oz` (**`19.7%` of M1 bar range** / **`0.147R` average cost drag per trade**), M1 edge was completely eroded (`N=31, WR=45.16%, PF=1.006, +0.092R`). Genuine multi-month M1 validation remains unavailable until live archive collection spans months.
