# Live Scanner 18-Month Quantitative Research Report (Dukascopy XAUUSD M5)

- **Dataset:** `data/xauusd-m5-bid-2025-05-01-2026-11-16.csv` (`109,656` non-flat M5 bars, `36,554` M15, `9,143` H1, `2,472` H4)
- **Simulation Rules (Zero Lookahead):** Strictly completed M15/H1/H4 candles at every M5 step, conservative SL-first bar checks, `$0.30` spread deducted on every trade, `MAX_OPEN_POSITIONS = 1`.
- **Walk-Forward Split:** **H1 (In-Sample: first 50% ~May 2025–Feb 2026)** vs **H2 (Out-of-Sample: second 50% ~Feb 2026–Nov 2026)** + **4 Quarters (`Q1–Q4`)** + **1-Bar Feed-Lag Stress Test** (modeling live Dukascopy ~1–4m web feed delay).

---

## 1. Baseline vs Final v3.0 Strategy Comparison

| Strategy Variant | Trades (N) | Win % | Profit Factor | Total R | Avg R / Trade | Max DD (R) | H1 (IS) PF | H2 (OOS) PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline (v2.0/v2.1 Symmetric)** | 1,444 | 36.2% | 1.07 | +49.31R | +0.034R | 31.02R | 1.09 (+13.66R) | 1.06 (+35.65R) |
| **Round 1C (Retrace 40% + RVOL >= 1.2)** | 430 | 39.3% | 1.34 | +64.30R | +0.150R | 17.92R | 1.32 (+25.66R) | 1.34 (+38.64R) |
| **Round 3 (#08 BE OFF + Fixed 1.5R)** | 352 | 44.9% | 1.41 | +77.78R | +0.221R | 15.39R | 1.37 (+30.08R) | 1.43 (+47.71R) |
| **v3.0 Winner (`E5`): Pruned Triggers + Retrace 40% + RVOL >= 1.2 + SwingReject + Runner (60%@1.5R BE, 40%@2.5R)** | **376** | **47.6%** | **1.37** | **+70.71R** | **+0.188R** | **16.13R** | **1.41 (+26.21R)** | **1.36 (+44.50R)** |
| **v3.0 under 1-Bar Feed-Lag Stress Test (`E6`)** | **354** | **48.0%** | **1.37** | **+65.13R** | **+0.184R** | **13.43R** | **1.30 (+18.02R)** | **1.40 (+47.11R)** |

### v3.0 Quarterly & Directional Consistency (`E5`)
- **Q1:** `N = 94` | `Win = 43.6%` | `PF = 1.25` | `+12.06R` | `Max DD = 10.14R`
- **Q2:** `N = 94` | `Win = 48.9%` | `PF = 1.42` | `+19.09R` | `Max DD = 9.73R`
- **Q3:** `N = 94` | `Win = 52.1%` | `PF = 1.62` | `+27.67R` | `Max DD = 9.20R`
- **Q4:** `N = 94` | `Win = 45.7%` | `PF = 1.23` | `+11.90R` | `Max DD = 9.74R`
- **BUY Side:** `N = 187` | `Win = 43.3%` | `PF = 1.20` | `+19.73R`
- **SELL Side:** `N = 189` | `Win = 51.9%` | `PF = 1.56` | `+50.98R`

---

## 2. Key Empirical Findings (What Worked vs What Bled)

### Triggers Removed (Were Bleeding Money)
1. **`CLIMACTIC_V_BUY` (Unconstrained Reversal):** `N = 74`, `Win = 25.7%`, `PF = 0.79`, **`-7.74R`** (`H2 PF = 0.69`). Counter-trend knife catching against 4H BEAR without extreme exhaustion + absorption loses money.
2. **`M5_SWEEP_SELL` / `M5_SWEEP_BUY`:** Single 5-minute pin-bar wicks (`N = 521`, `PF = 1.00`, **`-0.57R`**, `H2 PF = 0.88`, `DD = 28.86R`) are market noise.
3. **`STAIR_STEP_BUY`:** Slow 3-bar grinding rallies (`Win = 33.9%`, `PF = 0.84`, **`-6.27R`**) pull back too deeply in Gold, unlike cascades (`STAIR_STEP_SELL`: `Win = 50.0%`, `PF = 1.50`, `+7.69R`).

### Proven Edge Drivers Kept in v3.0
1. **ATR-Scaled Triggers + `RVOL(M15) >= 1.2` + `4H Trend` Alignment:** Filters out dead sideways chop (`B3` pushed `H2 PF` from `1.15` to `1.40` and cut DD `23.24R -> 15.98R`).
2. **40% Pullback Retrace Entry (`LIMIT`, 5 M5 bars expiry):** Instead of chasing market closes after a 4m web-feed delay, waiting for a `40%` pullback inside the displacement candle lifts win rate to **`47.6%–48.0%`** and holds **`PF = 1.37`** even under 1-bar feed lag (`E6`).
3. **True 6-Bar Swing SL + Reject Chased Trades (`0.75x – 1.65x ATR`):** Never shrinks SL inside a swing high (`v2.0/v2.1` bug fixed). If the true swing extreme exceeds `1.65x ATR`, reject the setup instead of placing a tight SL that gets wicked out.
4. **No Premature Early Break-Even (`be_r=None`, move SL to Entry only AFTER TP1 @ `+1.5R`):** Moving SL to BE at `+1.0R` choked winners and capped PF (`1.34` vs `1.37–1.41`). Taking `60%` profit at `+1.5R`, shifting SL to Entry, and riding `40%` to `+2.5R` gives `47.6%` wins, `PF = 1.37`, and `+70.71R`.
