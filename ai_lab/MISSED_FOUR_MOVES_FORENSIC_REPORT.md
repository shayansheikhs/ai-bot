# Forensic Investigation of All Four Missed Bullish Movements (`+26.33` to `+27.82` pts)

**Generated (UTC):** `2026-12-04T20:28:15Z`  
**Source Run:** [fwd_20261203_233538_40c8b9.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/gold-fix/logs/forward_tests/fwd_20261203_233538_40c8b9.json)  
**Genuine Multi-TF Archives Used:** `gold-fix/data/biquote_archive/{xauusd_m1, xauusd_m5, xauusd_m15, xauusd_h1, xauusd_h4}.csv`  
**Reproducible Script & Output:** [forensic_missed_moves.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/forensic_missed_moves.py) | [missed_four_moves_forensic.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/missed_four_moves_forensic.json)

---

## 1. Key Forensic Finding: Four Rolling Snapshots of One Single Impulse Wave

1. **NOT Four Separate Unseen Rallies:** All four logged missed-move events (`MOVE_1796400600` at `16:15:09Z` `+26.33`, `MOVE_1796400900` at `16:20:05Z` `+27.30`, `MOVE_1796401200` at `16:25:15Z` `+27.82`, `MOVE_1796401500` at `16:30:10Z` `+27.81`) are consecutive 5-minute rolling-window detections of **one single impulsive upward swing**: bottom at `15:59Z` (`$3732.732`) to peak at `16:21Z` (`$3760.551`, `+$27.82`).
2. **`S1_M5_DISP_ACTIVE` Had Already Detected This Wave Live:** Before ANY of the four missed-move alerts fired at `16:15:09Z–16:30:10Z`, the production `S1_M5_DISP_ACTIVE` scanner **generated two genuine BUY signals** right on the initial breakout impulse:
   - `SCALPER_S1_BUY_1796400000` at **`16:07:05Z`**: LIMIT BUY `3739.15`, SL `3723.90`, TP1 `3762.03`, TP2 `3777.28` -> **Expired unfilled at `16:27:06Z`**.
   - `SCALPER_S1_BUY_1796400300` at **`16:10:16Z`**: LIMIT BUY `3749.53`, SL `3725.43`, TP1 `3785.68`, TP2 `3809.78` -> **Expired unfilled at `16:30:12Z`**.
   - **Root Cause of Miss:** **Deep 50% LIMIT fill miss**, NOT strategy blind spot and NOT `H4 < 200` blocking `S1`!
3. **Never Assume Every Large Move Was Tradable Late:** Replaying a late market chase at `16:20Z`, `16:25Z`, and `16:30Z` on genuine M1 bars produces **`3/3` stop-loss hits (`-1.0988R`, `-1.0806R`, `-1.1069R`)** during the `16:31Z–16:44Z` retracement (`$3748.630`). Only the **pre-expansion entry at `16:05Z` (`Ask = 3743.466`, `MAE = 0.01R`, `MFE = 2.14R`)** cleanly captured the rally (`+1.9953R`).

---

## 2. Chronological Multi-Timeframe Reconstruction (`M5` + `M1` + `H1` + `H4`)

| UTC Bar | M5 OHLC (Bid) | Body (pts) | RVOL15 | H1 Trend | ATR(1H) | ADX(1H) | H4 Bars | `S1` Action / State |
|---|---|---:|---:|---|---:|---:|---:|---|
| `15:50Z` | `3739.310 / 3741.503 / 3735.794 / 3735.937` | `3.373` | `1.038` | `BULL` | `24.63` | `27.23` | `185` | Pullback before low |
| `15:55Z` | `3736.374 / 3739.538 / 3732.732 / 3732.996` | `3.378` | `1.038` | `BULL` | `24.63` | `27.23` | `185` | Cycle swing low `$3732.732` at `15:59Z` |
| `16:00Z` | `3732.742 / 3746.629 / 3732.742 / 3743.428` | **`10.686`** | `1.038` | `BULL` | `25.50` | `28.32` | `186` | **Trigger 1 (`16:07:05Z` LIVE BUY @ `3739.15`)** |
| `16:05Z` | `3743.326 / 3755.219 / 3743.326 / 3753.659` | **`10.333`** | **`1.109`** | `BULL` | `25.50` | `28.32` | `186` | **Trigger 2 (`16:10:16Z` LIVE BUY @ `3749.53`)** |
| `16:10Z` | `3753.472 / 3756.084 / 3749.823 / 3755.180` | `1.708` | `1.109` | `BULL` | `25.50` | `28.32` | `186` | Low Ask `$3749.963` missed `3749.53` by `$0.433` |
| `16:15Z` | `3755.290 / 3760.033 / 3754.303 / 3756.258` | `0.968` | `1.109` | `BULL` | `25.50` | `28.32` | `186` | `MOVE_1796400600` (`+26.33`) |
| `16:20Z` | `3755.906 / 3760.551 / 3754.437 / 3756.910` | `1.004` | `0.889` | `BULL` | `25.50` | `28.32` | `186` | Peak `$3760.551`; `MOVE_1796400900` (`+27.30`) |
| `16:25Z` | `3756.891 / 3758.102 / 3751.700 / 3752.919` | `3.972` | `0.889` | `BULL` | `25.50` | `28.32` | `186` | `MOVE_1796401200` (`+27.82`), retrace starts |
| `16:30Z` | Post peak pullback -> low `$3748.630` at `16:34Z` | — | `0.889` | `BULL` | `25.50` | `28.32` | `186` | `MOVE_1796401500` (`+27.81`), Signal 2 expired |

