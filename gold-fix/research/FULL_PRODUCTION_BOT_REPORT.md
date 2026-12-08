# Complete Production Bot Backtest Report (Clean Non-Mocked Track A + Track B)

- **Generated (UTC):** `2026-12-03T21:27:51Z` | **Runtime:** `1059.4s`
- **`RECENT_40D` Dataset (`xauusd-m5-recent-40d.csv`):** `2026-08-02 22:00 UTC` -> `2026-12-01 21:00 UTC` (`121.0` calendar days; `75.7` post-warmup days tested from `2026-09-17 03:55 UTC`; `>72h` gaps: `[]`)
- **`HISTORICAL_18M` Dataset (`xauusd-m5-bid-2025-05-01-2026-11-16.csv`):** `2025-05-01 00:00 UTC` -> `2026-11-15 23:55 UTC` (`564.0` calendar days; `516.8` post-warmup days tested from `2025-06-17 03:55 UTC`; `>72h` gaps: `[73.1]`)
- **Modeled Friction & Execution Limitations:** Base = `$0.30` active / `$0.60` Asian spread + `$0.15` slip + `$0.07` comm; Stress 1.5x = `1.5x` spread + `$0.22` slip + `$0.10` comm; conservative SL-before-TP intrabar order. Shared exposure enforced (`MAX_OPEN_POSITIONS=1`, duplicate `<3`-bar prevention). Empty historical calendar (`events: []`) means historical news windows are **UNVERIFIED** (never represented as verified no-news).

## 1. Combined Production Portfolio (`Track A Coordinator + Track B Scalper`, Shared Exposure)
| Window | Days | BUY | SELL | WAIT | Unique | Filled | Win% | PF | Exp(R) | MaxDD | Net R | Sig/Day | Stress 1.5x Net R (PF) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Last 7d** | 7.0 | 7 | 24 | 1277 | 15 | 14 | 28.6% | 0.43 | -0.417R | 7.74R | -5.84R | 2.14 | -6.04R (0.42) |
| **Last 14d** | 14.0 | 7 | 75 | 2591 | 35 | 29 | 51.7% | 1.38 | +0.190R | 7.74R | +5.52R | 2.5 | +5.09R (1.35) |
| **Last 30d** | 30.0 | 19 | 118 | 5791 | 62 | 50 | 56.0% | 1.63 | +0.274R | 7.74R | +13.72R | 2.07 | +12.92R (1.58) |
| **Last 90d** | 90.0 | 98 | 259 | 17074 | 189 | 140 | 47.9% | 1.27 | +0.144R | 9.9R | +20.14R | 2.1 | +17.38R (1.23) |
| **Last 6m (180d)** | 180.0 | 207 | 505 | 34065 | 376 | 274 | 47.8% | 1.29 | +0.153R | 9.9R | +41.99R | 2.09 | +36.83R (1.25) |
| **Last 12m (365d)** | 365.0 | 546 | 761 | 68538 | 711 | 525 | 46.1% | 1.2 | +0.108R | 22.88R | +56.64R | 1.95 | +47.95R (1.17) |
| **Full Historical (516.8d tested / 564.0d cal)** | 516.8 | 766 | 861 | 97798 | 903 | 664 | 45.9% | 1.19 | +0.104R | 22.88R | +69.10R | 1.75 | +57.22R (1.16) |

