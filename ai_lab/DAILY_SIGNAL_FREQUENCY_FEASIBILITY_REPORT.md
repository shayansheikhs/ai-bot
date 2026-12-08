# Empirical Feasibility Report: 8–12 Unique Daily XAU/USD Signals

**Generated UTC:** `2026-12-04T00:02:36Z` (`ai_lab/logs/daily_10_signal_feasibility.json`)
**Datasets Tested (Read-Only Untouched `gold-fix/data/`):**
- `HISTORICAL_18M`: `109,656` active M5 bars (`241` IS active days + `241` OOS active days, split UTC `2026-02-06`)
- `RECENT_40D`: `23,914` active M5 bars (`105` active days)
**Realistic Cost & Execution Model:**
- Spread: `$0.30` Active (`07:00–20:59 UTC`) / `$0.60` Asian (`21:00–06:59 UTC`)
- Slippage: `$0.15/side` (`$0.30` round-trip) | Commission: `$0.07` | Intrabar tie-break: **Conservative SL hit before TP1**

---

## 1. Executive Conclusion (`TARGET_8_12_SAFE_NOW = False`)

**No — targeting `8–12` unique signals/day is NOT empirically profitable or safe to deploy on XAU/USD with current validated rules under realistic transaction costs.**

- Baseline frozen `S1_M5_DISP_ACTIVE` generates **`1.09` signals/day** in `18M OOS` (`PF 1.040`, `Net +6.16R`) and **`1.12` signals/day** in `RECENT_40D` (`PF 1.334`, `Net +21.01R`).
- Scaling frequency up via 5 distinct sleeves reaches **`7.24` signals/day OOS** (`6.93`/day Recent-40D), yet portfolio expectancy turns negative (**`PF 0.908`, `Exp -0.0637R`, `Net -111.15R`, `MaxDD 122.80R`** OOS; **`PF 0.944`, `Net -28.16R`** Recent-40D).
- **Decision:** Keep **`SCALPER_ONLY` (`S1_M5_DISP_ACTIVE` v4.1)** frozen in production. Do **not** force high-frequency signal quotas in live trading.

---

## 2. Per-Sleeve Empirical Performance (`HISTORICAL_18M` IS vs. OOS & `+1 Bar` Latency Stress)

### In-Sample (`241` Active Days, pre-`2026-02-06`)

| Strategy Sleeve | Mode | Trades | Sig/Day | Win % | Profit Factor | Expectancy (R) | Net (R) | Max DD (R) | Max Loss Streak |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`S1_M5_DISP_ACTIVE` (Baseline)** | Normal | 177 | 0.73 | 44.07% | **1.301** | **+0.1521** | **+26.93** | 13.79 | 7 |
| `S1_M5_DISP_ACTIVE` | +1 Bar Delay | 177 | 0.73 | 41.24% | 0.984 | -0.0085 | -1.50 | 19.84 | 9 |
| `S2_M5_EMA_PULLBACK` | Normal | 718 | 2.98 | 34.68% | 0.849 | -0.1121 | -80.46 | 85.52 | 13 |
| `S2_M5_EMA_PULLBACK` | +1 Bar Delay | 661 | 2.74 | 37.07% | 0.897 | -0.0747 | -49.36 | 57.35 | 11 |
| `S3_M5_RANGE_MEAN_REV` | Normal | 423 | 1.76 | 36.88% | 0.776 | -0.1697 | -71.79 | 88.65 | 13 |
| `S3_M5_RANGE_MEAN_REV` | +1 Bar Delay | 371 | 1.54 | 41.78% | 0.780 | -0.1570 | -58.25 | 89.65 | 10 |
| `S4_M15_SESSION_BREAK_RETEST` | Normal | 158 | 0.66 | 40.51% | 1.065 | +0.0432 | +6.82 | 17.01 | 6 |
| `S4_M15_SESSION_BREAK_RETEST` | +1 Bar Delay | 148 | 0.61 | 41.89% | 1.230 | +0.1499 | +22.19 | 19.47 | 6 |
| `S5_M5_SWEEP_RECLAIM_SCALP` | Normal | 116 | 0.48 | 36.21% | 0.936 | -0.0436 | -5.06 | 13.05 | 10 |
| `S5_M5_SWEEP_RECLAIM_SCALP` | +1 Bar Delay | 111 | 0.46 | 37.84% | 1.034 | +0.0238 | +2.64 | 17.56 | 6 |

### Out-of-Sample (`241` Active Days, `>= 2026-02-06`)

