# Individual Strategy Research, OOS & Cost-Stress Validation Reports

- **Dataset:** `xauusd-m5-bid-2025-05-01-2026-11-16.csv` (`2025-05-01 00:00 UTC` -> `2026-11-15 23:55 UTC`, `564.0` cal days / `516.8` post-warmup days tested)
- **Code Parity:** Every strategy below executed the exact production Python code in `strategy_families.py`.
- **Execution Realism:** Base friction = `$0.30` active / `$0.60` Asian spread + `$0.15` slippage + `$0.07` commission; conservative SL-before-TP. Offline placeholder calendar (`events: []`) means historical news blackout windows are UNVERIFIED.
- **Objective OOS Qualification Gate:** `Holdout N >= 30`, `Holdout PF >= 1.10`, `Holdout Exp > +0.05R`, `Stress 1.5x Net R > 0`, `Walk-Forward >= 4/6 positive folds`.

## 1. Master Qualification Summary Across All 7 Canonical Strategy Families
| Strategy | Ver | Exec | Prior Status | Evaluated | Approved | Filled | Unfilled | Win% | PF | Exp(R) | MaxDD | Net R | Holdout N / PF / Net R | Stress 1.5x Net R | WF Folds | MC 95% DD / P(Loss) | Decision |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|
| **LIQUIDITY_REVERSAL** | v2.0 | Yes | RESEARCH | 33142 | 2136 | 668 | 861 | 37.7% | 0.96 | -0.026R | 57.26R | -17.65R | 136 / 1.28 / +22.19R | -35.96R | 3/6 | 88.21R / 70.8% | **RESEARCH_ONLY (Failed OOS Threshold)** |
| **MOMENTUM_CONTINUATION** | v2.0 | Yes | RESEARCH | 33142 | 509 | 293 | 99 | 41.3% | 1.04 | +0.026R | 17.04R | +7.60R | 62 / 1.16 / +5.79R | +0.68R | 4/6 | 41.16R / 34.9% | **QUALIFIED_PRODUCTION** |
| **BREAKOUT_RETEST** | v2.0 | Yes | RESEARCH | 33142 | 2303 | 733 | 0 | 40.2% | 1.06 | +0.036R | 24.69R | +26.39R | 156 / 0.93 / -7.02R | +11.96R | 4/6 | 60.9R / 23.4% | **RESEARCH_ONLY (Failed OOS Threshold)** |
| **INTRADAY_TRANSITION** | v2.0 | Yes | RESEARCH | 33142 | 5396 | 1108 | 0 | 43.5% | 1.03 | +0.015R | 25.76R | +17.08R | 229 / 1.11 / +14.27R | -6.55R | 4/6 | 77.8R / 33.0% | **RESEARCH_ONLY (Failed OOS Threshold)** |
| **OB_FVG_CONTINUATION** | v2.0 | Yes | RESEARCH | 33142 | 2108 | 794 | 0 | 38.4% | 0.99 | -0.009R | 50.47R | -6.91R | 148 / 0.96 / -3.57R | -23.28R | 4/6 | 87.22R / 56.1% | **RESEARCH_ONLY (Failed OOS Threshold)** |
| **RANGE_REVERSAL** | v2.0 | Yes | RESEARCH | 33142 | 398 | 336 | 0 | 38.1% | 0.81 | -0.123R | 46.4R | -41.39R | 84 / 0.81 / -10.31R | -52.65R | 0/6 | 85.63R / 97.6% | **RESEARCH_ONLY (Failed OOS Threshold)** |
| **S1_M5_DISP_ACTIVE** | v4.0 | Yes | PRODUCTION | 99425 | 1437 | 626 | 263 | 47.0% | 1.21 | +0.114R | 22.84R | +71.45R | 151 / 1.22 / +17.74R | +60.06R | 4/6 | 31.76R / 0.9% | **QUALIFIED_PRODUCTION** |

