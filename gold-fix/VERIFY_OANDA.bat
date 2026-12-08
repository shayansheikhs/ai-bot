@echo off
title Verify OANDA Practice Connection
cd /d "%~dp0"
echo ============================================================
echo   GOLD DESK - OANDA PRACTICE CONNECTION VERIFICATION
echo ============================================================
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python not found on PATH.
    exit /b 1
)
python -c "import requests, tzdata, yaml" >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Missing required packages. Run: python -m pip install -r requirements-oanda.txt
    exit /b 1
)
if not exist ".env" (
    if "%OANDA_TOKEN%"=="" (
        echo [WARN] No local .env found and OANDA_TOKEN env var is not set.
        echo Copy .env.example to .env and add OANDA_TOKEN / OANDA_ACCOUNT_ID, or set PowerShell env vars.
    )
)
python -u verify_oanda_connection.py
set "V_EXIT=%ERRORLEVEL%"
echo.
if %V_EXIT% EQU 0 (
    echo [OK] OANDA Practice connection verified cleanly.
) else (
    echo [BLOCKED] Verification exited with code %V_EXIT%.
)
exit /b %V_EXIT%
