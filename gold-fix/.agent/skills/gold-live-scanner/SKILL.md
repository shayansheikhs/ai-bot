---
name: gold-live-scanner
description: Run the portable Antigravity XAUUSD live SMC/ICT scanner (1-second tick + Fast M5 Sniper + M15 Stair-Step + Climactic V-Reversal BUY + 9-Agent Floor Audit) and deliver real-time trade signals in Roman Urdu.
---
# Gold Live Scanner Skill (XAUUSD)

Use this skill whenever the user asks to scan XAUUSD live, check if a trade is forming, start/restart the live scanner, or review trade logs.

## Step 1: Instant Live Market Audit
Run:
```powershell
python live_entry_scanner.py --scan-once
```
Report in Roman Urdu:
- Live Bid / Ask
- 4H Trend, 1H ADX, 15M RVOL, CVD Orderflow
- Asia High / Low, PDH / PDL, Rolling M15 8-bar High / Low
- 9-Agent SELL & BUY Scores and exact reason if waiting

## Step 2: Start Continuous Background Scanner
Launch `live_entry_scanner.py` as a background daemon (`IsDaemon: true`, `WaitMsBeforeAsync: 500`):
```powershell
python live_entry_scanner.py
```

## Step 3: When an Alert Fires
When the background task finishes with `ALERT:{...}`:
1. Present the signal clearly in Roman Urdu with **Entry, SL, Break-Even Trigger, TP1, TP2, TP3, `0.01` lot**, and the exact SMC technical reason.
2. Verify it is logged in `signals_log.csv` and update `LIVE_SIGNALS_JOURNAL.md`.
3. Immediately relaunch `python live_entry_scanner.py` in the background so scanning continues 24/7.
