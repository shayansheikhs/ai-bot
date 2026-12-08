# Live Paper Performance Report (Biquote Real-Time Feed)

**Report Timestamp (UTC):** `2026-12-04T23:04Z` (`2026-12-05T04:04 PKT`)  
**Feed:** `Biquote Live (XAUUSD OTC)` (`marketState = closed` at weekend close Friday `22:00 UTC`; live fail-closed safety verified)  
**Production Policy:** `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE`, `v4.1` frozen)  
**Real-Money Execution:** `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False` (permanently disabled)

---

## 1. Current Live Forward Test & Shadow Paper Telemetry

### A. Active 24-Hour Biquote Forward Test (`fwd_20261204_202054_8c11c0`, `task-4659`)
- **Status:** `RUNNING` (`completion_verdict = INCOMPLETE_DURATION_NOT_MET`, awaiting market reopen for `1440m` target)
- **Wall-Clock Elapsed:** `97.88 min` persisted snapshot (`161.82 min` continuous telemetry tracked in shadow link)
- **Active-Market Duration:** **`98.13 min`** (`verified_observation_duration_min = 98.13 min`) before weekend market close (`BIQUOTE_MARKET_CLOSED`)
- **Total Scans:** `376` persisted (`612` live telemetry scans recorded); `0` BUY, `0` SELL, `376` WAIT; `0` filled / closed trades
- **Market Close Safety:** Properly paused/blocked trade triggers when `age_sec` exceeded `MAX_TICK_AGE_SEC = 20s` at Friday `22:00 UTC` close (`age_sec = 3980.73s` observed at `23:04Z`).

### B. Upgraded 6-Track Continuous Shadow Paper Service (`ai_lab/continuous_shadow_service.py`)
- Updated live paper tracks on identical Biquote ticks & archived Bid/Ask (`466` ticks archived in `ai_lab/logs/biquote_ticks.jsonl`):
  - **Track A (`A_FROZEN_BASELINE`):** Frozen `v4.1` `S1_M5_DISP_ACTIVE` (`0` closed live trades)
  - **Track B (`B_DET_CORRECTED`):** `S1 + R5_ANTI_EXHAUSTION_TRAP` deterministic gate (`0` closed live trades)
  - **Track C (`C_LLM_ADVISORY`):** `R5 + E4_VOL_ADJUSTED_RETEST` shallow volatility-adjusted pullback (`0` closed live trades)
  - **Track D (`D_AUTONOMOUS_SHADOW`):** `Role-10 Deterministic Gate + E4 + Mandatory Safety Audit` (`0` closed live trades)
  - **Track E (`E_V2_STRUCTURAL_RESEARCH`):** `V2_M5_DISP_CONT_STRUCTURAL + R5 + E4` (`0` closed live trades)
  - **Track F (`F_QUALIFIED_PORTFOLIO`):** `S1_R5_E4 + V2_R5_E4` deduplicated portfolio (`0` closed live trades)
- **Statistical Status Across All 6 Live Tracks:** **`INSUFFICIENT_LIVE_SAMPLE`** (`closed_trades = 0 < 30`). As prior `fwd_20261203_233538_40c8b9` also closed `0` trades across `576` scans (`2` expired BUY limits), live paper win rate, profit factor, and expectancy remain **unverified live** until sufficient active-session market hours accumulate `>= 30` closed live paper trades per track.

---

## 2. Prospective Archived Biquote Replay (`2026-12-02` .. `2026-12-04`)

Replaying the genuine collected `biquote_archive/xauusd_m5.csv` (`555` M5 bars warmed with `xauusd_h1.csv` `190` bars):
- `Track A (Frozen v4.1)`: `6` raw signals, `4` filled, `3` wins / `1` SL (`WR = 75.0%`, `PF = 4.73`, `+3.87R`, `DD = 1.04R`), `2` missed winners (`E1` limit expired).
- `S1 + E4 + PARTIAL_BE`: `6/6` filled (`100%` fill rate), `5` wins / `1` SL (`WR = 83.33%`, `PF = 5.038`, `+4.19R`).
- `Track B / Track C / Track D` (`R5` / `Role-10`): `0` setups during the `2.5`-day archived Biquote window due to strict extended-move / trap rejection filters (sample too small for standalone inference).

---

## 3. Ongoing Live Validation Schedule (`24h -> 48h -> 7d -> 30d+`)

1. **Automated Background Tracking Active:**
   - `gold-fix/gold_ui_server.py` (`http://127.0.0.1:8085`, `task-4977`)
   - `gold-fix/forward_test.py --provider biquote --hours 24` (`task-4659`, resumes active counting automatically upon Sunday market open)
   - `ai_lab/continuous_shadow_service.py` (`task-5138`) + `ai_lab/ai_dashboard_server.py` (`http://127.0.0.1:8086`, `task-4873`)
2. **Minimum Sample Gate:** A track may only be declared live-validated once `verified_observation_duration_min` completes `24h / 48h / 7d / 30d` horizons AND accumulates **`>= 30` closed trades** under real-time Bid/Ask quotes.