*(Subsequent archive up to `20:05Z` later reached high `$3789.724` after `16:45Z`, hitting Signal 1's `TP1`/`TP2` and Signal 2's `TP1` after both limits expired.)*

---

## 3. Event-by-Event Strategy Rejection & Realistic M1 Costed Simulations

All 4 events shared identical spread (`$0.14`), extra M1 friction (`$0.37`), `ATR(1H) = 25.31`, and `ADX(1H) = 27.3` -> `28.32`:

| Event ID | UTC Timestamp | Move | `S1_M5_DISP_ACTIVE` | `LIQUIDITY_REVERSAL` | `MOMENTUM_CONT` / `BREAKOUT` / `OB_FVG` / `RANGE` / `INTRADAY` | Earliest `16:05Z` Market Sim | Event-Time Market Chase Sim | Honest Classification |
|---|---|---|---|---|---|---|---|---|
| `MOVE_1796400600` | `16:15:09Z` | `+26.33` | Small body `0.97`; **earlier BUY limits already live** | `SETUP_DETECTED` (awaiting impulse) | 4H neutral range vs 1H BULL; no box (`84.5 vs 64.0`); OB `1.53x ATR` away; ADX `27.3>22`; HL pending | `WIN_TP` **`+1.9953R`** (`MAE 0.01R`) | `WIN_TP` `+1.9080R` (`MAE 0.89R`) | `LIMIT_FILL_MISS_AFTER_VALID_DETECTION` |
| `MOVE_1796400900` | `16:20:05Z` | `+27.30` | Exhaustion bar near high (`RVOL 0.889`); prior BUY active | **`ENTRY_CONFIRMED`** (blocked by `SCALPER_ONLY` + `H4<200`) | Box `100.4>64.0`; OB `1.58x ATR` away; ADX `27.3>22`; HL pending | `WIN_TP` **`+1.9953R`** | **`LOSS_SL` `-1.0988R`** (`MAE 1.16R`) | `POLICY_BLOCKED_TRACK_A` + `JUSTIFIED_LATE_CHASE_AVOIDED` |
| `MOVE_1796401200` | `16:25:15Z` | `+27.82` | Bearish retrace bar (`RVOL 0.889`) | **`ENTRY_CONFIRMED`** (blocked by `SCALPER_ONLY` + `H4<200`) | Box `100.4>64.0`; OB `1.60x ATR` away; ADX `27.3>22`; HL pending | `WIN_TP` **`+1.9953R`** | **`LOSS_SL` `-1.0806R`** (`MAE 1.16R`) | `POLICY_BLOCKED_TRACK_A` + `JUSTIFIED_LATE_CHASE_AVOIDED` |
| `MOVE_1796401500` | `16:30:10Z` | `+27.81` | Retracing; prior BUY 2 expired at `16:30:12Z` | **`ENTRY_CONFIRMED`** (blocked by `SCALPER_ONLY` + `H4<200`) | Box `100.4>64.0`; OB `1.44x ATR` away; ADX `27.3>22`; HL pending | `WIN_TP` **`+1.9953R`** | **`LOSS_SL` `-1.1069R`** (`MAE 1.22R`) | `POLICY_BLOCKED_TRACK_A` + `JUSTIFIED_LATE_CHASE_AVOIDED` |

- **Note on `25%` Shallow Retest at `16:05Z`:** Even a `25%` shallow limit (`3743.16` vs `3739.15`) missed `16:05Z` Ask low `3743.466` by `$0.306`, proving high-velocity breakouts frequently require either a confirmed close/market entry or volatility-adjusted shallow buffer — evaluated quantitatively out-of-sample in **Step 3 (`EXPIRED_ENTRY_OPTIMIZATION_REPORT.md`)**.
- **AI Pre-Analysis Verdict:** Pre-signal readiness before `16:05Z` can highlight strong H1 BULL (`28.3` ADX) breakout velocity (`body/ATR > 0.40`), whereas running AI at `16:15Z–16:30Z` provides **zero edge** because chasing late loses `3/3` times.
- **Minor Diagnostic Telemetry Issue Identified (Not a Strategy Defect):** `forward_test.py` currently logs Track A `H4 < 200` onto WAIT scan rows and evaluates missed-move snapshots every 5 minutes without de-duplicating overlapping same-wave alerts (`MOVE_...0600..1500`), making one missed impulse appear as four separate events.
