# Completed 4-Hour Baseline Biquote Forward Test Report (`fwd_20261203_233538_40c8b9`)

**Run ID:** `fwd_20261203_233538_40c8b9` (`gold-fix/logs/forward_tests/fwd_20261203_233538_40c8b9.json` & `.csv`)
**Production Configuration:** `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE`, frozen `v4.1`, `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`)
**Provider:** `biquote` (`VERIFIED_BIQUOTE_LIVE`, `account_id = BIQUOTE_PAPER_XAUUSD`, `is_simulated = False`)

---

## 1. Duration & Completion Verification (Wall-Clock vs. Market-Active)

- **Start (UTC / PKT):** `2026-12-03T23:35:38Z` / `2026-12-04 04:35:38 PKT`
- **End (UTC / PKT):** `2026-12-04T17:30:07Z` / `2026-12-04 22:30:07 PKT`
- **Scheduled Target Duration:** `240.0 min`
- **Total Wall-Clock Elapsed:** `1,074.47 min` (`17.91 hours`, spanning ~15h host suspend interval)
- **Actual Active-Market Observation Time:** **`144.0 min` (`60.0%` of 240 min target)** (`576` live scans × `15 s`)
- **Final Termination Note:** Final report files (`fwd_20261203_233538_40c8b9.json`, `fwd_20261203_233538_40c8b9.csv`, and `BIQUOTE_4H_FORWARD_TEST_REPORT.md`) were saved with `Status = COMPLETED`. At exit line `1023`, `forward_test_state.json` encountered a transient Windows `PermissionError: [WinError 5] Access is denied` during concurrent file read by the companion dashboard (`task-4289` exited code 1 after writing main results).

---

## 2. Exact Signal, Execution & Archive Outcomes

| Metric | Measured Result | Honest Interpretation |
|---|---:|---|
| **Total Scans (`Active` / `Data Blocks`)** | `576` (`576` / `0`) | Zero data-quality lockouts during active scans |
| **Unique Actionable Signals (`BUY` / `SELL`)** | **`2`** (`2` `BUY`, `0` `SELL`) | Valid live `S1_M5_DISP_ACTIVE` triggers using H1 fallback (`H4 < 200`) |
| **Duplicates Blocked / WAIT** | `20` / `574` | Duplicate guard verified active (`20` duplicate repeats blocked) |
| **Filled Trades / Closed Trades** | **`0` / `0`** | Both `BUY` LIMIT signals expired unfilled (`Expired = 2`, `SL = 0`, `TP = 0`) |
| **Performance Stats (`Win%`, `PF`, `Exp`, `Net R`, `MaxDD`)** | **`INSUFFICIENT DATA`** | **Zero closed trades (`Trades = 0`) — live accuracy cannot be claimed** |
| **Missed Significant Move Events** | `4` (`+26.33` to `+27.82` pts BULL) | Track A logged H4<200 diagnostic string; S1 lacked local M5/RVOL alignment |
| **Transport & API Uptime** | `96.59%` REST (`792` req, `27` err), `2` WS reconnects | Avg spread **`$0.14`**, avg age `1.27 s` (`max 24.66 s`) |

### Live Permanent 7-TF Historical Candle Archive Growth (`gold_desk.db` + `data/biquote_archive/`)
- **`M1`**: `744` bars (`2026-12-03T17:33:00Z -> 2026-12-04T17:28:00Z`) *(+444 new closed bars)*
- **`M5`**: `503` bars (`2026-12-02T21:35:00Z -> 2026-12-04T17:25:00Z`)
- **`M15`**: `263` bars | **`M30`**: `227` bars | **`H1`**: `186` bars | **`H4`**: **`185` bars** | **`D1`**: `500` bars

---

## 3. Continuation Plan (24h -> 48h -> 7d -> 30–90d)

- Launched a fresh unattended **24-hour continuation** run (`forward_test.py --provider biquote --hours 24 --config SCALPER_ONLY`) cleanly alongside the upgraded `continuous_shadow_service.py` daemon (`ai_lab/`) so both tracks continue collecting genuine closed fills and accumulating genuine H4 bars toward `200` (~15 remaining bars = ~60 trading hours) and multi-month M1 bars before running `--hours 48`, `--days 7`, and `--days 30..90` extensions.
