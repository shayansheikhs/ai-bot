# AI Contribution to Trading Performance & 10-Role Validation Ablation

**Script:** [`ai_lab/final_role_and_ai_ablation.py`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_role_and_ai_ablation.py)  
**Machine-Readable Results:** [`ai_lab/final_results/role_ablation_and_ai.json`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/role_ablation_and_ai.json)  
**Live Ollama Decision Audit CSV:** [`ai_lab/final_results/ai_trade_decisions.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/ai_trade_decisions.csv)

---

## 1. Executive Verdict on Real Trading Value of Local AI vs Deterministic Roles

- **Does a live connected local LLM (`qwen2.5:1.5b` via Ollama CPU) improve real XAU/USD trading profitability as a live trade gate?** **NO — it hurt trading performance (`-5.41R` vs deterministic `Track C`, `-12.13R` vs unfiltered `S1+E4` on `FROZEN_UNSEEN`)** even with **`100.0%` JSON schema compliance** and **`100.0%` deterministic tool math citation accuracy**, while adding **`7.51 seconds` (`max 15.23s`)** latency per decision.
- **Root Cause Observed Directly in [`ai_trade_decisions.csv`](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/final_results/ai_trade_decisions.csv):** Despite accurately echoing `risk_usd`, the quantized 1.5B model repeatedly mis-evaluated floating-point inequalities (e.g., classifying `ema20_dist_atr = -0.39` as `> 2.2`, row 4; `ema20_dist_atr = 0.74, opp_dist_r = 1.75` as violating all veto conditions, row 5), vetoing **31 out of 31** unseen candidates (`20` wrongly rejected winners vs `10` prevented losers) and achieving `0` executed trades (`0.00R`).
- **Architectural Implication (Do Not Report Benchmark Accuracy as Trading Accuracy):** Tool-grounded small local LLMs are valuable **offline** for structured SL forensic review and hypothesis synthesis, NOT as live pre-trade boolean gatekeepers. **100% of verified accuracy & drawdown gains (`PF 1.287–1.405`, `MaxDD -45% to -74%`) came from deterministic rule validation, not autonomous LLM vetoing.**

---

## 2. Independent Contribution of All 10 Validation Roles (`S1 + E4_VOL_ADJUSTED_RETEST + PARTIAL_BE`)

Baseline without role gating:
- **`IS_TRAIN`:** `N = 285`, `WR = 51.58%`, `PF = 1.172`, `Net R = +20.08R`, `MaxDD = 18.84R`
- **`POOLED_OOS`:** `N = 476`, `WR = 50.84%`, `PF = 1.074`, `Net R = +15.38R`, `MaxDD = 20.82R`

All 10 roles combined (`FULL_10_ROLES`):
- **`IS_TRAIN`:** `N = 52`, `WR = 55.77%`, `PF = 1.334`, `Net R = +6.78R`, `MaxDD = 3.65R`
- **`POOLED_OOS`:** `N = 95`, `WR = 53.68%`, **`PF = 1.405`**, `Net R = +14.56R`, **`MaxDD = 10.20R`** (`-51%` drawdown)

### Per-Role Individual Gating & Leave-One-Out Impact (`IS_TRAIN` & `POOLED_OOS`)

| Role ID | Validation Responsibility | IS N / WR / PF / Net R | Pooled OOS N / WR / PF (`Delta PF`) | OOS Net R (`Delta R`) | Prevented SLs / Wrongly Rejected Winners | Leave-One-Out `dR` | Verdict |
|---|---|---:|---:|---:|---:|---:|---|
| `R05_RELATIVE_VOLUME` | `RVOL15 >= 1.10` | 245 / 52.24% / 1.236 / +22.70R | 419 / **52.98%** / **1.150** (**+0.076**) | **+26.37R (+10.99R)** | **34 / 20** | **+5.78R** | **HELPFUL (#1)** |
| `R09_NEWS_VOL_SPIKE` | Bar range `<= 2.6 ATR5` | 267 / 51.69% / 1.206 / +22.06R | 449 / 51.22% / **1.115** (+0.041) | **+22.13R (+6.74R)** | **15 / 12** | 0.00R | **HELPFUL (#2)** |
| `R06_EMA_EXTENSION` | EMA20 dist `<= 2.2 ATR5` | 179 / **53.63%** / **1.244** / +18.03R | 304 / **52.96%** / **1.148** (**+0.074**) | **+19.23R (+3.85R)** | **76 / 81** | -2.64R | **HELPFUL (#3)** |
| `R04_MOMENTUM_RSI` | RSI not extreme (`>=74/<=26`) | 232 / 51.72% / 1.152 / +14.47R | 396 / 51.77% / 1.098 (+0.024) | **+16.99R (+1.61R)** | 36 / 37 | 0.00R | **HELPFUL** |
| `R10_ADX_REGIME_RISK` | Block ADX `18–23` chop | 230 / 50.00% / 1.091 / +8.87R | 370 / 51.08% / 1.104 (+0.030) | **+16.15R (+0.77R)** | 49 / 53 | -3.58R | **HELPFUL** (OOS PF/DD) |
| `R01_MTF_H4_ALIGNED` | Require strict H4 alignment | 245 / 48.98% / 1.052 / +5.55R | 476 / 50.84% / 1.074 (0.000) | +15.38R (0.00R) | 0 / 0 | 0.00R | `NEUTRAL OOS` (hurts IS when H4=Neutral) |
| `R02_MARKET_STRUCTURE` | Restrict hours `07–17 UTC` | 273 / 50.18% / 1.096 / +10.96R | 467 / 50.96% / 1.067 (-0.007) | +13.66R (-1.72R) | 4 / 4 | 0.00R | `HURTS` (minor over-filter) |
| `R03_LIQUIDITY_TRAP` | `opp_swing_dist >= 0.55R` | 199 / 53.27% / **1.252** / +19.40R | 322 / 50.00% / 1.083 (+0.009) | +11.58R (-3.81R) | 65 / 81 | **+6.07R** | `MIXED` (helps in composite/IS, loses R standalone) |
| `R07_SL_TP_ATR_FIT` | SL in `0.65..1.45 ATR1H` | 238 / 52.52% / 1.209 / +20.45R | 428 / 50.70% / 1.062 (-0.012) | +11.73R (-3.65R) | 15 / 25 | -3.37R | `HURTS` OOS |
| `R08_BODY_EFFICIENCY` | Body efficiency `>= 0.56` | 274 / 50.00% / 1.096 / +11.08R | 450 / 50.00% / 1.033 (-0.041) | +6.63R (**-8.76R**) | 8 / 17 | -3.94R | **`HURTS`** (rejects strong pin/wick continuations) |

---

## 3. Connected Local Ollama (`qwen2.5:1.5b`) Live Test on `FROZEN_UNSEEN` (`2026-11-16..2026-12-01`)

| Metric | Unfiltered `S1 + E4` (`UNSEEN`) | Deterministic `Track C` (`R5 + E4`) | Connected `qwen2.5:1.5b` (`Track D` Live Gate) | Delta (`AI - Det Track C`) |
|---|---:|---:|---:|---:|
| Candidates Evaluated | 31 | 31 | 31 | 0 |
| Executed / Approved Trades | 31 | 7 | **0** | **-7** |
| JSON Schema Valid % | -- | -- | **100.0%** | -- |
| Deterministic Math Citation % | -- | -- | **100.0%** | -- |
| Avg / Max Inference Latency | -- | -- | **7,511.8 ms / 15,229.3 ms** | +7.51s lag |
| Agreement with `R5` Rules | -- | 100.0% | 77.42% *(agreed on vetoes only)* | -22.58% |
| Win Rate % / PF | 64.52% / 2.299 | **71.43% / 3.601** | `UNDEFINED (0 trades)` | **-71.43%** |
| Net R | +12.13R | **+5.41R** | **0.00R** | **-5.41R** |

**Honest Bottom Line:** Reporting `100%` schema compliance or `100%` math-tool citation accuracy as "AI trading accuracy" would be misleading. Measured on actual unseen trades, the 1.5B local LLM degraded trading performance (`-5.41R` / `0` fills) due to conservative boolean comparison errors and `7.5s` latency, whereas deterministic `R05 + R09 + R06 + R04` rules accounted for **100% of the validated profit factor & drawdown improvements**.
