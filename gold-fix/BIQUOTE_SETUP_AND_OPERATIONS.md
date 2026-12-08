# Gold Desk v4.1 — Biquote Setup & Operations Guide

## Overview
- **Strategy Version:** `v4.1` (`STRATEGY_VERSION_FROZEN = True`)
- **Production Config:** `SCALPER_ONLY` (`S1_M5_DISP_ACTIVE` actionable; Track A analysis-only)
- **Primary Free XAUUSD Data Provider:** **Biquote** (`https://biquote.io` — SignalR WebSocket streaming + REST OHLC & quotes, zero API key, zero paid subscription, zero MT5 installation)
- **Safety Lock:** `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False` (real-money execution permanently disabled; all orders/fills are paper simulation only)

---

## 1. Prerequisites (Windows PowerShell)
```powershell
cd C:\Users\shayan.shaikh\Downloads\gold-fix-fixed\gold-fix
python --version
python -m pip install -r requirements-oanda.txt websocket-client
```

Optional non-secret local configuration (copy `.env.example` to `.env`):
```powershell
Copy-Item .env.example .env
```
Key Biquote settings (zero secrets needed):
```ini
GOLD_DESK_SOURCE=biquote
BIQUOTE_BASE_URL=https://biquote.io
BIQUOTE_SYMBOL=XAUUSD
BIQUOTE_ENABLE_STREAM=1
BIQUOTE_MAX_QUOTE_AGE_SEC=60
BIQUOTE_POLL_INTERVAL_SEC=3
```

---

## 2. Verify Biquote Connectivity
```powershell
.\VERIFY_BIQUOTE.bat
```
Or directly via Python:
```powershell
python -u verify_biquote_connection.py
```
Exit codes:
- `0`: REST + SignalR + all 7 OHLC timeframes (`M1..D1`) verified and XAUUSD market is **OPEN & fresh**.
- `3`: API + SignalR + OHLC reachable, but XAUUSD market is **CLOSED** or quote age exceeds `BIQUOTE_MAX_QUOTE_AGE_SEC` (fail-closed safe `WAIT`).
- `1`: Network/API/schema failure.

---

## 3. Start Dashboard & Live Scanner
```powershell
$env:GOLD_DESK_SOURCE = "biquote"
.\START_BOT.bat
```
- Starts `gold_ui_server.py` on `http://127.0.0.1:8085` (prevents duplicate listeners on port `8085`).
- Starts `live_entry_scanner.py` (prevents duplicate background Python processes).
- Runs `CHECK_SYSTEM_HEALTH.bat` to verify `/api/status` and `/api/system_health`.

---

## 4. Paper Forward Testing (4h / 24h / 48h / 7d / 30d / 90d)
Start initial 4-hour test (Biquote Live, `SCALPER_ONLY`):
```powershell
$env:GOLD_DESK_SOURCE = "biquote"
.\START_FORWARD_TEST.bat --hours 4
```
Other durations:
```powershell
.\START_FORWARD_TEST.bat --hours 24
.\START_FORWARD_TEST.bat --hours 48
.\START_FORWARD_TEST.bat --days 7
.\START_FORWARD_TEST.bat --days 30
.\START_FORWARD_TEST.bat --days 90
```
Wait-for-interruption-safe resume (enforces strict metadata check: `provider`, `source_class`, `account_id`, `instrument`, `strategy_version`, `config_fingerprint`, `production_config`, `last_observed_ts`, and marks unobserved intervals as `AMBIGUOUS_GAP`):
```powershell
.\RESUME_FORWARD_TEST.bat --hours 24
```
All reports and atomic state files are saved to `logs\forward_tests\`:
- `forward_test_state.json`
- `<run_id>.json`, `<run_id>.csv`, `<run_id>.md`

---

## 5. Graceful Stop (Preserves State & Journals)
```powershell
.\STOP_BOT.bat
```
- Writes `logs\forward_tests\forward_test.stop` sentinel so any active `forward_test.py` process cleanly exits its loop, flushes final JSON/CSV/Markdown reports, atomic JSON state, and SQLite summary, and removes the sentinel.
- Waits up to 20 seconds for graceful exit before touching remaining scanner/server processes, ensuring zero corrupted journals.

---

## 6. Switching Back to OANDA Practice (If `XAU_USD` Becomes Available Later)
```powershell
$env:GOLD_DESK_SOURCE = "oanda"
.\VERIFY_OANDA.bat
.\START_BOT.bat
```
*(No code edits or re-backtesting required; Biquote and OANDA adapters remain isolated and never mix quotes/candles or downgrade silently.)*