## 2. Individual Strategy Detailed Breakdowns (BUY vs SELL, Cost Stress, Sensitivity & Uncertainty)
### LIQUIDITY_REVERSAL (`v2.0` — Liquidity Sweep + Reclaim + MSS Reversal)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `RESEARCH_ONLY (Failed OOS Threshold)`
- **Volume:** Evaluated=`33142` | Approved=`2136` | Rejected=`31006` | Filled=`668` | Unfilled=`861`
- **BUY Performance:** N=`374`, Win=`36.9%`, PF=`0.9`, Exp=`-0.066R`, Net=`-24.80R` | **SELL Performance:** N=`294`, Win=`38.8%`, PF=`1.04`, Exp=`+0.024R`, Net=`+7.15R`
- **Chronological Splits:** Train N=`393` (PF `0.86`, `-35.67R`) | Val N=`137` (PF `0.95`, `-4.86R`) | **Frozen Holdout:** N=`136` (PF `1.28`, Exp `+0.163R`, MaxDD `14.71R`, Net `+22.19R`)
- **Cost Stress:** Base `-17.65R` (PF `0.96`) -> **1.5x Stress** `-35.96R` (PF `0.92`) -> **2.5x Harsh Stress** `-71.30R` (PF `0.85`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `-7.11R` (PF `0.98`) | `1.15x SL` Net `-28.26R` (PF `0.93`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.125R, +0.072R]` | 95th-pct MaxDD `88.21R` | P(Loss) `70.8%`

### MOMENTUM_CONTINUATION (`v2.0` — Momentum BOS + HL/LH Pullback Continuation)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `QUALIFIED_PRODUCTION`
- **Volume:** Evaluated=`33142` | Approved=`509` | Rejected=`32633` | Filled=`293` | Unfilled=`99`
- **BUY Performance:** N=`131`, Win=`43.5%`, PF=`1.14`, Exp=`+0.080R`, Net=`+10.43R` | **SELL Performance:** N=`162`, Win=`39.5%`, PF=`0.97`, Exp=`-0.018R`, Net=`-2.84R`
- **Chronological Splits:** Train N=`159` (PF `0.97`, `-3.34R`) | Val N=`70` (PF `1.11`, `+4.64R`) | **Frozen Holdout:** N=`62` (PF `1.16`, Exp `+0.093R`, MaxDD `7.89R`, Net `+5.79R`)
- **Cost Stress:** Base `+7.60R` (PF `1.04`) -> **1.5x Stress** `+0.68R` (PF `1.0`) -> **2.5x Harsh Stress** `-12.64R` (PF `0.93`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `+1.60R` (PF `1.01`) | `1.15x SL` Net `+0.13R` (PF `1.0`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.107R, +0.168R]` | 95th-pct MaxDD `41.16R` | P(Loss) `34.9%`

### BREAKOUT_RETEST (`v2.0` — Range Breakout + Retest Confirmation)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `RESEARCH_ONLY (Failed OOS Threshold)`
- **Volume:** Evaluated=`33142` | Approved=`2303` | Rejected=`30839` | Filled=`733` | Unfilled=`0`
- **BUY Performance:** N=`370`, Win=`38.9%`, PF=`0.99`, Exp=`-0.006R`, Net=`-2.27R` | **SELL Performance:** N=`363`, Win=`41.6%`, PF=`1.14`, Exp=`+0.079R`, Net=`+28.66R`
- **Chronological Splits:** Train N=`424` (PF `1.12`, `+29.31R`) | Val N=`148` (PF `1.03`, `+2.44R`) | **Frozen Holdout:** N=`156` (PF `0.93`, Exp `-0.045R`, MaxDD `24.69R`, Net `-7.02R`)
- **Cost Stress:** Base `+26.39R` (PF `1.06`) -> **1.5x Stress** `+11.96R` (PF `1.03`) -> **2.5x Harsh Stress** `-15.89R` (PF `0.97`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `-1.45R` (PF `1.0`) | `1.15x SL` Net `+27.38R` (PF `1.07`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.058R, +0.129R]` | 95th-pct MaxDD `60.9R` | P(Loss) `23.4%`

### INTRADAY_TRANSITION (`v2.0` — Intraday H4-Neutral/Emerging Structure Transition)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `RESEARCH_ONLY (Failed OOS Threshold)`
- **Volume:** Evaluated=`33142` | Approved=`5396` | Rejected=`27746` | Filled=`1108` | Unfilled=`0`
- **BUY Performance:** N=`598`, Win=`43.1%`, PF=`0.98`, Exp=`-0.009R`, Net=`-5.65R` | **SELL Performance:** N=`510`, Win=`43.9%`, PF=`1.08`, Exp=`+0.045R`, Net=`+22.74R`
- **Chronological Splits:** Train N=`663` (PF `0.98`, `-6.07R`) | Val N=`208` (PF `0.99`, `-0.89R`) | **Frozen Holdout:** N=`229` (PF `1.11`, Exp `+0.062R`, MaxDD `17.57R`, Net `+14.27R`)
- **Cost Stress:** Base `+17.08R` (PF `1.03`) -> **1.5x Stress** `-6.55R` (PF `0.99`) -> **2.5x Harsh Stress** `-52.12R` (PF `0.92`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `+30.01R` (PF `1.04`) | `1.15x SL` Net `+23.21R` (PF `1.04`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.058R, +0.087R]` | 95th-pct MaxDD `77.8R` | P(Loss) `33.0%`

### OB_FVG_CONTINUATION (`v2.0` — Order Block / FVG Mitigated Pullback Continuation)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `RESEARCH_ONLY (Failed OOS Threshold)`
- **Volume:** Evaluated=`33142` | Approved=`2108` | Rejected=`31034` | Filled=`794` | Unfilled=`0`
- **BUY Performance:** N=`414`, Win=`40.6%`, PF=`1.07`, Exp=`+0.040R`, Net=`+16.61R` | **SELL Performance:** N=`380`, Win=`36.1%`, PF=`0.9`, Exp=`-0.062R`, Net=`-23.51R`
- **Chronological Splits:** Train N=`475` (PF `0.99`, `-4.05R`) | Val N=`165` (PF `0.93`, `-7.09R`) | **Frozen Holdout:** N=`148` (PF `0.96`, Exp `-0.024R`, MaxDD `14.59R`, Net `-3.57R`)
- **Cost Stress:** Base `-6.91R` (PF `0.99`) -> **1.5x Stress** `-23.28R` (PF `0.95`) -> **2.5x Harsh Stress** `-54.87R` (PF `0.9`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `+14.32R` (PF `1.03`) | `1.15x SL` Net `+10.81R` (PF `1.03`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.103R, +0.088R]` | 95th-pct MaxDD `87.22R` | P(Loss) `56.1%`

### RANGE_REVERSAL (`v2.0` — Range Boundary Rejection / Failed Breakout Reversal)
- **Status:** Executable=`True` | Prior=`RESEARCH` | **Qualification:** `RESEARCH_ONLY (Failed OOS Threshold)`
- **Volume:** Evaluated=`33142` | Approved=`398` | Rejected=`32744` | Filled=`336` | Unfilled=`0`
- **BUY Performance:** N=`170`, Win=`32.9%`, PF=`0.64`, Exp=`-0.258R`, Net=`-43.78R` | **SELL Performance:** N=`166`, Win=`43.4%`, PF=`1.02`, Exp=`+0.014R`, Net=`+2.39R`
- **Chronological Splits:** Train N=`177` (PF `0.84`, `-19.19R`) | Val N=`75` (PF `0.77`, `-11.90R`) | **Frozen Holdout:** N=`84` (PF `0.81`, Exp `-0.123R`, MaxDD `15.32R`, Net `-10.31R`)
- **Cost Stress:** Base `-41.39R` (PF `0.81`) -> **1.5x Stress** `-52.65R` (PF `0.77`) -> **2.5x Harsh Stress** `-74.37R` (PF `0.69`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `-34.57R` (PF `0.85`) | `1.15x SL` Net `-43.35R` (PF `0.79`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[-0.258R, -0.001R]` | 95th-pct MaxDD `85.63R` | P(Loss) `97.6%`

### S1_M5_DISP_ACTIVE (`v4.0` — Scalper M5 Displacement Impulse (S1))
- **Status:** Executable=`True` | Prior=`PRODUCTION` | **Qualification:** `QUALIFIED_PRODUCTION`
- **Volume:** Evaluated=`99425` | Approved=`1437` | Rejected=`97988` | Filled=`626` | Unfilled=`263`
- **BUY Performance:** N=`291`, Win=`48.8%`, PF=`1.29`, Exp=`+0.150R`, Net=`+43.71R` | **SELL Performance:** N=`335`, Win=`45.4%`, PF=`1.15`, Exp=`+0.083R`, Net=`+27.75R`
- **Chronological Splits:** Train N=`321` (PF `1.22`, `+37.25R`) | Val N=`146` (PF `1.15`, `+12.26R`) | **Frozen Holdout:** N=`151` (PF `1.22`, Exp `+0.118R`, MaxDD `8.24R`, Net `+17.74R`)
- **Cost Stress:** Base `+71.45R` (PF `1.21`) -> **1.5x Stress** `+60.06R` (PF `1.18`) -> **2.5x Harsh Stress** `+38.08R` (PF `1.11`)
- **SL Sensitivity (±15%):** `0.85x SL` Net `+49.44R` (PF `1.13`) | `1.15x SL` Net `+46.16R` (PF `1.15`)
- **Monte Carlo (1,000 resamples):** Exp 95% CI `[+0.019R, +0.206R]` | 95th-pct MaxDD `31.76R` | P(Loss) `0.9%`

## 3. Section 6 — `S1_M5_DISP_ACTIVE` Scalper Robustness Study (OOS Verified, Not Overfit to 7d)
| Variant | Full N | Full PF | Full Exp(R) | Full MaxDD | Full Net R | Holdout N | Holdout PF | Holdout Exp(R) | Holdout MaxDD | Holdout Net R | 1.5x Stress Net R | WF Folds | Recent 7d N / Net R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **S1_BASE** | 626 | 1.21 | +0.114R | 22.84R | +71.45R | 151 | 1.22 | +0.118R | 8.24R | +17.74R | +60.06R | 4/6 | 15 / -8.80R |
| **S1_NO_COUNTER_H1** | 595 | 1.23 | +0.123R | 20.22R | +73.41R | 142 | 1.15 | +0.083R | 9.39R | +11.80R | +62.59R | 5/6 | 15 / -8.80R |
| **S1_ALIGNED_4H_1H_ONLY** | 293 | 1.19 | +0.104R | 21.33R | +30.34R | 75 | 0.72 | -0.193R | 21.33R | -14.48R | +24.91R | 4/6 | 4 / +0.88R |
| **S1_ACTIVE_SESS_ONLY** | 415 | 1.24 | +0.127R | 19.74R | +52.53R | 94 | 1.14 | +0.078R | 5.54R | +7.34R | +45.82R | 4/6 | 9 / -4.27R |
| **S1_RVOL_1_15** | 540 | 1.2 | +0.108R | 20.6R | +58.27R | 128 | 1.34 | +0.175R | 7.16R | +22.37R | +48.47R | 5/6 | 14 / -7.77R |
| **S1_BODY_CAP_1_2_ATR** | 625 | 1.22 | +0.116R | 22.84R | +72.50R | 151 | 1.22 | +0.118R | 8.24R | +17.74R | +61.13R | 4/6 | 15 / -8.80R |
