# Autonomous Stop-Loss Root-Cause Investigation Report

**Generated UTC:** `2026-12-04T16:13:42Z` (`ai_lab/logs/sl_investigations.json`)
**AI Engine:** Live Local Ollama (`qwen2.5:1.5b` via `http://127.0.0.1:11434/api/chat`, `15.61 – 17.62 tok/s`)
**Live Forward-Test SL Closed Count:** `0` (`fwd_20261203_233538_40c8b9` currently has `0` closed SL trades)
**Safety Constraint:** Zero automatic parameter tuning (`auto_modify_production = False`)

---

## 1. Audited `18M_OOS` `S1_M5_DISP_ACTIVE` SL-Hitting Sample (11-Dimension Telemetry)

| Trade Ref | Side | Entry -> SL (`SL/ATR_1H`) | H4 / H1 Structure | RVOL15 / ADX_1H / Eff5 | Spread | Net R | LLM Tool Calls | Classification (`qwen2.5:1.5b`) |
|---|---|---|---|---|---|---:|---:|---|
| `OOS_S1_20260210_1330_BUY` | BUY | `SL $18.08` (`0.63x`) | `BULL / BULL` | `1.30x` / `16.2` / `0.702` | `$0.30` | `-1.037R` | 1 | `SOFTWARE_DEFECT` *(note below)* |
| `OOS_S1_20260211_1040_BUY` | BUY | `SL $22.37` (`0.94x`) | `BULL / BULL` | `1.38x` / `18.5` / `0.976` | `$0.30` | `-1.030R` | 3 | `NORMAL_TRADING_VARIANCE` |
| `OOS_S1_20260212_1720_BUY` | BUY | `SL $34.45` (`0.92x`) | `BULL / BULL` | `1.70x` / `15.2` / `0.628` | `$0.30` | `-1.019R` | 3 | `NORMAL_TRADING_VARIANCE` |
| `OOS_S1_20260212_1835_BUY` | BUY | `SL $31.34` (`0.83x`) | `BULL / BEAR` | `1.32x` / `19.6` / `0.604` | `$0.30` | `-1.021R` | 3 | `NORMAL_TRADING_VARIANCE` |
| `OOS_S1_20260213_1410_BUY` | BUY | `SL $24.37` (`0.77x`) | `BULL / BEAR` | `1.20x` / `30.6` / `0.723` | `$0.30` | `-1.027R` | 2 | `DATA_QUALITY_ISSUE` *(note below)* |

---

## 2. Diagnostic Observations & Honest Small-Model Caveat

1. **Deterministic 11-Dimension Audit:** All 5 OOS trades satisfied valid London/NY active hours (`07–20 UTC`), clean causal CSV OHLC data (`spread=$0.30`), valid H4/H1 trend gates, and RVOL `1.20x–1.70x`. In `2/5` cases (`2026-02-12 18:35`, `2026-02-13 14:10`), `H4=BULL` disagreed with short-term `H1=BEAR` pullback structure.
2. **Independent QA Observation on 1.5B Model Output:** While `qwen2.5:1.5b` invoked `inspect_trade_telemetry` cleanly across every trade (`1–3` real tool calls, `19–30 s` latency), the small 1.5B model mislabeled valid BUY stop-outs twice (`SOFTWARE_DEFECT` citing SL below entry on a BUY, and `DATA_QUALITY_ISSUE` for normal volatility stop-outs). This directly validates requiring **deterministic ground-truth checks + Independent QA review + zero autonomous parameter mutation** rather than trusting unverified 1.5B narratives blindly.
3. **Actionable Research Hypothesis (Isolated Sandbox Only):** Evaluate 6-bar structural swing stop buffers + optional `H4 == H1` alignment telemetry in sandboxed OOS research before ever touching frozen `v4.1`.
