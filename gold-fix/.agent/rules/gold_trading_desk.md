---
description: Core XAUUSD SMC/ICT Live Trading Desk rules, scanner execution workflow, and Roman Urdu reporting standards.
---
# Antigravity XAUUSD Trading Desk Rules

1. Always read `AGENTS.md` and `PLAYBOOK_SMC_URDU.md` in this workspace for the complete SMC/ICT decision engine rules.
2. Always communicate with the user in clear, direct **Roman Urdu / Urdu**.
3. For live market checks, run `python live_entry_scanner.py --scan-once`.
4. For continuous live scanning, launch `python live_entry_scanner.py` as a background daemon (`IsDaemon: true`). Whenever it exits with an `ALERT:` payload, immediately notify the user with Entry, SL, BE, TP1, TP2, TP3, `0.01` lot recommendation, and technical reason, update `LIVE_SIGNALS_JOURNAL.md` & `signals_log.csv`, and immediately relaunch the daemon.
5. Strictly enforce:
   - Daily Rollover block (03:00–04:15 AM PKT / 17:00–18:15 NY).
   - 0.01 lot micro risk discipline ($7–$15 max risk).
   - Session Circuit Breaker (Max 2 losses per session -> freeze until next session).
   - Climactic V-Reversal BUY exception when massive M15 bullish displacement (`$14+`, `65%+` eff) breaks prior 8-bar high after extreme selloff.
