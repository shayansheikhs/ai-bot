# Daily 10-Signal Feasibility Report

**Script:** [`ai_lab/final_6track_and_frequency_study.py`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_6track_and_frequency_study.py)  
**Machine-Readable Results:** [`ai_lab/final_results/six_track_comparison.json`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/six_track_comparison.json)

---

## 1. Executive Conclusion on the `8–12` Daily Signal Target

**Is a sustainable `8–12` high-accuracy (`65–80% WR`, `PF > 1.5`) signals/day target on XAU/USD M5 currently feasible without forcing low-quality setups?**  
**No — the historical out-of-sample evidence does NOT support `8–12` high-accuracy signals/day.**

As frequency rises from **`~0.5–0.8` signals/day** toward **`1–3`, `3–5`, `5–8`, and `8–12`/day**, three structural degradations occur consistently across `IS_TRAIN` (`241` active days) and `POOLED_OOS` (`291` active days):
1. **`IS_TRAIN` Expectancy Turns Negative:** Only the selective tier (`TIER_0`, `0.45 sig/day` IS / `0.67 sig/day` OOS) passes **both** `IS_TRAIN` (`PF=1.314, +11.55R`) and `POOLED_OOS` (`PF=1.165, +10.17R`). Every higher-frequency bucket drops `IS_TRAIN PF < 1.00` (`0.984` down to `0.925`, `-43.29R`).
2. **Transaction Cost Drag Explodes 12.9x:** Pooled OOS friction rises from **`5.51R`** (`TIER_0`) -> **`14.66R`** (`1–3/day`) -> **`27.12R`** (`3–5/day`) -> **`40.55R`** (`5–8/day`) -> **`71.12R`** (`8–12/day`).
3. **Drawdown Nearly Doubles/Triples:** Pooled OOS MaxDD grows from `15.20R` (`TIER_0`) -> `20.56R` (`3–5/day`) -> `29.73R` (`5–8/day`) -> **`37.23R`** (`8–12/day`), while SL hit rate rises `46.48% -> 47.92%` (`WR` stuck at `49.2%–50.1%`).

---

## 2. Re-Evaluation of Additional Strategy Families (`R5 + E4 + PARTIAL_BE`)

Before combining strategies into higher-frequency portfolios, every additional non-S1 family was re-tested with `R5_ANTI_EXHAUSTION_TRAP + E4_VOL_ADJUSTED_RETEST + PARTIAL_BE` under the strict gate (`IS N >= 30`, `IS PF >= 1.10`, `POOLED_OOS PF >= 1.15`):

| Non-S1 Sleeve | IS N / WR / PF / Net R | Pooled OOS N / WR / PF / Net R | Independent Qualification Verdict |
|---|---:|---:|---|
| `F05_M5_MOMENTUM_SCALP` | 118 / 51.69% / 0.990 / -0.53R | 163 / 50.31% / 1.109 / +8.56R | `REJECTED` (`IS PF < 1.10`, `OOS PF < 1.15`) |
| `F04_FVG_OB_RETEST` | 229 / 52.40% / 1.013 / +1.29R | 274 / 50.73% / 1.183 / +20.98R | `REJECTED` (`IS PF < 1.10`) |
| `F06_BREAKOUT_RETEST` | 69 / 43.48% / 0.604 / -16.72R | 82 / 54.88% / 1.176 / +6.24R | `REJECTED` (`IS PF=0.604`, regime unstable) |
| `F02_SMC_ICT_BOS_CHOCH` | 63 / 46.03% / 0.691 / -10.38R | 77 / 48.05% / 1.026 / +0.96R | `REJECTED` |
| `F07_LONDON_NY_SESSION` | 370 / 44.59% / 0.730 / -55.62R | 376 / 51.33% / 1.081 / +14.07R | `REJECTED` (`IS PF=0.730`) |
| `F09_RANGE_REVERSAL` | 30 / 50.00% / 0.960 / -0.52R | 18 / 50.00% / 1.009 / +0.08R | `REJECTED` |

Zero additional non-S1 sleeves satisfied **both** IS and OOS qualification thresholds simultaneously.

---

## 3. Deduplicated Daily Frequency Buckets (`IS_TRAIN` vs `POOLED_OOS`)

| Frequency Bucket | IS Sig/Day | IS Fills / WR / PF / Net R | OOS Sig/Day | OOS Fills / WR / SL% | OOS PF / Net R / MaxDD | OOS Cost Drag |
|---|---:|---:|---:|---:|---:|---:|
| **`TIER_0_PRECISION` (~0.5–0.7/d)** | 0.45 | 95 / **56.84%** / **1.314** / **+11.55R** | **0.67** | 142 / **52.11%** / **46.48%** | **1.165 / +10.17R / 15.20R** | **5.51R** |
| `TIER_1` (`1–3/day` target) | 1.32 | 268 / 49.25% / 0.984 / -1.98R | 1.68 | 361 / 50.14% / 45.98% | 1.069 / +11.20R / 16.40R | 14.66R |
| `TIER_2` (`3–5/day` target) | 2.37 | 498 / 49.80% / 0.997 / -0.76R | 2.96 | 647 / 49.77% / 46.52% | 1.061 / +18.02R / 20.56R | 27.12R |
| `TIER_3` (`5–8/day` target) | 3.45 | 737 / 50.61% / 0.989 / -3.66R | 4.02 | 902 / 49.22% / 47.12% | 1.034 / +13.93R / 29.73R | 40.55R |
| `TIER_4` (`8–12/day` target) | 5.63 | 1,207 / 49.71% / **0.925** / **-43.29R** | 6.15 | 1,371 / 49.60% / 47.92% | 1.026 / +16.63R / **37.23R** | **71.12R** |

*Note:* Higher-frequency multi-sleeve routing also cannot exceed `~6.15` non-duplicate setups/day on genuine M5 data without stacking correlated entries on the same impulse bar (or relaxing quality into negative-expectancy M1/noise setups, where `F11_M1_MICROSTRUCTURE` lost edge to `19.7%` cost-vs-range friction).

---

## 4. Highest Independently Supported Sustainable Daily Frequency

- **Highest Validated Sustainable Frequency on XAU/USD M5:** **`0.5–0.85` signals/day** (`~11–18` filled setups/month, i.e., `Track B / Track C / Track D`: `IS PF 1.368–1.572`, `POOLED_OOS PF 1.287–1.542`, `WR 54.09%–56.38%`, `MaxDD 6.74R–11.38R`, resilient even under `2.0x` transaction cost stress).
- Increasing daily frequency purely to meet a quota of `10` signals/day destroys risk-adjusted return (`PF -> 1.026`, `-43.29R` IS, `71.12R` friction).
