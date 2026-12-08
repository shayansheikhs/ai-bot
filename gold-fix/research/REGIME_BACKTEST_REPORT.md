# Market Regime Backtest Report (18-Month + H1/H2 OOS + Fresh 40d)

| Regime | 18m N | Win% | 18m PF | 18m +R | Exp(R) | MaxDD | H1 PF | H2 OOS PF | 40d N | 40d PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| STRONG_BULL_TREND | 71 | 43.7% | 1.13 | +5.01R | +0.071R | 6.98R | 1.01 | 1.25 | 5 | 0.36 |
| STRONG_BEAR_TREND | 75 | 42.7% | 1.07 | +3.26R | +0.043R | 8.63R | 0.69 | 1.16 | 13 | 1.70 |
| WEAK_TREND | 108 | 56.5% | 1.84 | +39.33R | +0.364R | 6.74R | 3.06 | 1.41 | 13 | 4.13 |
| RANGING | 91 | 42.9% | 1.07 | +3.52R | +0.039R | 13.60R | 1.31 | 0.97 | 7 | 1.93 |
| CONSOLIDATION | 14 | 57.1% | 1.92 | +5.65R | +0.404R | 2.06R | 0.72 | 2.51 | 2 | 1.42 |
| BREAKOUT | 180 | 44.4% | 1.16 | +15.33R | +0.085R | 16.60R | 1.35 | 1.06 | 22 | 1.75 |
| HIGH_VOLATILITY | 48 | 39.6% | 0.93 | -1.85R | -0.039R | 6.15R | 1.23 | 0.69 | 0 | 0.00 |
| LOW_VOLATILITY | 33 | 48.5% | 1.35 | +5.96R | +0.181R | 6.11R | 1.43 | 1.33 | 1 | 0.00 |

**Baseline (All Regimes):** `18m N=620, PF=1.23, +76.21R, DD=20.98R | H2 OOS PF=1.15 | 40d N=63, PF=1.74`
**Filtered (Block `['HIGH_VOLATILITY']`):** `18m N=572, PF=1.26, +78.06R, DD=16.38R | H2 OOS PF=1.18 | 40d N=63, PF=1.74`
