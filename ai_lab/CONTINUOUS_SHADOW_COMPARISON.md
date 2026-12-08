# Continuous Baseline vs. Shadow AI Comparison Report

**Updated UTC:** `2026-12-04T16:17:32Z` (`ai_lab/logs/continuous_shadow_comparison.json` & `ai_lab/logs/shadow_comparison.json`)
**AI Engine:** Live Local Ollama (`qwen2.5:1.5b` via `http://127.0.0.1:11434`)
**Policy Posture:** Frozen `v4.1` `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE`) preserved; Shadow AI strictly **non-promoting & isolated in `ai_lab/`**.

---

## 1. Live Continuous Biquote Service Comparison (`continuous_shadow_service.py`)

- **Service Status:** `RUNNING` (`cycles_completed = 2`, non-blocking `15 s` loop, live quote `Bid = 3757.344 / Ask = 3757.484`, `Spread = $0.14`, `Regime = STRONG_BULL_TREND`, `H4 = 184`, `H1 = BULL`, `RVOL15 = 1.109x`).
- **Scanner & Latency Telemetry:**
  - `scanner_latency_avg_ms`: `506.94 ms` (`516.81 ms` last; includes periodic REST candle fetch)
  - `async_llm_last_ms`: `4,500.22 ms` (executed strictly asynchronously off the critical path)
  - `missed_entries_due_to_latency`: **`0`**
- **Baseline 4h Forward Test Progress (`fwd_20261203_233538_40c8b9`):** `296` scans (`BUY = 2`, `SELL = 0`, `WAIT = 294`, `Unique Signals = 2`, `Duplicates Blocked = 2`, `Closed Trades = 0` -> **`INSUFFICIENT DATA`** for live win-rate/PF).
- **Live Continuous Shadow Paper Comparison:** Both tracks currently report `signals_emitted = 0`, `filled_trades = 0`, `closed_trades = 0` (**`INSUFFICIENT DATA`** — zero live closed paper trades yet in this brief window).

---

## 2. Historical Path-Dependent Cooldown Comparison (`18M_OOS` & `RECENT_40D`)

Using **ablation-calibrated shadow rules** (restricting hard vetoes to mandatory safety, MTF alignment, RVOL >= 1.0x, and risk geometry while keeping unvalidated ADX/eff rules strictly advisory) under full **path-dependent cooldown** replay (`$0.30` active / `$0.60` Asian spread + `$0.15/side` slippage + `$0.07` commission, SL-before-TP):

| Dataset & Cohort | Trades | Sig/Day | Win Rate | Profit Factor | Expectancy (R) | Net R | Max DD (R) | Max Streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`18M_OOS` Baseline `S1`** (`>= 2026-02-06`) | 263 | 1.09 | 38.40% | 1.040 | +0.0234 | +6.16R | 18.38R | 9 |
| **`18M_OOS` Shadow AI (Calibrated)** | 261 | 1.08 | **38.70%** | **1.050** | **+0.0293** | **+7.65R** | 18.38R | 9 |
| **`RECENT_40D` Baseline `S1`** | 118 | 1.12 | 44.07% | 1.334 | +0.1780 | +21.01R | 8.00R | 5 |
| **`RECENT_40D` Shadow AI (Calibrated)** | 115 | 1.10 | **44.35%** | **1.356** | **+0.1900** | **+21.85R** | 8.00R | 5 |

- **Promotion Verdict:** Even though calibrated Shadow AI modestly improved both `18M_OOS` (`+6.16R -> +7.65R`) and `RECENT_40D` (`+21.01R -> +21.85R`) without increasing `MaxDD`, live Biquote continuous paper execution currently has `0` closed trades (`INSUFFICIENT DATA`), so **production promotion remains locked (`False`)** until sustained live OOS evidence confirms advantage.
