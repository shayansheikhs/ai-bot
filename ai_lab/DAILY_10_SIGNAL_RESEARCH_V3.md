# Daily 10-Signal Feasibility Research V3 (Non-Overlapping Walk-Forward)

**Generated:** `2026-12-04T16:59:01Z` (`ai_lab/logs/daily_10_signal_v3.json`)
**Anti-Leakage Split Design (Zero Date Overlap):**
- **`IS_TRAIN`**: `2025-05-01 -> 2026-02-05` (`241` active days)
- **`OOS_WALK_1`**: `2026-02-06 -> 2026-08-01` (`150` active days)
- **`OOS_WALK_2`**: `2026-08-02 -> 2026-11-15` (`90` active days)
- **`STRICTLY_UNSEEN_HOLDOUT`**: `2026-11-16 -> 2026-12-01` (`14` active days — `0%` overlap with `18M` CSV; untouched by prior studies)

---

## 1. Individual Strategy Walk-Forward Results (Tested Independently BEFORE Combination)

| Strategy Sleeve | `IS_TRAIN` (`241d`) Sig/d / PF / Net | `OOS_WALK_1` (`150d`) Sig/d / PF / Net | `OOS_WALK_2` (`90d`) Sig/d / PF / Net | `UNSEEN` (`14d`) Sig/d / PF / Net |
|---|---|---|---|---|
| **`S1_M5_DISP_ACTIVE`** *(Frozen v4.1)* | `0.73` / **1.301** / `+26.93R` | `1.06` / 0.937 / `-6.09R` | `1.16` / **1.219** / `+12.25R` | `1.29` / **2.267** / `+8.81R` |
| **`V2_M5_DISP_CONT_STRUCTURAL`** *(Research #1)* | `0.67` / **1.073** / `+7.53R` | `0.75` / **1.221** / `+15.02R` | `0.82` / 0.997 / `-0.15R` | `0.86` / **1.975** / `+5.77R` |
| `V3_VOL_ADAPTIVE_ENTRY` *(IS Pass, OOS Fail)* | `0.49` / 1.062 / `+4.83R` | `0.65` / 0.786 / `-15.46R` | `0.63` / 0.814 / `-7.89R` | `0.79` / 0.683 / `-2.70R` |
| `V3_EARLY_MOMENTUM_CONT` | `1.54` / 0.985 / `-3.69R` | `1.40` / 0.996 / `-0.58R` | `1.77` / 1.127 / `+13.15R` | `1.21` / 2.514 / `+11.11R` |
| `V3_NY_OPEN_SESSION` | `0.94` / 0.796 / `-33.28R` | `0.90` / 1.308 / `+24.94R` | `0.88` / 1.181 / `+8.82R` | `1.07` / 1.569 / `+4.89R` |
| `V3_LONDON_OPEN_SESSION` | `0.27` / 0.575 / `-23.20R` | `0.23` / 0.918 / `-2.04R` | `0.30` / 1.163 / `+2.92R` | `0.29` / 5.257 / `+4.63R` |
| `V3_BREAKOUT_RETEST_LIMIT` | `1.26` / 0.760 / `-54.07R` | `1.30` / 0.949 / `-6.92R` | `1.23` / 0.884 / `-9.09R` | `1.57` / 1.313 / `+4.02R` |
| `V3_LIQUIDITY_SWEEP_REV` | `0.09` / 0.495 / `-9.32R` | `0.10` / 0.267 / `-10.37R` | `0.12` / 1.409 / `+2.78R` | `0.14` / 0.000 / `-2.27R` |

---

## 2. Portfolio Combination (IS-Qualified Sleeves Only, Exposure `max_conc = 1` vs `2`)

Combining only sleeves passing `IS_TRAIN` (`S1_M5_DISP_ACTIVE`, `V2_M5_DISP_CONT_STRUCTURAL`, `V3_VOL_ADAPTIVE_ENTRY`):

| Window | `conc=1` N / Sig/d / PF / Net R / MaxDD | `conc=2` N / Sig/d / PF / Net R / MaxDD |
|---|---|---|
| `IS_TRAIN` (`241d`) | `321` / `1.33` / **1.130** / `+24.59R` / `17.92R` | `437` / `1.81` / **1.127** / `+33.20R` / `29.06R` |
| `OOS_WALK_1` (`150d`) | `236` / `1.57` / 0.947 / `-7.87R` / `17.98R` | `348` / `2.32` / 0.983 / `-3.68R` / `25.02R` |
| `OOS_WALK_2` (`90d`) | `159` / `1.77` / 0.930 / `-7.10R` / `22.68R` | `221` / `2.46` / **1.094** / `+12.75R` / `17.35R` |
| **`STRICTLY_UNSEEN_HOLDOUT`** (`14d`) | `24` / `1.71` / **1.744** / `+8.37R` / `2.52R` | `36` / `2.57` / **1.829** / `+14.20R` / `3.73R` |

*Note:* Notice how `V3_VOL_ADAPTIVE_ENTRY` dragged down `OOS_WALK_1` inside the 3-sleeve pool; keeping only `S1 + V2_M5_DISP_CONT_STRUCTURAL` leaves a cleaner 2-sleeve complement (`~1.8–2.1` sig/d).

---

## 3. Parameter Sensitivity (`IS_TRAIN` Only) & Transaction Cost Stress (`OOS_WALK_1`)

- **`V2_M5_DISP_CONT_STRUCTURAL` 9-Cell Sensitivity Grid (`IS_TRAIN`):** All `9/9` combinations (`body_atr` in `{0.20, 0.25, 0.30}` × `retrace` in `{0.30, 0.40, 0.50}`) achieved positive expectancy (`PF 1.071 – 1.186`, `+5.43R – +23.18R`, `MaxDD 10.39R – 17.88R`). Zero fragile parameter peak.
- **Transaction Cost Stress Test on `OOS_WALK_1` (`V2_M5_DISP_CONT_STRUCTURAL`):**
  - `1.0x` cost: `PF 1.221 (+15.02R)`
  - `1.5x` cost: `PF 1.173 (+12.04R)`
  - **`2.0x` cost:** **`PF 1.127 (+9.06R)`** (robust to doubled friction).

---

## 4. Genuine M1 Microstructure Feasibility (`gold-fix/data/biquote_archive/xauusd_m1.csv`)

- **Available Closed M1 Bars:** **`708` bars** (`2026-12-03T17:33:00Z .. 2026-12-04T16:52:00Z` = **`23.32 hours`**).
- **Economic Ratio:** Average M1 range is **`$2.749`**, meaning typical `$0.51` M1 round-trip cost (`$0.14` Biquote spread + `$0.37` slippage/comm) consumes **`18.6%`** of the average 1-minute candle range (`multi_month_backtest_feasible = False`).
- **Verdict on 8–12 Signals/Day:** Remains **unqualified** cleanly at `~2.3–2.6` signals/day across IS-qualified portfolios. Production stays strictly frozen at `v4.1 SCALPER_ONLY`.
