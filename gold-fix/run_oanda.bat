@echo off
title Gold Intelligence Desk (OANDA Practice Mode)
cd /d "%~dp0"
set "GOLD_DESK_SOURCE=oanda"
python -u gold_ui_server.py
pause
