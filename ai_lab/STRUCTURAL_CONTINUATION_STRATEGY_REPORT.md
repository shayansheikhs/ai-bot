# Deep Investigation Report: `V2_M5_DISP_CONT_STRUCTURAL`

**Generated (UTC):** `2026-12-04T21:01:30Z`  
**Script & Evidence:** [research_v2_structural_deep.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/research_v2_structural_deep.py) | [v2_structural_deep.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/v2_structural_deep.json)  
**Research Status:** Isolated in `ai_lab/` (`Track E` live paper-testing candidate ONLY — **NOT promoted to frozen `v4.1` production** until sufficient independent forward trades close).

---

## 1. Non-Overlapping Multi-Window Summary & Portfolio Diversification (`S1 + V2`)

| Window | Active Days | V2 N | Win Rate | PF (`FINITE`) | Net R | Max DD R | Daily Corr w/ `S1` | Combined `S1+V2` (`conc=1`) | Combined `S1+V2` (`conc=2`) |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `IS_TRAIN` (`2025-05-01..2026-02-05`) | 241 | 162 | `40.12%` | `1.073` | `+7.53R` | `16.02R` | `+0.1852` | PF `1.182` (`+28.87R`) | PF `1.179` (`+34.45R`, DD `20.52R`) |
| `OOS_WALK_1` (`2026-02-06..2026-08-01`) | 150 | 113 | `39.82%` | **`1.221`** | **`+15.02R`** | `9.52R` | `+0.1764` | PF `1.063` (`+7.66R`) | PF `1.054` (`+8.92R`, DD `17.58R`) |
| `OOS_WALK_2` (`2026-08-02..2026-11-15`) | 90 | 74 | `35.14%` | `0.997` | `-0.15R` | `17.84R` | **`+0.0989`** | PF `1.084` (`+6.86R`) | PF `1.114` (`+12.10R`, DD `21.09R`) |
| `STRICTLY_UNSEEN_HOLDOUT` (`11-16..12-01`) | 14 | 12 | `50.00%` | **`1.975`** | `+5.77R` | `2.09R` | `+0.2542` | PF `1.942` (`+8.57R`) | PF **`2.133`** (`+14.57R`, DD `2.65R`) |
| `PROSPECTIVE_BIQUOTE` (`12-02..12-04`) | 2 | 0 | `None` | `UNDEFINED_INSUFFICIENT_DATA` | `+0.00R` | `0.00R` | `None` | — | — |

- **Low Return Correlation (`+0.099` to `+0.254`):** Because `V2` requires stronger body momentum (`>= 0.25 * ATR_1H`) within `07–17 UTC` and tighter swing stops, it generated **`+15.02R` PF `1.221`** during `OOS_WALK_1` while frozen `S1` lost `-6.09R` (`PF 0.937`), making **every single combined `S1+V2` window positive**.

---

## 2. Regime, Session, Entry Quality & Structural SL Findings (Pooled OOS `N = 199` Trades)

### 2.1 Market Regime Dependence (`ADX(1H)`, `ATR(1H)`, `H4/H1` Alignment)
| Dimension | Bucket | N | Win Rate | PF (`FINITE`) | Expectancy R | Net R | Max DD R |
|---|---|---:|---:|---:|---:|---:|---:|
| **ADX(1H)** | `ADX < 18` | 39 | `33.33%` | `0.960` | `-0.0267R` | `-1.04R` | `7.46R` |
| **ADX(1H)** | `ADX 18–25` *(transition chop)* | 60 | `30.00%` | `0.795` | `-0.1459R` | **`-8.75R`** | **`18.18R`** |
| **ADX(1H)** | **`ADX 25–35`** *(healthy trend)* | **52** | **`51.92%`** | **`2.007`** | **`+0.4996R`** | **`+25.98R`** | `8.73R` |
| **ADX(1H)** | `ADX > 35` | 48 | `39.58%` | `1.150` | `+0.0925R` | `+4.44R` | `6.44R` |
| **H4/H1** | **`ALIGNED` (`H4 == H1`)** | **115** | **`43.48%`** | **`1.374`** | **`+0.2183R`** | **`+25.10R`** | `12.75R` |
| **H4/H1** | `COUNTER_H4` (`H4 != H1`) | 84 | `32.14%` | `0.921` | `-0.0532R` | `-4.47R` | `21.41R` |
| **ATR(1H)** | `ATR < 12` / `12–18` / `18–25` / `>25` | 6 / 78 / 81 / 34 | `33.3% / 39.7% / 37.0% / 41.2%` | `0.88 / 1.22 / 1.05 / 1.39` | `-0.09 / +0.14 / +0.03 / +0.23` | `-0.51 / +10.64 / +2.76 / +7.74` | `3.2 / 9.4 / 9.2 / 7.3` |

