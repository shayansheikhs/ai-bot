# Entry-Time Snapshot Stop-Loss Root-Cause Investigation Report

**Generated UTC:** `2026-12-04T17:16:17Z` (`ai_lab/sl_investigator.py` -> `ai_lab/logs/entry_time_sl_investigations.json`)
**Live Forward Test Closed SL Trades:** `0` (`fwd_20261203_233538_40c8b9`) — investigated on `5` real `18M_OOS` `S1_M5_DISP_ACTIVE` losing trades with **distinct immutable entry-time vs. exit-time snapshots**.

---

## 1. Entry-Time vs. Exit-Time Snapshot Separation (`5/5` Verified)

Phase 2 evaluated mixed trade metrics and allowed the small 1.5B model to misclassify valid `BUY` stops as `SOFTWARE_DEFECT` or `DATA_QUALITY_ISSUE`. Phase 3 separates four immutable snapshots per trade (`setup_snapshot`, `approval_snapshot`, `entry_fill_snapshot`, `exit_snapshot`) and enforces `deterministic_pre_audit(...)` + `verify_ai_claim_against_facts(...)` BEFORE accepting any defect label.

| Trade Ref (`18M_OOS`) | Entry-Time Setup (`H4/H1`, `RVOL`, `SL/ATR`) | Exit-Time Snapshot (`Exit Close`, `Exit H1`, `Hold Min`) | Net R | Det Pre-Audit & Cross-Check | Grounded Classification |
|---|---|---|---|---|---|
| `OOS_S1_20260210_1330_BUY` | `BULL/BULL`, `1.30x`, `0.63x` (`spread=$0.30`) | `5030.18`, `BULL`, `75.0m` | `-1.037R` | `geom=True, data=True` (`cross_ok=True`) | **`NORMAL_TRADING_VARIANCE`** |
| `OOS_S1_20260211_1040_BUY` | `BULL/BULL`, `1.38x`, `0.94x` (`spread=$0.30`) | `5068.39`, `BULL`, `120.0m` | `-1.030R` | `geom=True, data=True` (`cross_ok=True`) | **`NORMAL_TRADING_VARIANCE`** |
| `OOS_S1_20260212_1720_BUY` | `BULL/BULL`, `1.70x`, `0.92x` (`spread=$0.30`) | `4937.98`, **`BEAR`**, `40.0m` | `-1.019R` | `geom=True, data=True` (`cross_ok=True`) | **`NORMAL_TRADING_VARIANCE`** |
| `OOS_S1_20260212_1835_BUY` | `BULL/BEAR`, `1.32x`, `0.83x` (`spread=$0.30`) | `4894.95`, `BEAR`, `265.0m` | `-1.021R` | `geom=True, data=True` (`cross_ok=True`) | **`NORMAL_TRADING_VARIANCE`** |
| `OOS_S1_20260213_1410_BUY` | `BULL/BEAR`, `1.20x`, `0.77x` (`spread=$0.30`) | Exit close recorded (`30.0m` hold) | `-1.027R` | `geom=True, data=True` (`cross_ok=True`) | **`NORMAL_TRADING_VARIANCE`** |

---

## 2. Honest Model Execution & Structural Findings

- **Model Timeout Observation (`qwen2.5:3b` @ `90s` timeout):** `2/5` investigations (`02/11`, `02/12 17:20`) finished within 90s via **`OLLAMA_LIVE`** (`3–4` tool calls, `6.91–7.59 tok/s`), whereas `3/5` exceeded 90s multi-turn CPU latency (`139–148 s`) and triggered automatic fail-closed fallback (`DETERMINISTIC_SHADOW_ENGINE`).
- **H1 Transition Vulnerability Highlight:** On `2026-02-12 17:20Z` (`40.0m` hold), `entry H1` was `BULL`, flipped to `BEAR` by exit; `2026-02-12 18:35Z` & `2026-02-13 14:10Z` entered `BUY` with `H4=BULL` during `H1=BEAR` counter-pullbacks.
- **Safety Posture:** `auto_modify_production = False` enforced across all `5/5` audits; zero frozen `v4.1` rules altered after SL hits.
