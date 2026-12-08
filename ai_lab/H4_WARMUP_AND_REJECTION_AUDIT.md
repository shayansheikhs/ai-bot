# H4 Warmup, H1 Fallback & Per-Strategy Rejection Audit

**Audit UTC:** `2026-12-03T23:54Z` (Live snapshot from `ai_lab/logs/h4_warmup_audit.json`)
**Production Policy:** `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE` actionable; Track A & research diagnostics non-actionable)
**Frozen Baseline:** `v4.1` (`STRATEGY_VERSION_FROZEN = True`, `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`)
**Live Biquote Tick During Audit:** `Bid = 3731.762`, `Ask = 3731.902`, `Spread = $0.14`, `Age = 0.32s`, `State = BIQUOTE_REST_POLLING` (`ScoreCM.com / OTC`, `market_state = open`, `tradeable = true`)

---

## 1. Root Cause of `"BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 180)"`

### Does it block `S1_M5_DISP_ACTIVE` (the production strategy)?
**No.** Empirically and by code inspection:

1. **Where the message originates (`Track A` diagnostic only):**
   - `gold-fix/agent_3_smc_structure.py` line `1620` checks `e50` and `e200` on `H4` (`cfg.EMA_SLOW = 200`). With `180` closed H4 bars returned by Biquote, `e200 is None`, so Track A returns:
     `BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 180)`.
   - `gold-fix/gold_coordinator.py` (`audit_trade_setup`) runs Track A (`BUY` and `SELL`) strictly for diagnostics/analysis when `production_config == "SCALPER_ONLY"`.
2. **Why `forward_test.py` displays that message in `rej_reason`:**
   - In `gold-fix/forward_test.py` lines `780–809`, `agent_scalper.evaluate_scalper_signal(...)` runs first. When `S1_M5_DISP_ACTIVE` finds **no qualifying M5 displacement breakout candidate** (`None`), `rej_reason` initializes to `"WAITING FOR CONFIRMATION"` and then falls back (`elif rej_reason == "WAITING FOR CONFIRMATION": ... rej_reason = str(ab_res.get("decision") ...)`), overwriting the rejection text with Track A's `ab_res["decision"]` (`BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 180)`).
   - That cosmetic fallback explains why forward-test WAIT logs display Track A's 4H warmup string alongside `strategy: S1_M5_DISP_ACTIVE`, even though Track A is non-actionable and `S1_M5_DISP_ACTIVE` was **not** blocked by H4 < 200.

---

## 2. H1 EMA20/EMA50 Fallback Verification (`S1_M5_DISP_ACTIVE`)

Verified directly against live Biquote candles (`ai_lab/h4_warmup_audit.py`):

- **`compute_h4_trend(h4)`** (`agent_scalper.py`): With `180` H4 bars (< 200 required for `EMA200`), returns **`NEUTRAL`** (`h4_ema50 = 3656.569`, `h4_ema200 = None`).
- **`compute_h1_trend(h1)`** (`agent_scalper.py`): With `168` H1 bars (>= 50 required), computes `EMA20 = 3720.226 > EMA50 = 3683.037` -> returns **`BULL`** (`ATR_1H = $22.803`, `ADX_1H = 40.09`).
- **Direction Gate in `detect_s1_m5_disp_candidate(...)`** (`agent_scalper.py` line `79–80`):
  - `trend_bull = (trend_4h == "BULL" or (trend_4h == "NEUTRAL" and trend_1h == "BULL"))`
  - Confirmed via in-memory verification test (`h1_fallback_verification_with_h4_neutral.triggered == True`, `candidate_direction == "BUY"`): when `trend_4h == "NEUTRAL"` and `trend_1h == "BULL"`, `S1_M5_DISP_ACTIVE` **is allowed to trigger** without bypassing spread, tick freshness, session, news, RVOL, or risk checks.
- **Why `S1_M5_DISP_ACTIVE` actually waited/rejected on the live Biquote candle (`2026-12-03T23:45Z`):**
  1. `RVOL15 = 0.505x` (`< 1.0x` required volume filter in `strategy_families._eval_s1_scalper`).
  2. Latest closed M5 bar (`2026-12-03T23:45:00Z`: `O=3727.574, H=3732.780, L=3727.446, C=3732.780`, `body=$5.206 >= $5.017`, `eff=0.976`) **did not break the prior 6-bar M5 high** (`broke_6bar_high = False`).

---

## 3. Separate Rejection Diagnostics for Every Strategy Family

Measured simultaneously on the identical live Biquote snapshot (`H4=180`, `H1=168`, `M15=192`, `M5=288`, `Spread=$0.14`):

