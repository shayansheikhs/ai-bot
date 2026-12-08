# Daily 10-Signal Feasibility Research V2

**Generated:** `2026-12-04T00:35:47Z` (`ai_lab/logs/daily_10_signal_v2.json`)
**Cost & Execution Model:** `$0.30` Active / `$0.60` Asian spread + `$0.15/side` slippage + `$0.07` commission, conservative SL-before-TP intrabar tie-breaker, plus `+1 bar` latency stress testing.

---

## 1. Genuine Biquote M1 Archive Inspection (Honest Data-Depth Disclosure)

- **File Inspected:** `gold-fix/data/biquote_archive/xauusd_m1.csv`
- **Available Closed M1 Bars:** **`357`** (`2026-12-03T17:33:00Z` -> `2026-12-04T00:31:00Z`) — span **`6.97 hours`**
- **Microstructure Observation:** Average M1 range = `$1.867`; clean M1 impulse bars (`body >= $1.20, eff >= 0.70`) observed = `70`.
- **Limitation Verdict:** **`multi_month_backtest_feasible = False`**. `6.97 hours` of genuine Biquote M1 data is insufficient for IS/OOS validation of an M1 scalper. No synthetic M1 history is fabricated; the live forward-test daemon continues archiving genuine closed M1 bars into `gold_desk.db` and `xauusd_m1.csv`.

---

## 2. Multi-Strategy V2 Backtest Across `18M_IS`, `18M_OOS`, and `RECENT_40D`

| Strategy Sleeve / Portfolio | `18M_IS` Sig/d | `18M_IS` PF (Net R) | `18M_OOS` Sig/d | `18M_OOS` PF (Net R) | `40D` Sig/d | `40D` PF (Net R) | `+1 Bar` OOS PF |
|---|---:|---|---:|---|---:|---|---:|
| **`S1_M5_DISP_ACTIVE` (Frozen Baseline)** | 0.73 | **1.301 (+26.93R)** | 1.09 | **1.040 (+6.16R)** | 1.12 | **1.334 (+21.01R)** | 0.968 (-4.97R) |
| **`V2_M5_DISP_CONT_STRUCTURAL`** | 0.67 | **1.073 (+7.53R)** | 0.78 | **1.126 (+14.86R)** | 0.79 | **1.052 (+2.86R)** | 0.947 (-6.10R) |
| `V2_NY_MOMENTUM_PULLBACK` | 0.96 | 0.791 (-35.45R) | 0.88 | 1.198 (+26.32R) | 0.90 | 1.294 (+16.93R) | 1.105 (+13.36R) |
| `V2_BREAKOUT_ANTICIPATION_LIMIT` | 0.34 | 0.827 (-10.24R) | 0.37 | 0.989 (-0.69R) | 0.44 | 1.220 (+6.37R) | 0.834 (-9.88R) |
| `V2_LONDON_SWEEP_RECLAIM` | 0.36 | 0.792 (-13.93R) | 0.42 | 0.646 (-29.03R) | 0.42 | 0.560 (-16.34R) | 0.709 (-21.80R) |
| `V2_VOL_ADAPTIVE_PULLBACK` | 1.90 | 0.920 (-25.72R) | 1.70 | 0.933 (-18.80R) | 1.92 | 0.872 (-18.11R) | 0.901 (-27.50R) |
| `V2_REGIME_ADAPTIVE_ROUTER` | 1.76 | 1.009 (+2.35R) | 1.90 | 0.998 (-0.63R) | 1.95 | 1.123 (+15.65R) | — |
| `COMBINED_CORE_3_SLEEVES` | 1.77 | 1.079 (+20.53R) | 2.29 | 0.977 (-8.00R) | 2.33 | 1.048 (+7.52R) | — |
| `COMBINED_ALL_6_V2_SLEEVES` | 4.96 | 0.937 (-50.88R) | 5.24 | 0.999 (-1.17R) | 5.60 | 1.033 (+12.71R) | — |

---

## 3. Honest Empirical Findings

1. **`TARGET_8_12_ACHIEVABLE = False`:** Even combining all 6 V2 sleeves yields `5.24` signals/day OOS at essentially breakeven before growth (`PF 0.999, -1.17R`) because Asian sweeps (`LONDON_SWEEP_RECLAIM` `PF 0.646 OOS`), generic volatility pullbacks (`0.933 OOS`), and premature range breakouts cannot consistently clear `$0.67/trade` round-trip Gold friction.
2. **One Promising Research Candidate Discovered:** `V2_M5_DISP_CONT_STRUCTURAL` (using structural 6-bar swing stop-loss + 40% retrace limit entry during 07–17 UTC overlap) was **positive across every single split**: `18M_IS PF 1.073 (+7.53R)`, `18M_OOS PF 1.126 (+14.86R)`, `RECENT_40D PF 1.052 (+2.86R)` (~`0.75` signals/day). Notice also how sensitive displacement entries are to limit fills (`+1 bar` chasing drops OOS PF to `0.947`).
3. **Production Posture Unchanged:** Keep frozen **`v4.1 SCALPER_ONLY` (`S1_M5_DISP_ACTIVE`)** in production; keep `8–12` daily signals strictly as an R&D ceiling subject to genuine multi-month M1 archive accumulation rather than forcing weak entries.
