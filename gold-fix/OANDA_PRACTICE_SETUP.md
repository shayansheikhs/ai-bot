# Secure OANDA Practice Verification & Live Operations Manual

> **Permanent Safety Guarantees:**
> - Real-money execution is permanently locked (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`).
> - Never store API tokens inside git-tracked files or release ZIPs; use session environment variables or an untracked local `.env` inside `gold-fix/`.
> - Dashboard live OANDA mode (`strict_oanda=True`) refuses silent fallback to synthetic `DemoSource`.

---

## 1. Fresh Practice Token Setup (Local Only)

1. Log in to **OANDA fxTrade Practice** -> **Manage API Access** -> **Revoke** any prior shared token -> **Generate** a new practice API token.
2. Copy your **Practice Account ID** (e.g. `101-xxx-xxxxxxxx-001`) and **Practice Token**.
3. Set credentials cleanly in PowerShell (current terminal session):
   ```powershell
   cd c:\Users\shayan.shaikh\Downloads\gold-fix-fixed\gold-fix
   $env:OANDA_TOKEN = "<new-practice-token>"
   $env:OANDA_ACCOUNT_ID = "<practice-account-id>"
   $env:OANDA_ENV = "practice"
   ```
   Or save inside an untracked local `gold-fix\.env` file (automatically stripped from all release ZIP builds):
   ```ini
   OANDA_TOKEN=<new-practice-token>
   OANDA_ACCOUNT_ID=<practice-account-id>
   OANDA_ENV=practice
   ```

---

## 2. Independent OANDA Practice Connectivity Verification

Run the standalone verifier to confirm Practice account authentication, `XAU_USD` instrument specs, live bid/ask, `OandaPricingStream` heartbeat, quote freshness, reconnect readiness, and dashboard source classification:

```powershell
cd c:\Users\shayan.shaikh\Downloads\gold-fix-fixed\gold-fix
python verify_oanda_connection.py
```

---

## 3. Starting, Stopping, and Resuming the Bot

### Start Dashboard Server + Live Entry Scanner
```powershell
cd c:\Users\shayan.shaikh\Downloads\gold-fix-fixed\gold-fix
Start-Process python -ArgumentList "-u gold_ui_server.py"
Start-Process python -ArgumentList "-u live_entry_scanner.py"
```
Then open `http://127.0.0.1:8085` and switch source to **OANDA Practice** (or check `http://127.0.0.1:8085/api/system_health`).

### Stop Bot Cleanly
Press `Ctrl+C` in foreground consoles or run:
```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'gold_ui_server|live_entry_scanner|forward_test' } | ForEach-Object { Stop-Process -Id $_.ProcessId }
```

### Live Forward Testing Sessions (Authenticated OANDA Practice Only)
All durations write atomic JSON/CSV/Markdown telemetry + missed-move diagnostics into `logs/forward_tests/`:
- **4-Hour Session:** `python forward_test.py --hours 4`
- **24-Hour Session:** `python forward_test.py --hours 24`
- **48-Hour Session:** `python forward_test.py --hours 48`
- **7-Day Session:** `python forward_test.py --days 7`
- **30-Day Session:** `python forward_test.py --days 30`
- **90-Day Session:** `python forward_test.py --days 90`

### Safe Resume After Restart/Outage
Enforces strict 7-field validation (`source_class`, `is_simulated`, `account_id`, `instrument`, `strategy_version`, `config_fingerprint`, `last_observed_ts`) and automatically marks any pending/active positions across unobserved gaps as `AMBIGUOUS_GAP`:
```powershell
python forward_test.py --hours 24 --resume
```

### Reproducible Clean-Cache Historical Backtest
Regenerates the SHA-256 dataset/source/config manifest and runs the complete multi-window backtest:
```powershell
python research/full_production_bot_backtest.py --clean-cache
```