| Strategy / Route | Actionable in `SCALPER_ONLY`? | Live Status (`stage`) | Exact Individual Rejection / Diagnostic Reason | Blocked by `H4 < 200`? |
|---|---|---|---|---|
| **`S1_M5_DISP_ACTIVE`** (Scalper v4.1) | **YES (Production)** | `REJECTED` (`VOLUME_FILTER`) | `RVOL15 0.51x < 1.0x required` (+ latest M5 bar did not break prior 6-bar high) | **No** (uses H1 EMA20/50 fallback when H4=NEUTRAL) |
| **`SWEEP_MSS_FVG_RETEST`** (Track A Coordinator BUY/SELL) | **No (Diagnostics Only)** | `BLOCKED` | `BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 180)` (`agent_3_smc_structure.py:1620`) | **Yes** |
| **`LIQUIDITY_REVERSAL`** | **No (Research)** | `WAITING FOR CONFIRMATION` (`IDLE`) | `No recent 16-bar M15 liquidity sweep + reclaim` | Indirectly defaults `h4_tier` to `NEUTRAL_RANGE` |
| **`MOMENTUM_CONTINUATION`** | **No (Research)** | `WAITING FOR CONFIRMATION` (`IDLE`) | `4H (NEUTRAL_RANGE) and 1H (BULL) directional momentum not aligned` | **Yes** (`h4_info` requires `len(h4) >= 205`, else forces `NEUTRAL_RANGE`) |
| **`BREAKOUT_RETEST`** | **No (Research)** | `WAITING FOR RETEST` (`RETEST_PENDING`) | `SELL breakout detected; awaiting retest/hold at $3737.54` | **No** |
| **`INTRADAY_TRANSITION`** | **No (Research)** | `WAITING FOR CONFIRMATION` (`STRUCTURE_CONFIRMED`) | `Confirmed HL (for BUY) / LH (for SELL) pending on M15` | **No** (explicitly designed for H4 `NEUTRAL_RANGE`) |
| **`OB_FVG_CONTINUATION`** | **No (Research)** | `REJECTED` (`RISK_REJECTED`) | `SL distance $9.77 outside ATR bounds` | **No** (`h1_trend=BULL` permitted) |
| **`RANGE_REVERSAL`** | **No (Research)** | `WAITING FOR CONFIRMATION` (`IDLE`) | `ADX 40.0 > 22.0 (trending regime, range fade disabled)` | **No** |

---

## 4. Can 200+ Genuine Biquote H4 Candles Be Reconstructed from Lower Timeframes?

**No — mathematically impossible from genuine Biquote data without fabricating history or mixing external providers.**

Empirical timeframe bounds observed simultaneously in live Biquote REST and `gold-fix/gold_desk.db`:

| Timeframe | Live Biquote Bars | `gold_desk.db` Archived Bars | Oldest Closed Candle (UTC) | Newest Closed Candle (UTC) | Covers Earlier Than `H4` Oldest (`2026-10-23T16:00Z`)? |
|---|---:|---:|---|---|---|
| `M1` | 300 | 316 | `2026-12-03T17:33:00Z` | `2026-12-03T23:50:00Z` | **False** (+41.0 days newer) |
| `M5` | 288 | 291 | `2026-12-02T21:35:00Z` | `2026-12-03T23:45:00Z` | **False** (+40.2 days newer) |
| `M15` | 192 | 193 | `2026-12-01T20:30:00Z` | `2026-12-03T23:30:00Z` | **False** (+39.2 days newer) |
| `M30` | 192 | 192 | `2026-11-27T16:30:00Z` | `2026-12-03T23:00:00Z` | **False** (+35.0 days newer) |
| `H1` | 168 | 168 | `2026-11-24T09:00:00Z` | `2026-12-03T21:00:00Z` | **False** (+31.7 days newer) |
| `H4` | **180** | **180** | **`2026-10-23T16:00:00Z`** | `2026-12-03T16:00:00Z` | Baseline boundary |
| `D1` | 499 | 499 | `2025-04-27T00:00:00Z` | `2026-12-02T00:00:00Z` | Coarser TF (cannot split 1 daily bar into 6 true 4H OHLC bars) |

### Warmup Time to Reach 200 Genuine H4 Bars Naturally
- Current archived H4 bars: **`180`** (`gold_desk.db`)
- Required for `EMA200` (`Track A`): **`200`** bars
- Deficit: **`20` closed H4 bars**
- Time required: `20 × 4h = 80 trading hours` (`~3.48` active XAU/USD trading days at 23h/day). Once `gold_desk.db` + `data/biquote_archive/xauusd_h4.csv` persist 20 additional closed H4 bars across live runs, Track A will surpass 200 bars permanently without ever touching synthetic candles or mixing providers.
