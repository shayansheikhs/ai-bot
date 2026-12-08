# Gold Intelligence Desk (XAU/USD) — Installation & Roman Urdu Usage Guide

## 1. Prerequisites & Installation
- **OANDA-Only / Cross-Platform (Windows / Linux / Mac — No MT5 Required):**
  ```bash
  pip install -r requirements-oanda.txt
  ```
- **Windows Full Suite (Optional MetaTrader 5 Terminal Support):**
  ```powershell
  pip install -r requirements.txt
  ```

## 2. OANDA Practice Configuration (Safe Paper Mode)
1. `.env.example` ko `.env` naam se copy karein.
2. Apna **OANDA Practice** token `.env` mein likhein (kabhi kisi code ya ZIP mein token na rakhein):
   ```ini
   OANDA_TOKEN=your_practice_token_here
   OANDA_ACCOUNT_ID=    # Khali chhodein to auto-discover (agar sirf 1 account ho)
   OANDA_ENV=practice   # Practice-only enforced
   ```
3. Real-money auto-execution hamesha disabled rehta hai (`signals_only_mode: true` in `config.yaml`, `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`).

## 3. Running the System (Exact Commands)
- **Start OANDA Dashboard (`http://127.0.0.1:8085`):**
  ```powershell
  .\run_oanda.bat
  # Ya direct:
  python -u gold_ui_server.py
  ```
- **Run Complete Automated Test Suite:**
  ```powershell
  python -m pytest -q
  ```
- **Run Full Multi-Horizon Historical Validation & Monte Carlo:**
  ```powershell
  python -u research\full_historical_validation.py
  python -u research\monte_carlo_wf.py
  ```
- **Run Live OANDA Practice Forward Testing (4h / 24h / 48h / 7d):**
  ```powershell
  python -u forward_test.py --minutes 240
  python -u forward_test.py --hours 24 --stop-pkt "23:30"
  python -u forward_test.py --resume
  ```

## 4. Key Endpoints & Safety Controls
- **Dashboard & Heatmap Tab:** `http://127.0.0.1:8085` (`#view-chart` aur `#view-heatmap`)
- **System Health & Integrity:** `GET /api/system_health` (Feed class: `VERIFIED_OANDA_PRACTICE`, `VERIFIED_BROKER`, `DELAYED_WEB_FEED`, `SIMULATED`, `UNAVAILABLE`)
- **Strategy Registry (24 Strategies):** `GET /api/strategies`
- **Optional COMEX Order Flow:** `GET /api/comex_orderflow` (bina paid L2/Tape feed ke `UNAVAILABLE` rehta hai)
- **Emergency Stop:** Dashboard top-right button ya `POST /api/emergency_stop`. Active emergency stop band karne ke liye explicit confirmation (`confirm_recovery: true`) zaroori hai.

## 5. Known Limitations
- Bina licensed CME COMEX GC Futures MBO/Tape feed ke (Rithmic/dxFeed/CQG), true Bid/Ask Delta, CVD, Stacked Imbalances, Pulling/Stacking, aur Iceberg detection **UNAVAILABLE** rehte hain; sirf Candle-based Estimates (`ESTIMATED`) aur OTC Tick-Volume dikhta hai.
- Bina valid `OANDA_TOKEN` ke live OANDA Practice streaming forward tests nahi chal sakte (fallback web feed ko `DELAYED_WEB_FEED` label kiya jata hai aur kabhi OANDA live performance mein count nahi hota).
