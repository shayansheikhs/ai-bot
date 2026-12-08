#!/usr/bin/env bash
# Dukascopy se free XAUUSD spot M5 (bid, UTC) history download karta hai. Node.js zaroori hai.
# Usage: ./download_dukascopy.sh 2024-11-01 2026-11-05
FROM=${1:-2024-11-01}; TO=${2:-$(date -u +%F)}
mkdir -p data && npx -y dukascopy-node -i xauusd -from "$FROM" -to "$TO" -t m5 -f csv -v true -fl false -dir data -bs 15 -bp 200
echo "Phir chalayein: python replay_backtest.py --csv data/<file>.csv --balance 150 --profiles session_aware,htf_align"
