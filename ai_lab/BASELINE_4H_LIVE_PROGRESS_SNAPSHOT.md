# Baseline 4-Hour Live Biquote Forward Test — Progress Snapshot

**Run ID:** `fwd_20261203_233538_40c8b9`
**Status:** **`RUNNING`** (Do NOT mark complete; uninterrupted live daemon active)
**Started (UTC / PKT):** `2026-12-03T23:35:38Z` / `2026-12-04 04:35:38 PKT`
**Latest Observed Snapshot (UTC / PKT):** `2026-12-04T00:09:48Z` / `2026-12-04 05:09:48 PKT`
**Scheduled 4-Hour Completion (UTC / PKT):** `2026-12-04T03:35:38Z` / `2026-12-04 08:35:38 PKT`

---

## 1. Execution Configuration & Active Daemons

| Process / Task | Status | Verification Scope |
|---|---|---|
| `gold_ui_server.py` (`task-3993`) | **RUNNING** (`http://127.0.0.1:8085`) | Live Biquote UI server (`GOLD_DESK_SOURCE=biquote`) |
| `live_entry_scanner.py` (`task-3994`) | **RUNNING** | Live Biquote entry scanner |
| `forward_test.py --provider biquote --hours 4 --config SCALPER_ONLY` (`task-3995`) | **RUNNING** | Continuous 4h paper forward tester |

- **Strategy & Policy:** `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE` actionable | `v4.1` | `STRATEGY_VERSION_FROZEN = True`)
- **Real-Money Execution:** `DISABLED` (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`)
- **Provider:** `biquote` (`VERIFIED_BIQUOTE_LIVE`, `ScoreCM.com / OTC`, `is_simulated = False`)

---

## 2. Live Progress Telemetry (From `gold-fix/BIQUOTE_4H_FORWARD_TEST_REPORT.md` & `forward_test_state.json`)

- **Elapsed Observation:** `34.14 min` / `240 min` (`Active-Market Observation: 33.25 min`)
- **Scans Executed:** `133` total (`133` active, `0` data quality blocks, `0` connection gaps)
- **Decisions Breakdown:** `BUY = 0` | `SELL = 0` | `WAIT = 133` | `Duplicates Blocked = 0`
- **Signals / Fills / Closed Trades:** `Fills = 0` | `Closed = 0` (`TP1=0, TP2=0, SL=0, BE=0`)
- **Performance Summary:** **`INSUFFICIENT DATA`** (`0` closed trades so far and run elapsed `< 240 min` — win rate, profit factor, expectancy, net R, and drawdown are honestly reported as unavailable until trades close and the 4h window completes).

---

## 3. Transport, Spread, Freshness & Permanent Archive Growth

- **Transport State:** `BIQUOTE_STREAMING` | `Reconnects = 0` | `Last Latency = 147.65 ms`
- **API Uptime:** `100.0%` (`rest_requests = 328`, `rest_failures = 0`, `rate_limit_hits = 0`)
- **Live Quote at Snapshot:** `Bid = 3736.702`, `Ask = 3736.842`, `Spread = $0.14` (avg/max `$0.14`), `Quote Age = 1.33s` (avg `1.21s`, max `2.82s`)
- **Live Permanent Archive (`gold_desk.db`) Growth Observed During Run:**
  - `H4` incremented live at `00:00Z` UTC from **`180` -> `181` bars** (`2026-10-23T16:00:00Z .. 2026-12-03T20:00:00Z`).
  - `D1` incremented from `499 -> 500`, `H1` `168 -> 169`, `M30` `192 -> 193`, `M15` `193 -> 194`, `M5` `291 -> 294`, `M1` `316 -> 331`.
  - Corresponding forward-test scan rejections reflected the live `H4` increment (`96x: ... mile 180` -> `37x: ... mile 181`), caused by `forward_test.py` lines `780–809` Track A diagnostic fallback rather than a block on `S1_M5_DISP_ACTIVE` (which uses H1 EMA20/50 fallback cleanly).
