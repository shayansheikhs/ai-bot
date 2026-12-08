# Daily 10-Signal Research V4 & Reproducible Experiment Registry Report

**Generated (UTC):** `2026-12-04T21:02:00Z`  
**Scripts & Registry Artifacts:**
- [research_10_signals_v4.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/research_10_signals_v4.py)
- [daily_10_signal_v4.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/daily_10_signal_v4.json)
- [experiment_registry.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/experiment_registry.py)
- [experiment_registry.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/experiment_registry.json)
- [data_archive_auditor.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/data_archive_auditor.py) | [data_archive_audit.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/data_archive_audit.json)

---

## 1. Executive Conclusion on Daily 10-Signal Frequency

1. **Do NOT Force 8–12 Daily Signals:** Testing six distinct M5 architectures across `482` historical active days (`241d` IS, `150d` OOS1, `90d` OOS2, `14d` strictly unseen holdout) plus `2` prospective Biquote days (`xauusd_m5.csv` + `xauusd_h1.csv`) proves that reaching `8–12` unique signals per day on M5 alone requires unqualified low-quality sleeves (e.g., `V4_LONDON_NY_ORB_CONTINUATION` `IS Net = -55.18R`, `V5_LIQUIDITY_SWEEP_REVERSAL` `-9.32R`, `V6_EARLY_DISPLACEMENT_M5` `-3.69R`), destroying in-sample edge.
2. **Sustainable Positive Frequency Achieved (`~1.46–2.36` / day):** Combining ONLY the `3` IS-qualified strategies (`PF >= 1.05 & N >= 30`: `S1_M5_DISP_ACTIVE`, `V2_M5_DISP_CONT_STRUCTURAL`, `V3_VOL_ADAPTIVE_ENTRY`) with deterministic regime routing (`V7_REGIME_ROUTED_CONC2`: `S1` always + `V2/V3` gated on `ADX >= 20`, `conc=2`) generated positive expectancy across **every single dataset** at **`1.46–2.36` signals/active day**.
3. **Genuine M1 Microstructure Scalping Deferred (`952` bars / `27.38h`):** Friction (`$0.51` active Bid/Ask+slippage) consumes **`19.3%`** of the average archived M1 bar range (`$2.639`), and `952` genuine bars (`27.38h`) remain far below multi-month backtest feasibility (`>= 20,000` bars required).

---

## 2. Individual Strategy Walk-Forward Screening Before Combination

Selection rule applied strictly on `IS_TRAIN` (`241d`) ONLY: **`PF >= 1.05` AND `N >= 30`**:

| Strategy | IS (`241d`) N / PF / Net R | IS Selected? | OOS1 (`150d`) N / PF / Net R | OOS2 (`90d`) N / PF / Net R | Strictly Unseen (`14d`) N / PF / Net R | Prospective Biquote (`2d`) |
|---|---|---|---:|---:|---:|---|
| `S1_M5_DISP_ACTIVE` *(Frozen Prod)* | `177 / 1.301 / +26.93R` | **YES** | `159 / 0.937 / -6.09R` | `104 / 1.219 / +12.25R` | `18 / 2.267 / +8.81R` | `2 / INF / +2.72R` |
| `V2_M5_DISP_CONT_STRUCTURAL` | `162 / 1.073 / +7.53R` | **YES** | `113 / 1.221 / +15.02R` | `74 / 0.997 / -0.15R` | `12 / 1.975 / +5.77R` | `0 / +0.00R` |
| `V3_VOL_ADAPTIVE_ENTRY` | `117 / 1.062 / +4.83R` | **YES** | `98 / 0.786 / -15.46R` | `57 / 0.814 / -7.89R` | `11 / 0.683 / -2.70R` | `0 / +0.00R` |
| `V4_LONDON_NY_ORB_CONTINUATION` | `300 / 0.754 / -55.18R` | **NO** | `173 / 1.211 / +22.80R` | `106 / 1.177 / +11.76R` | `19 / 1.982 / +9.52R` | `1 / INF / +0.01R` |
| `V5_LIQUIDITY_SWEEP_REVERSAL` | `22 / 0.495 / -9.32R` | **NO** | `15 / 0.267 / -10.37R` | `11 / 1.409 / +2.78R` | `2 / 0.000 / -2.27R` | `1 / 0.000 / -1.13R` |
| `V6_EARLY_DISPLACEMENT_M5` | `371 / 0.985 / -3.69R` | **NO** | `210 / 0.996 / -0.58R` | `159 / 1.127 / +13.15R` | `17 / 2.514 / +11.11R` | `2 / INF / +3.93R` |

---

## 3. Portfolio Combination (`conc=1`, `conc=2` & `V7_REGIME_ROUTED_CONC2`)

| Portfolio Configuration | `IS_TRAIN` (`241d`) | `OOS_WALK_1` (`150d`) | `OOS_WALK_2` (`90d`) | `STRICTLY_UNSEEN` (`14d`) | `PROSPECTIVE_BIQUOTE` (`2d`) |
|---|---|---|---|---|---|
| `qualified_unrouted_conc1` | `321` / `1.33/d` / PF `1.130` (`+24.59R`) | `236` / `1.57/d` / PF `0.947` (`-7.87R`) | `159` / `1.77/d` / PF `0.930` (`-7.10R`) | `24` / `1.71/d` / PF `1.744` (`+8.37R`) | `2` / `1.00/d` / `+2.72R` (`N<30`) |
| `qualified_unrouted_conc2` | `437` / `1.81/d` / PF `1.127` (`+33.20R`) | `348` / `2.32/d` / PF `0.983` (`-3.68R`) | `221` / `2.46/d` / PF `1.094` (`+12.75R`) | `36` / `2.57/d` / PF `1.829` (`+14.20R`) | `2` / `1.00/d` / `+2.72R` (`N<30`) |
| **`V7_REGIME_ROUTED_CONC2`** | **`351` / `1.46/d` / PF `1.152` (`+30.82R`, DD `21.93R`)** | **`290` / `1.93/d` / PF `1.062` (`+10.99R`, DD `24.02R`)** | **`187` / `2.08/d` / PF `1.179` (`+19.71R`, DD `14.07R`)** | **`33` / `2.36/d` / PF `1.903` (`+13.93R`, DD `3.13R`)** | `2` / `1.00/d` / `INFINITE_ZERO_LOSSES` (`+2.72R`, **`N<30` Insufficient**) |

*(Every configuration & dataset touch is persisted inside `ai_memory.db` table `experiment_registry` and [experiment_registry.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/experiment_registry.json) — `7` registered experiments.)*
