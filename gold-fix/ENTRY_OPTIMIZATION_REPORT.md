# Entry Optimization Report

**Script:** [`ai_lab/final_entry_optimization.py`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_entry_optimization.py)  
**Trade-Level Export:** [`ai_lab/final_results/entry_optimization_trades.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/entry_optimization_trades.csv)  
**Full Comparison JSON:** [`ai_lab/final_results/entry_optimization_summary.json`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/entry_optimization_summary.json)

---

## 1. Methodology

All 6 required entry mechanisms were evaluated on the **exact same signal triggers** (never widening SL; fixed structural SL boundary preserved), across both unfiltered `FROZEN_S1_PARTIAL_BE` (`328` IS triggers / `557` OOS triggers) and IS-refined `R5_FILTERED_PARTIAL_BE` (`125` IS triggers / `195` OOS triggers):
1. `E1_EXISTING_LIMIT`: Retrace `0.40 * body` inside signal bar (4-bar limit expiry)
2. `E4_VOL_ADJUSTED_RETEST`: Shallow `min(0.30 * atr5, 0.25 * body)` limit retest (4-bar expiry)
3. `E2_CONFIRMED_MARKET`: Next-bar open fill (`100%` fill rate)
4. `E5_STRUCTURAL_PULLBACK`: Deep `0.65 * body` FVG/structure pullback (5-bar expiry)
5. `E3_BREAKOUT_CONTINUATION`: Stop-order continuation above/below signal extreme (`+/- $0.10`, 3-bar expiry)
6. `E6_EARLY_MOMENTUM`: Micro-pullback `0.12 * body` limit (2-bar expiry)

---

## 2. Results on Unfiltered `FROZEN_S1_PARTIAL_BE` Triggers

| Entry Method | IS Fills / Sigs (Fill%) | IS WR / PF / Net R | Pooled OOS Fills / Sigs (Fill%) | OOS Missed Winners | OOS WR / SL% / PF | OOS Net R / MaxDD | Unseen (`N`, PF) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `E1_EXISTING_LIMIT` | 222/328 (67.68%) | 52.70% / 1.106 / +10.11R | 402/557 (72.17%) | 92 | 51.00% / 45.77% / 1.071 | +12.46R / 15.43R | `28` / 1.864 |
| **`E4_VOL_ADJUSTED_RETEST`** | **285/328 (86.89%)** | **51.58% / 1.172 / +20.08R** | **476/557 (85.46%)** | **39** | **50.84% / 44.33% / 1.074** | **+15.38R / 20.82R** | **`31` / 2.299** |
| `E2_CONFIRMED_MARKET` | 328/328 (100.0%) | 51.22% / 1.154 / +20.04R | 557/557 (100.0%) | 0 | 49.37% / 44.70% / 1.020 | +4.85R / 27.74R | `40` / 2.190 |
| `E5_STRUCTURAL_PULLBACK` | 171/328 (52.13%) | 46.78% / 0.844 / -12.86R | 351/557 (63.02%) | **143** | 51.00% / 46.72% / 1.065 | +10.26R / 15.23R | `23` / 1.970 |
| `E3_BREAKOUT_CONTINUATION` | 288/328 (87.80%) | **53.12% / 1.222 / +23.88R** | 481/557 (86.36%) | 6 | 46.57% / 46.15% / **0.943** | **-12.43R** / 36.27R | `35` / 1.985 |
| `E6_EARLY_MOMENTUM` | 287/328 (87.50%) | 50.87% / 1.108 / +12.81R | 503/557 (90.31%) | 32 | 48.91% / 45.73% / 1.037 | +8.20R / 25.72R | `34` / 2.108 |

---

## 3. Results on SL-Filtered `R5_FILTERED_PARTIAL_BE` (`Track B` vs `Track C`)

| Entry Method | IS Fills / Sigs (Fill%) | IS WR / PF / Net R | Pooled OOS Fills / Sigs (Fill%) | OOS Missed Winners | OOS WR / SL% / PF | OOS Net R / MaxDD | Unseen (`N`, PF) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `E1_EXISTING_LIMIT` (`Track B`) | 86/125 (68.80%) | **59.30%** / 1.368 / +12.11R | 136/195 (69.74%) | 32 | **54.41%** / 44.85% / **1.314** | +18.28R / 14.28R | `7` / 3.584 |
| **`E4_VOL_ADJUSTED_RETEST` (`Track C`)** | **109/125 (87.20%)** | 57.80% / **1.376** / **+15.41R** | **159/195 (81.54%)** | **19** | 54.09% / **44.03%** / 1.287 | **+18.97R / 11.38R** | **`7` / 3.603** |
| `E2_CONFIRMED_MARKET` | 125/125 (100.0%) | 56.00% / 1.315 / +14.58R | 195/195 (100.0%) | 0 | 50.77% / 46.15% / 1.146 | +11.92R / 19.10R | `8` / 4.354 |
| `E5_STRUCTURAL_PULLBACK` | 67/125 (53.60%) | 55.22% / 1.082 / +2.43R | 118/195 (60.51%) | **53** | 50.00% / 50.00% / 1.063 | +3.57R / 16.14R | `4` / 1.428 |
| `E3_BREAKOUT_CONTINUATION` | 111/125 (88.80%) | 54.05% / 1.184 / +7.71R | 175/195 (89.74%) | 2 | 49.71% / 46.86% / 1.068 | +5.18R / 16.92R | `7` / 7.753 |
| `E6_EARLY_MOMENTUM` | 111/125 (88.80%) | 57.66% / 1.269 / +11.83R | 172/195 (88.21%) | 14 | 52.91% / 44.77% / 1.219 | +15.85R / 13.05R | `7` / 3.614 |

---

## 4. Key Analytical Findings

1. **Why Deep Limit (`E1`) & Deep Pullback (`E5`) Underperform:** `E1` missed **`92` winning trades** on unfiltered `S1` (`32` on `R5`) and `E5` missed **`143` winners** (`52%`–`63%` fill rate). Only adverse reversals reliably reach deep limits (`E5` IS PF collapsed to `0.844` / `-12.86R`).
2. **Why `E3_BREAKOUT_CONTINUATION` Overfits IS:** `E3` topped `IS_TRAIN` (`PF=1.222, +23.88R`) but failed in `OOS_WALK_1` (`PF=0.816, -23.51R`) because buying breakouts beyond displacement extremes suffered stop-runs in choppy volatile spikes (`MaxDD=36.27R`).
3. **Why `E4_VOL_ADJUSTED_RETEST` Is the Clean Winner:**
   - Captures strong impulse moves without chasing peak extremes like `E2`/`E3`.
   - Raises `R5` fill rate from **`68.8% -> 87.2%` (IS)** and **`69.7% -> 81.5%` (OOS)** while cutting missed winners **`32 -> 19` (`-40.6%`)**.
   - Delivers highest IS Net R (`+15.41R`, `PF=1.376`), highest OOS Net R (`+18.97R`), lower OOS SL rate (`44.03%` vs `44.85%`), lower OOS MaxDD (`11.38R` vs `14.28R`), and stronger `FROZEN_UNSEEN` (`PF=3.603`) + `PROSPECTIVE_BIQUOTE` (`6/6` fills, `83.33%` WR, `+4.19R` on `S1`).
