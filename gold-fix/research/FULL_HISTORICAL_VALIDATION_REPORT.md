# Gold Intelligence Desk — Full Historical Validation Report

## Methodology & Anti-Bias Controls
- **Cost Model:** **MODELED** (Session/Vol spread `$0.30` London/NY, `$0.60` Asian, `$1.00` High-Vol + `$0.15` slippage + `$0.07/0.01 lot` commission + overnight gap open checks + strict SL-before-TP intrabar resolution).
- **No Look-Ahead / Embargo:** Strictly closed bar indexing + `288`-bar (~24h) embargo gap between Train (60%), Validation (20%), and **Untouched Frozen Holdout (20%)**.
- **Frozen Parameters Selected Pre-Holdout:** `TP = 1.5R`, `Retrace = 40%`.
- **Win Rate Definition:** `Wins (R > 0) / Executed Closed Trades (WAIT, unfilled & open excluded)`.

## Chronological Train / Validation / Untouched Frozen Holdout (S1_M5_DISP_ACTIVE)
- **Full 18m (`N=572`):** Buy=395, Sell=421, Wait/Blocked=592, Unfilled=244, Breakeven=0 | Win=46.7% | PF=1.22 | Net=+67.05R | Exp=+0.117R | MaxDD=18.14R | Streak=10 | MFE=1.08R | MAE=0.81R | AvgHold=200.4m | Costs=22.46R
- **Untouched Holdout (`N=163`):** Win=48.5% | PF=1.3 | Net=+25.38R | Exp=+0.156R | MaxDD=7.2R | 95% binomial WR approx +/- 7.7% (N=163)
- **Monte Carlo (1,000x):** Median=+69.18R | p5=+20.46R | p95 MaxDD=30.6R | p99 MaxDD=41.1R | P(Net R <= 0)=0.7%

## Overlapping Multi-Horizon Windows (Descriptive Only — NOT Independent Evidence)
| Window | N | Win% | PF | Net R | Exp(R) | MaxDD | Sample Uncertainty |
|---|---:|---:|---:|---:|---:|---:|---|
| Recent 7d (40d dataset) | 14 | 21.4% | 0.32 | -7.76R | -0.554R | 10.7R | 95% binomial WR approx +/- 21.5% (N=14) |
| Recent 14d (40d dataset) | 30 | 50.0% | 1.28 | +4.36R | +0.145R | 10.7R | 95% binomial WR approx +/- 17.9% (N=30) |
| Recent 30d (40d dataset) | 50 | 56.0% | 1.63 | +13.61R | +0.272R | 10.7R | 95% binomial WR approx +/- 13.8% (N=50) |
| Recent 90d (18m dataset) | 132 | 48.5% | 1.29 | +19.87R | +0.151R | 7.2R | 95% binomial WR approx +/- 8.5% (N=132) |
| Recent 6m (18m dataset) | 255 | 49.0% | 1.34 | +44.43R | +0.174R | 7.2R | 95% binomial WR approx +/- 6.1% (N=255) |
| Recent 12m (18m dataset) | 467 | 47.1% | 1.23 | +58.19R | +0.125R | 18.14R | 95% binomial WR approx +/- 4.5% (N=467) |
| Full 18m (18m dataset) | 572 | 46.7% | 1.22 | +67.05R | +0.117R | 18.14R | 95% binomial WR approx +/- 4.1% (N=572) |

## Expanding Window Stability
| Window | N | Win% | PF | Net R | Expectancy | MaxDD |
|---|---:|---:|---:|---:|---:|---:|
| Expanding 0-40% | 126 | 45.2% | 1.13 | +9.33R | +0.074R | 12.94R |
| Expanding 0-60% | 247 | 47.4% | 1.26 | +33.56R | +0.136R | 14.33R |
| Expanding 0-80% | 408 | 45.8% | 1.18 | +40.22R | +0.099R | 18.14R |
| Expanding 0-100% | 572 | 46.7% | 1.22 | +67.05R | +0.117R | 18.14R |

## Cost Stress Test & Parameter Sensitivity (Train+Val)
| Cost Multiplier | N | Win% | PF | Net R | Exp(R) | MaxDD |
|---|---:|---:|---:|---:|---:|---:|
| 1.0x Modeled Cost | 572 | 46.7% | 1.22 | +67.05R | +0.117R | 18.14R |
| 1.5x Modeled Cost | 572 | 46.7% | 1.18 | +55.82R | +0.098R | 20.46R |
| 2.0x Modeled Cost | 572 | 46.7% | 1.14 | +44.59R | +0.078R | 22.79R |

## Production vs Research Strategy Comparison (Full 18m + Untouched Holdout)
| Strategy | Qualification | Full N | Full PF | Full Net R | Full Exp(R) | Holdout N | Holdout PF | Holdout Net R | Avg Hold |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| S1_M5_DISP_ACTIVE | PRODUCTION | 572 | 1.22 | +67.05R | +0.117R | 163 | 1.3 | +25.38R | 200.4m |
| BOS_CONTINUATION | RESEARCH (Kept Non-Prod / Disabled) | 481 | 1.08 | +20.98R | +0.044R | 111 | 0.93 | -4.56R | 164.4m |
| LONDON_BREAKOUT | RESEARCH (Kept Non-Prod / Disabled) | 639 | 0.83 | -70.07R | -0.110R | 123 | 0.97 | -2.54R | 117.6m |
| MEAN_REVERSION | RESEARCH (Kept Non-Prod / Disabled) | 1276 | 0.91 | -69.72R | -0.055R | 263 | 0.91 | -14.54R | 46.9m |
