# Gold Desk v4.1 — Walk-Forward, Monte Carlo & Stress Test Report

## Simulation Assumptions (Conservative Friction Model)
- **Dataset:** 18 months XAU/USD M5 Dukascopy (`data/xauusd-m5-bid-2025-05-01-2026-11-16.csv`)
- **Strategy:** `S1_M5_DISP_ACTIVE` (40% Retrace Entry, Swing SL bounds, Fixed 1.5R TP, High-Volatility Regime Blocked)
- **Variable Spread:** `$0.30` (London/NY), `$0.60` (Asian), `$1.00` (High-Vol) + `$0.15` adverse slippage + `$0.07/0.01 lot` round-turn commission
- **Intrabar Execution:** Conservative worst-case (**SL checked before TP** on every bar)

## Aggregate Performance (Baseline vs +1 Bar Latency Stress)
- **Baseline v4.1:** N=572 | Win=46.7% | PF=1.22 | Net=+67.05R | Expectancy=+0.117R | MaxDD=18.14R | Max Loss Streak=10 | Avg MFE=1.08R | Avg MAE=0.81R
- **+1 Bar Latency Stress (5m fill delay):** N=536 | Win=46.1% | PF=1.18 | Net=+53.04R | Expectancy=+0.099R | MaxDD=15.77R

## Monte Carlo Resampling (1,000 Bootstrap Iterations)
- **Median Final Return:** `+69.18R` (5th pct: `+20.46R` | 95th pct: `+112.26R`)
- **95th Percentile MaxDD:** `30.6R` | **99th Percentile MaxDD:** `41.1R`
- **Risk of Ruin (`MaxDD >= 25R`):** `13.0%` | **Probability of Losing Sequence (`Net R <= 0`):** `0.7%`

## Rolling Walk-Forward Out-of-Sample Folds (6 x ~3-Month Windows)
| Fold | N | Win% | PF | Net R | Expectancy | MaxDD | Max Loss Streak |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fold 1 (2025-05..2025-08) | 27 | 29.6% | 0.57 | -8.74R | -0.324R | 10.52R | 9 |
| Fold 2 (2025-08..2025-11) | 69 | 50.7% | 1.51 | +17.01R | +0.246R | 6.86R | 6 |
| Fold 3 (2025-11..2026-02) | 92 | 54.3% | 1.66 | +27.45R | +0.298R | 4.11R | 4 |
| Fold 4 (2026-02..2026-05) | 116 | 39.7% | 0.9 | -7.13R | -0.061R | 14.33R | 7 |
| Fold 5 (2026-05..2026-08) | 132 | 47.7% | 1.28 | +20.06R | +0.152R | 7.47R | 6 |
| Fold 6 (2026-08..2026-11) | 136 | 47.8% | 1.26 | +18.40R | +0.135R | 7.2R | 6 |

## Session Breakdown
| Session | N | Win% | PF | Net R | Expectancy | Avg MFE | Avg MAE |
|---|---:|---:|---:|---:|---:|---:|---:|
| ASIAN | 130 | 49.2% | 1.31 | +21.13R | +0.163R | 1.1R | 0.76R |
| LONDON | 80 | 43.8% | 1.07 | +3.34R | +0.042R | 1.04R | 0.85R |
| LONDON_CLOSE | 99 | 44.4% | 1.22 | +11.37R | +0.115R | 1.06R | 0.79R |
| NY_AM | 165 | 46.7% | 1.18 | +16.47R | +0.100R | 1.08R | 0.84R |
| NY_LUNCH | 17 | 47.1% | 1.42 | +3.45R | +0.203R | 0.97R | 0.76R |
| NY_PM | 12 | 66.7% | 2.87 | +7.68R | +0.640R | 1.31R | 0.66R |
| OFF | 69 | 44.9% | 1.09 | +3.61R | +0.052R | 1.08R | 0.82R |

## Market Regime Breakdown
| Regime | N | Win% | PF | Net R | Expectancy | MaxDD |
|---|---:|---:|---:|---:|---:|---:|
| BREAKOUT | 180 | 44.4% | 1.12 | +11.89R | +0.066R | 17.23R |
| CONSOLIDATION | 14 | 57.1% | 1.85 | +5.35R | +0.382R | 2.14R |
| LOW_VOLATILITY | 33 | 48.5% | 1.31 | +5.38R | +0.163R | 6.24R |
| RANGING | 91 | 42.9% | 1.03 | +1.66R | +0.018R | 14.16R |
| STRONG_BEAR_TREND | 75 | 42.7% | 1.04 | +1.87R | +0.025R | 8.98R |
| STRONG_BULL_TREND | 71 | 43.7% | 1.09 | +3.61R | +0.051R | 7.21R |
| WEAK_TREND | 108 | 56.5% | 1.78 | +37.30R | +0.345R | 7.09R |
