@echo off
REM Node.js install hona chahiye (nodejs.org). Dukascopy se XAUUSD M5 data data\ folder mein.
if not exist data mkdir data
npx -y dukascopy-node -i xauusd -from 2024-11-01 -to 2026-11-05 -t m5 -f csv -v true -fl false -dir data -bs 15 -bp 200
pause
