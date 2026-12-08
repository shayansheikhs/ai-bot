# Production Configuration Comparison (Scalper Only vs Coordinator Only vs Combined)

- **Generated (UTC):** `2026-12-03T21:28:17Z` | **Replay Cache Manifest:** `VERIFIED`
- **Identical Assumptions:** Same Dukascopy 18m (`516.8d` tested / `564.0d` cal) & 40d datasets, same 288-bar embargo Train/Val/Frozen Holdout splits, shared `MAX_OPEN_POSITIONS=1` exposure, Base (`$0.30/$0.60+$0.15+$0.07`), `1.5x` Stress, `2.5x` Harsh Stress.

## 1. Full Historical & Frozen Out-of-Sample Comparison
| Config | Filled | Win% | Full PF | Net R | MaxDD | Ret/DD | Frozen Holdout N / PF / Net R | Holdout Ret/DD | 1.5x Stress Net R (PF) | 2.5x Harsh Net R | MC 95% DD / P(Loss) | OOS Risk Score |
|---|---:|---:|---:|---:|---:|---:|---|---:|---|---:|---|---:|
| **A. Scalper Only (S1_M5_DISP_ACTIVE)** | 626 | 47.0% | 1.21 | +71.45R | 22.84R | 3.13 | 151 / 1.22 / +17.74R | 2.15 | +60.06R (1.18) | +38.08R | 31.71R / 0.5% | **7.11** |
| **B. Main Coordinator Only (Track A)** | 138 | 42.0% | 1.16 | +12.26R | 10.0R | 1.23 | 32 / 0.84 / -3.22R | -0.32 | +10.11R (1.13) | +5.94R | 24.27R / 21.2% | **-999.0** |
| **C. Combined Portfolio (Track A + Track B)** | 664 | 45.9% | 1.19 | +69.10R | 22.88R | 3.02 | 158 / 1.23 / +19.45R | 1.96 | +57.22R (1.16) | +34.29R | 34.29R / 1.6% | **6.66** |

## 2. Recent Out-of-Sample Windows (`RECENT_40D` & Frozen Holdout Stress)
| Config | Recent 30d N / PF / Net R | Recent 7d N / PF / Net R | Frozen Holdout 1.5x Stress N / PF / Net R |
|---|---|---|---|
| A. Scalper Only (S1_M5_DISP_ACTIVE) | 51 / 1.55 / +12.56R | 15 / 0.29 / -8.80R | 151 / 1.18 / +14.74R |
| B. Main Coordinator Only (Track A) | 6 / 2.83 / +3.81R | 2 / 0.86 / -0.15R | 32 / 0.81 / -3.74R |
| C. Combined Portfolio (Track A + Track B) | 50 / 1.63 / +13.72R | 14 / 0.43 / -5.84R | 158 / 1.19 / +16.36R |

## 3. Selected Production Configuration
- **Winner:** **`A. Scalper Only (S1_M5_DISP_ACTIVE)`**
- **Rationale:** Selected by highest OOS risk-adjusted composite score (7.11), weighing Frozen Holdout 1.5x Stress Expectancy, Return/MaxDD, Holdout PF, and Monte Carlo P(Loss).
- **Unqualified Strategies:** All `RESEARCH` strategies remain disabled in `select_production_strategy()`.