| Strategy Sleeve | Mode | Trades | Sig/Day | Win % | Profit Factor | Expectancy (R) | Net (R) | Max DD (R) | Max Loss Streak |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`S1_M5_DISP_ACTIVE` (Baseline)** | Normal | 263 | 1.09 | 38.40% | **1.040** | **+0.0234** | **+6.16** | 18.38 | 9 |
| `S1_M5_DISP_ACTIVE` | +1 Bar Delay | 263 | 1.09 | 36.88% | 0.968 | -0.0189 | -4.97 | 18.94 | 9 |
| `S2_M5_EMA_PULLBACK` | Normal | 681 | 2.83 | 34.65% | 0.914 | -0.0611 | -41.62 | 49.02 | 9 |
| `S2_M5_EMA_PULLBACK` | +1 Bar Delay | 649 | 2.69 | 36.52% | 0.889 | -0.0784 | -50.90 | 61.07 | 9 |
| `S3_M5_RANGE_MEAN_REV` | Normal | 473 | 1.96 | 37.00% | 0.855 | -0.1033 | -48.85 | 61.51 | 15 |
| `S3_M5_RANGE_MEAN_REV` | +1 Bar Delay | 432 | 1.79 | 39.12% | 0.844 | -0.1105 | -47.71 | 51.92 | 13 |
| `S4_M15_SESSION_BREAK_RETEST` | Normal | 144 | 0.60 | 36.81% | 0.975 | -0.0170 | -2.44 | 17.52 | 9 |
| `S4_M15_SESSION_BREAK_RETEST` | +1 Bar Delay | 137 | 0.57 | 37.23% | 0.986 | -0.0093 | -1.27 | 17.30 | 8 |
| `S5_M5_SWEEP_RECLAIM_SCALP` | Normal | 184 | 0.76 | 32.61% | 0.817 | -0.1326 | -24.39 | 26.20 | 9 |
| `S5_M5_SWEEP_RECLAIM_SCALP` | +1 Bar Delay | 171 | 0.71 | 34.50% | 0.867 | -0.0945 | -16.17 | 18.42 | 8 |

---

## 3. Recent 40-Day Dataset (`105` Active Days)

| Strategy Sleeve / Portfolio | Trades | Sig/Day | Win % | Profit Factor | Expectancy (R) | Net (R) | Max DD (R) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`S1_M5_DISP_ACTIVE` (Baseline)** | 118 | 1.12 | 44.07% | **1.334** | **+0.1780** | **+21.01** | **8.00** |
| `S1_M5_DISP_ACTIVE` (`+1 Bar Delay`) | 118 | 1.12 | 42.37% | 1.051 | +0.0274 | +3.23 | 15.15 |
| `S2_M5_EMA_PULLBACK` | 296 | 2.82 | 36.15% | 0.956 | -0.0312 | -9.25 | 28.85 |
| `S3_M5_RANGE_MEAN_REV` | 178 | 1.70 | 33.15% | 0.712 | -0.2216 | -39.45 | 47.35 |
| `S4_M15_SESSION_BREAK_RETEST` (`Normal` / `+1 Bar`) | 58 / 55 | 0.55 / 0.52 | 39.66% / 40.00% | **1.093 / 1.197** | **+0.0615 / +0.1308** | +3.57 / +7.19 | 10.06 / 9.03 |
| `S5_M5_SWEEP_RECLAIM_SCALP` | 78 | 0.74 | 35.90% | 0.925 | -0.0517 | -4.03 | 16.68 |
| `PORTFOLIO_A_ACTIVE_SESSION_4SLEEVE` | 550 | 5.24 | 38.18% | 1.031 | +0.0205 | +11.29 | 38.26 |
| `PORTFOLIO_B_ALL_5_SLEEVES` | 728 | 6.93 | 36.95% | 0.944 | -0.0387 | -28.16 | 62.87 |

---

## 4. Combined Portfolio Summary (IS / OOS / Recent-40D)

| Portfolio | Slice | Trades | Sig/Day | PF | Expectancy (R) | Net (R) | Max DD (R) |
|---|---|---:|---:|---:|---:|---:|---:|
| **`PORTFOLIO_A` (`S1+S2+S4+S5`)** | `18M IS` | 1,169 | 4.85 | 0.936 | -0.0443 | -51.77 | 76.83 |
| **`PORTFOLIO_A` (`S1+S2+S4+S5`)** | `18M OOS` | 1,272 | 5.28 | 0.928 | -0.0490 | -62.30 | 83.81 |
| **`PORTFOLIO_B` (`All 5 Sleeves`)** | `18M IS` | 1,592 | 6.61 | 0.890 | -0.0776 | -123.56 | 144.24 |
| **`PORTFOLIO_B` (`All 5 Sleeves`)** | `18M OOS` | 1,745 | 7.24 | 0.908 | -0.0637 | -111.15 | 122.80 |

---

## 5. Key Takeaways for Research Roadmap
1. **`S1_M5_DISP_ACTIVE` retains the only consistent OOS edge (`+0.0234R` OOS, `+0.1780R` Recent-40D)**, and its 40% limit retrace entry materially outperforms market-chasing `+1 bar` delayed entry (`PF 1.301 -> 0.984` IS, `1.040 -> 0.968` OOS).
2. **`S4_M15_SESSION_BREAK_RETEST` warrants isolated shadow R&D** (`+0.0432R` IS, `+0.0615R` Recent-40D, resilient to `+1 bar` delay), whereas `S2`, `S3`, and `S5` dilute expectancy under realistic Gold friction (`~$0.67/round-trip`).
3. Rather than adding weak high-frequency signals, Shadow AI should focus on **vetoing marginal/late/counter-regime `S1` signals** without cutting valid winners.