## 2. Track-by-Track Breakdown (`Track A Coordinator` vs `Track B Scalper S1` vs `MOMENTUM_CONTINUATION [Borderline]`)
| Window | Track | BUY | SELL | Unique | Filled | Win% | PF | Exp(R) | MaxDD | Net R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Last 7d | Track A (Coordinator CLEAN) | 0 | 3 | 2 | 2 | 50.0% | 0.86 | -0.074R | 1.03R | -0.15R |
| Last 7d | Track B (Scalper S1_M5_DISP_ACTIVE) | 7 | 21 | 16 | 15 | 20.0% | 0.29 | -0.587R | 10.7R | -8.80R |
| Last 7d | MOMENTUM_CONTINUATION (Research/Frontier) | 5 | 5 | 8 | 7 | 28.6% | 0.6 | -0.299R | 5.19R | -2.10R |
| Last 7d | Combined Frontier (A+B+MOM_CONT) | 12 | 29 | 20 | 19 | 26.3% | 0.42 | -0.441R | 10.89R | -8.39R |
| Last 14d | Track A (Coordinator CLEAN) | 0 | 6 | 4 | 4 | 75.0% | 4.42 | +0.883R | 1.03R | +3.53R |
| Last 14d | Track B (Scalper S1_M5_DISP_ACTIVE) | 7 | 69 | 37 | 30 | 50.0% | 1.28 | +0.145R | 10.7R | +4.36R |
| Last 14d | MOMENTUM_CONTINUATION (Research/Frontier) | 5 | 23 | 21 | 13 | 46.2% | 1.2 | +0.110R | 5.19R | +1.43R |
| Last 14d | Combined Frontier (A+B+MOM_CONT) | 12 | 98 | 45 | 35 | 48.6% | 1.24 | +0.129R | 10.89R | +4.53R |
| Last 30d | Track A (Coordinator CLEAN) | 0 | 8 | 6 | 6 | 66.7% | 2.83 | +0.635R | 1.04R | +3.81R |
| Last 30d | Track B (Scalper S1_M5_DISP_ACTIVE) | 19 | 110 | 64 | 51 | 54.9% | 1.55 | +0.246R | 10.7R | +12.56R |
| Last 30d | MOMENTUM_CONTINUATION (Research/Frontier) | 10 | 41 | 36 | 23 | 43.5% | 1.09 | +0.056R | 5.19R | +1.28R |
| Last 30d | Combined Frontier (A+B+MOM_CONT) | 29 | 159 | 74 | 59 | 52.5% | 1.43 | +0.206R | 10.89R | +12.17R |
| Last 90d | Track A (Coordinator CLEAN) | 6 | 25 | 26 | 26 | 34.6% | 0.72 | -0.192R | 10.0R | -5.00R |
| Last 90d | Track B (Scalper S1_M5_DISP_ACTIVE) | 92 | 234 | 185 | 133 | 48.1% | 1.27 | +0.142R | 8.24R | +18.82R |
| Last 90d | MOMENTUM_CONTINUATION (Research/Frontier) | 24 | 71 | 72 | 50 | 46.0% | 1.29 | +0.159R | 7.89R | +7.94R |
| Last 90d | Combined Frontier (A+B+MOM_CONT) | 122 | 330 | 219 | 157 | 45.9% | 1.18 | +0.100R | 10.13R | +15.64R |
| Last 6m (180d) | Track A (Coordinator CLEAN) | 15 | 58 | 56 | 56 | 42.9% | 1.14 | +0.075R | 10.0R | +4.22R |
| Last 6m (180d) | Track B (Scalper S1_M5_DISP_ACTIVE) | 192 | 447 | 370 | 261 | 48.7% | 1.32 | +0.166R | 8.24R | +43.27R |
| Last 6m (180d) | MOMENTUM_CONTINUATION (Research/Frontier) | 74 | 140 | 162 | 114 | 42.1% | 1.08 | +0.051R | 11.18R | +5.79R |
| Last 6m (180d) | Combined Frontier (A+B+MOM_CONT) | 281 | 645 | 447 | 315 | 46.0% | 1.21 | +0.114R | 11.36R | +35.78R |
| Last 12m (365d) | Track A (Coordinator CLEAN) | 54 | 75 | 99 | 99 | 42.4% | 1.2 | +0.110R | 10.0R | +10.94R |
| Last 12m (365d) | Track B (Scalper S1_M5_DISP_ACTIVE) | 492 | 686 | 707 | 505 | 46.7% | 1.21 | +0.112R | 22.84R | +56.38R |
| Last 12m (365d) | MOMENTUM_CONTINUATION (Research/Frontier) | 179 | 232 | 310 | 235 | 40.0% | 0.99 | -0.004R | 14.94R | -0.89R |
| Last 12m (365d) | Combined Frontier (A+B+MOM_CONT) | 725 | 993 | 851 | 623 | 44.5% | 1.14 | +0.077R | 23.6R | +48.04R |
| Full Historical (516.8d tested / 564.0d cal) | Track A (Coordinator CLEAN) | 110 | 80 | 138 | 138 | 42.0% | 1.16 | +0.089R | 10.0R | +12.26R |
| Full Historical (516.8d tested / 564.0d cal) | Track B (Scalper S1_M5_DISP_ACTIVE) | 656 | 781 | 889 | 626 | 47.0% | 1.21 | +0.114R | 22.84R | +71.45R |
| Full Historical (516.8d tested / 564.0d cal) | MOMENTUM_CONTINUATION (Research/Frontier) | 241 | 268 | 392 | 293 | 41.3% | 1.04 | +0.026R | 17.04R | +7.60R |
| Full Historical (516.8d tested / 564.0d cal) | Combined Frontier (A+B+MOM_CONT) | 1007 | 1129 | 1093 | 793 | 44.3% | 1.13 | +0.071R | 23.6R | +56.52R |

## 3. Original Broken Harness vs Improved Clean Non-Mocked Replay Comparison (`Full 516.8d Tested`)
| System Version | Track A Filled | Track B Filled | Combined Filled | Win% | PF | Exp(R) | MaxDD | Net R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Prior Reported Baseline (Track A Broken `age_sec`/`swing_plan`)** | 0 | 626 | 626 | 47.0% | 1.21 | +0.114R | 22.84R | +71.45R |
| **Improved Clean Non-Mocked (`Track A + Track B`)** | 138 | 626 | 664 | 45.9% | 1.19 | +0.104R | 22.88R | +69.10R |

## 4. Full Period Breakdown by Track, Direction & Session (`Combined Production`)
| Bucket | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |
|---|---:|---:|---:|---:|---:|---:|
| `Session | ASIAN` | 162 | 46.9% | 1.18 | +0.096R | 8.82R | +15.50R |
| `Session | LONDON` | 92 | 43.5% | 1.11 | +0.066R | 8.82R | +6.11R |
| `Session | LONDON_CLOSE` | 105 | 44.8% | 1.25 | +0.131R | 14.07R | +13.74R |
| `Session | NY_AM` | 187 | 48.1% | 1.27 | +0.144R | 11.62R | +26.86R |
| `Session | NY_LUNCH` | 20 | 45.0% | 1.17 | +0.089R | 4.35R | +1.78R |
| `Session | NY_PM` | 18 | 61.1% | 2.28 | +0.516R | 2.69R | +9.29R |
| `Session | OFF` | 80 | 40.0% | 0.91 | -0.052R | 16.04R | -4.17R |
| `Side | BUY` | 313 | 47.0% | 1.25 | +0.129R | 11.16R | +40.52R |
| `Side | SELL` | 351 | 45.0% | 1.15 | +0.081R | 18.71R | +28.58R |
| `TRACK_A_COORDINATOR | SWEEP_MSS_FVG_RETEST` | 84 | 45.2% | 1.35 | +0.183R | 4.77R | +15.36R |
| `TRACK_B_SCALPER_S1 | S1_M5_DISP_ACTIVE` | 580 | 46.0% | 1.17 | +0.093R | 28.54R | +53.74R |