### 2.2 Session Breakdown, SL Sizing & Root Cause of `OOS_WALK_2` Flattening (`-0.15R`)
- **Sessions (Pooled OOS):** `LONDON_07_11` (`N=69`, `PF 1.184`, `+7.84R`) and `LDN_NY_12_16` (`N=128`, `PF 1.188`, `+14.94R`) carry 100% of positive expectancy; `NY_17` had `N=2`, `0%` WR (`-2.15R`).
- **SL Placement & MFE/MAE:** Trades with wider structural stops **`SL > $12`** (`N=101`) achieved **`PF 1.396` (+22.52R, DD 8.81R)**, whereas mid-range tight stops **`SL $6–$12`** (`N=90`) suffered `PF 0.921` (`-4.95R`, DD `16.39R`) from routine noise sweeps. Avg MFE/MAE across windows: `1.29R–1.42R` vs `0.87R–0.95R`; `<=15m` early SL rate `8.11%–16.05%` (`25.0%` on tiny 12-trade holdout).
- **Root Cause of `OOS_WALK_2` (`-0.15R`):** Monthly split shows **`2026-08` (`N=20, PF 0.778, -3.31R`)** and **`2026-09` (`N=19, PF 0.841, -2.21R`)** suffered dense transition-chop (`ADX < 25`), before `2026-10` (`+1.49R, PF 1.084`) and `2026-11` (`+3.88R, PF 2.012`) recovered virtually all drawdown. Within `OOS_WALK_2`, `ADX 18–25` lost `-3.71R` (`PF 0.721`) while `ADX >= 25` gained **`+5.56R`**.

---

## 3. Parameter Stability & Transaction Cost Stress (`1.0x .. 2.5x`)

- **Parameter Stability Grid (`27` IS_TRAIN combinations: `body_atr` × `retrace_pct` × `rr_target`):** **`26 / 27` cells (`96.3%`) finished profitable (`PF > 1.0`)**, proving default `(0.25, 0.40, 2.0)` sits inside a wide flat plateau rather than an overfit peak.
- **Cost Sensitivity (`1.0x` -> `2.5x` Bid/Ask + `$0.37` friction):**
  - `IS_TRAIN`: `1.0x PF 1.073 (+7.53R)` -> `1.5x PF 1.005 (+0.53R)` -> `2.0x PF 0.942 (-6.47R)` -> `2.5x PF 0.883 (-13.46R)`
  - `OOS_WALK_1`: **`1.0x PF 1.221 (+15.02R)` -> `1.5x PF 1.173 (+12.04R)` -> `2.0x PF 1.127 (+9.06R)` -> `2.5x PF 1.083 (+6.08R)`**
  - `OOS_WALK_2`: `1.0x PF 0.997 (-0.15R)` -> `1.5x PF 0.947 (-2.74R)` -> `2.0x PF 0.901 (-5.33R)` -> `2.5x PF 0.857 (-7.92R)`
  - `UNSEEN_HOLDOUT`: `1.0x PF 1.975 (+5.77R)` -> `1.5x PF 1.895 (+5.44R)` -> `2.0x PF 1.820 (+5.11R)` -> `2.5x PF 1.748 (+4.79R)`
- **Promotion Decision:** Deploy `V2_M5_DISP_CONT_STRUCTURAL` inside **Track E (`E_V2_STRUCTURAL_RESEARCH`)** for ongoing live prospective verification; do **NOT** promote to production until `>= 30` independent forward trades verify OOS edge.
