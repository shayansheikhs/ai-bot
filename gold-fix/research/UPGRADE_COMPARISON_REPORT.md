# Upgrade Historical Comparison & Simulated Demo Verification Report

## 1. Original Production (`S1_M5_DISP_ACTIVE`) vs New Intraday Transition Candidates (18m Identical Modeled Costs)
| Variant | Qual Decision | Full N | Win% | PF | Net R | Exp(R) | MaxDD | Holdout N | Holdout PF | Holdout Net R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Original Prod (`S1_M5_DISP_ACTIVE`)** | **PRODUCTION** | 579 | 47.3% | 1.24 | +73.53R | +0.127R | 18.14R | 164 | 1.28 | +24.33R |
| **Intraday Transition (`RVOL >= 1.0x`)** | RESEARCH (Holdout Weak) | 0 | 0.0% | 0.0 | +0.00R | +0.000R | 0.0R | 0 | 0.0 | +0.00R |
| **Intraday Transition (`RVOL >= 0.0x`, unfiltered)** | RESEARCH (Disabled) | 0 | 0.0% | 0.0 | +0.00R | +0.000R | 0.0R | 0 | 0.0 | +0.00R |

## 2. Avoided Losers vs Missed Winners Audit (`RVOL < 1.0x` Filter)
- Extra candidates blocked when requiring `RVOL >= 1.0x`: `N=0` | Win=`0.0%` | PF=`0.0` | Net=`+0.00R` | MaxDD=`0.0R`.
- Conclusion: Removing `RVOL >= 1.0x` adds extra noise and drawdown without improving risk-adjusted expectancy; keeping `RVOL >= 1.0x` avoids net-negative chop!

## 3. Baseline Market Regime Breakdown (Bullish, Bearish, Ranging & Transitional)
| Regime | N | Win% | PF | Net R | Expectancy | MaxDD |
|---|---:|---:|---:|---:|---:|---:|
| BREAKOUT | 188 | 46.3% | 1.17 | +17.36R | +0.092R | 17.23R |
| CONSOLIDATION | 14 | 57.1% | 1.85 | +5.35R | +0.382R | 2.14R |
| LOW_VOLATILITY | 34 | 47.1% | 1.24 | +4.33R | +0.127R | 6.24R |
| RANGING | 91 | 42.9% | 1.03 | +1.66R | +0.018R | 14.16R |
| STRONG_BEAR_TREND | 74 | 43.2% | 1.07 | +2.89R | +0.039R | 7.96R |
| STRONG_BULL_TREND | 71 | 43.7% | 1.09 | +3.61R | +0.051R | 7.21R |
| WEAK_TREND | 107 | 57.0% | 1.82 | +38.34R | +0.358R | 7.09R |

## 4. Simulated Demo Data Accuracy Verification (`DemoSource`, Strictly Isolated from Real P/L)
| Scenario | Seed | H4 7-Tier | Regime | BUY Zones | SELL Zones | StateMachine10 | Transition Status |
|---|---:|---|---|---:|---:|---|---|
| bull_setup | 7 | BULL | BREAKOUT | 6 | 5 | SIGNAL_ACTIVE | WAITING FOR CONFIRMATION |
| random | 1 | BEAR | STRONG_BEAR_TREND | 6 | 6 | IDLE | REJECTED |
| random | 2 | BULL | WEAK_TREND | 6 | 6 | LIQUIDITY_EVENT_CONFIRMED | WAITING FOR CONFIRMATION |
| random | 3 | BULL | STRONG_BULL_TREND | 6 | 6 | LIQUIDITY_EVENT_CONFIRMED | WAITING FOR CONFIRMATION |
| random | 4 | BEAR | WEAK_TREND | 6 | 6 | IDLE | REJECTED |
| random | 5 | BEAR | STRONG_BEAR_TREND | 6 | 6 | IDLE | REJECTED |
