@echo off
setlocal EnableDelayedExpansion
title Verify Biquote XAUUSD Connectivity
cd /d "%~dp0"
echo ============================================================
echo   GOLD DESK v4.1 - BIQUOTE FREE XAUUSD VERIFICATION
echo ============================================================
python --version >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Python not found on PATH.
    exit /b 1
)
python -c "import requests, websocket, tzdata, yaml" >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Missing required packages. Run: python -m pip install requests websocket-client tzdata pyyaml
    exit /b 1
)
python -u verify_biquote_connection.py
set "BQ_EXIT=!ERRORLEVEL!"
echo(
if "!BQ_EXIT!"=="0" (
    echo [OK] Biquote REST + SignalR + all 7 timeframes verified LIVE and TRADEABLE.
) else if "!BQ_EXIT!"=="3" (
    echo [OK-CLOSED] Biquote REST + SignalR + OHLC verified reachable, but XAUUSD market is currently CLOSED or stale - fail-closed safe.
) else (
    echo [FAILED] Biquote connectivity verification failed with exit code !BQ_EXIT!.
)
exit /b !BQ_EXIT!
