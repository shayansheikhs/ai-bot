# Shadow-Mode AI Verification Report

**Generated UTC:** `2026-12-04T00:09:09Z` (`ai_lab/logs/shadow_comparison.json`)
**Pytest Suite:** **`6 passed in 2.40s`** (`ai_lab/test_ai_lab.py`)
**AI Engine Mode Observed:** `DETERMINISTIC_SHADOW_ENGINE` (Ollama probe `http://127.0.0.1:11434/api/tags` unreachable -> `BLOCKED_OLLAMA_NOT_INSTALLED`; real HTTP tool-calling verified separately via local mock Ollama server test)

---

## 1. Live Biquote Shadow Verification

- **Live Tick Checked:** `Bid = 3733.302`, `Ask = 3733.442`, `Spread = $0.14`, `Age = 0.79s`, `Market = open` (`ScoreCM.com / OTC`).
- **Live Regime / State:** `H4 = 180 bars (NEUTRAL)`, `H1 = BULL`, `RVOL15 = 0.556x`.
- **Baseline `S1_M5_DISP_ACTIVE` Signal:** `False` (`None`).
- **Shadow AI Decision:** `shadow_action = NO_SIGNAL`, `qa_verdict = NO_CANDIDATE`, `forced_signal = False`, `real_money_execution_disabled = True`.
- **Incidents Logged to `ai_lab/ai_memory.db` (`incident_logs`):**
  1. `H4_WARMUP_DEFICIT` (`MEDIUM`, `verified_safe = True`, `modifies_risk_gates = False`): keep persisting genuine H4 bars until `200` bars (~80 trading hours) and decouple Track A diagnostic strings from `S1` WAIT attribution.
  2. `RVOL_DROUGHT` (`LOW`, `verified_safe = True`, `modifies_risk_gates = False`): hold WAIT cleanly without lowering `RVOL15 < 1.0x`.

---

## 2. Historical A/B Comparison on `RECENT_40D` (`105` Active Days, Identical Data & Costs)

Evaluated all `118` baseline `S1_M5_DISP_ACTIVE` setups through the 10-role Shadow AI Committee under `$0.30` active spread + `$0.30` round-trip slippage + `$0.07` commission and SL-before-TP intrabar resolution:

| Cohort | Trades | Sig/Day | Win % | Profit Factor | Expectancy (R) | Net (R) | Max DD (R) | Max Loss Streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Baseline S1_M5_DISP_ACTIVE` (Frozen v4.1)** | **118** | **1.12** | **44.07%** | **1.334** | **+0.1780** | **+21.01** | **8.00** | 5 |
| `Shadow-AI Approved Subset` | 98 | 0.93 | 42.86% | 1.314 | +0.1745 | +17.10 | 10.19 | 5 |
| `Shadow-AI Vetoed Subset` | 20 | 0.19 | 50.00% | 1.462 | +0.1952 | +3.90 | 3.12 | 3 |

### Veto Reason Breakdown & Quantitative Decision
- `Weak regime intensity (ADX < 16)`: `16` trades
- `Hard execution/risk/session invariant failed`: `4` trades
- **Empirical Shadow Finding:** The `20` vetoed setups actually produced **`+3.90R` (`PF 1.462`, `50.00%` WR)** — removing `ADX < 16` breakouts reduced net profit (`+21.01R -> +17.10R`) and increased drawdown (`8.00R -> 10.19R`) because valid `S1` M5 displacement impulses frequently mark the *early emergence* of a move out of low-ADX compression.
- **Promotion Gate Result:** Shadow vetoes remain **strictly isolated in `ai_lab/`** and are **NOT promoted** into `gold-fix/`, confirming frozen `v4.1 SCALPER_ONLY` remains superior.

---

## 3. SQLite Memory Verification (`ai_lab/ai_memory.db`)

- `validations_total`: `119` (`1` live `NO_SIGNAL` + `118` historical `S1` audits)
- `approved_shadow`: `98` | `vetoed_shadow`: `20`
- `incidents_logged`: `2` | `qa_verdicts_total`: `119`
