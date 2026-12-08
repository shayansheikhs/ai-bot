#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export GOLD_DESK_SOURCE=oanda
python3 -u gold_ui_server.py
