@echo off
setlocal EnableDelayedExpansion
title Start Gold Intelligence Desk Bot
cd /d "%~dp0"
echo ============================================================
echo   GOLD DESK v4.1 - SCALPER_ONLY OPERATIONS STARTUP
echo ============================================================
python --version >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Python not found on PATH.
    exit /b 1
)
python -c "import requests, websocket, tzdata, yaml" >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
    echo [INFO] Installing required Python dependencies...
    python -m pip install -r requirements-oanda.txt websocket-client
    if !ERRORLEVEL! NEQ 0 (
        echo [ERROR] Dependency installation failed.
        exit /b 1
    )
)

echo [1/4] Checking frozen production configuration...
python -c "import gold_config as cfg, production_policy as pp; assert cfg.STRATEGY_VERSION=='v4.1' and cfg.STRATEGY_VERSION_FROZEN and not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT and pp.get_production_config()=='SCALPER_ONLY', 'Config check failed'; print('  Config OK:', pp.get_production_config(), cfg.STRATEGY_VERSION, 'RealMoneyDisabled:', not cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT)"
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Production config validation failed!
    exit /b 1
)

if "%GOLD_DESK_SOURCE%"=="" (
    set "GOLD_DESK_SOURCE=biquote"
)

echo [2/4] Verifying active market data provider ^(%GOLD_DESK_SOURCE%^)...
if /I "%GOLD_DESK_SOURCE%"=="biquote" (
    python -u verify_biquote_connection.py >nul 2>&1
    set "BQ_RC=!ERRORLEVEL!"
    if "!BQ_RC!"=="0" (
        echo   [OK] Biquote XAUUSD SignalR + REST verified LIVE and tradeable.
    ) else if "!BQ_RC!"=="3" (
        echo   [OK] Biquote XAUUSD SignalR + REST reachable - market CLOSED / fail-closed WAIT.
    ) else (
        echo   [ERROR] Biquote verification failed with code !BQ_RC!. Strict no-fallback active.
        exit /b 1
    )
) else if /I "%GOLD_DESK_SOURCE%"=="oanda" (
    python -u verify_oanda_connection.py >nul 2>&1
    set "OA_RC=!ERRORLEVEL!"
    if "!OA_RC!"=="0" (
        echo   [OK] Authenticated OANDA Practice verified.
    ) else (
        echo   [ERROR] OANDA Practice unavailable ^(code !OA_RC!^). Set GOLD_DESK_SOURCE=biquote for free XAUUSD feed.
        exit /b 2
    )
)

echo [3/4] Starting Dashboard Server ^(preventing duplicates on port 5045^)...
powershell -NoProfile -Command "$env:GOLD_DESK_SOURCE='%GOLD_DESK_SOURCE%'; if (Get-NetTCPConnection -LocalPort 5045 -State Listen -ErrorAction SilentlyContinue) { Write-Host '  [INFO] Dashboard already listening on http://127.0.0.1:5045' } else { Start-Process -FilePath 'python' -ArgumentList '-u','gold_ui_server.py' -WorkingDirectory '%CD%' -WindowStyle Hidden }"
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Failed launching dashboard server.
    exit /b 1
)

echo [4/4] Starting Live Entry Scanner ^(preventing duplicates^)...
powershell -NoProfile -Command "$env:GOLD_DESK_SOURCE='%GOLD_DESK_SOURCE%'; $exists = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and $_.CommandLine -like '*live_entry_scanner.py*' }; if ($exists) { Write-Host '  [INFO] live_entry_scanner.py already running' } else { Start-Process -FilePath 'python' -ArgumentList '-u','live_entry_scanner.py' -WorkingDirectory '%CD%' -WindowStyle Hidden }"
if !ERRORLEVEL! NEQ 0 (
    echo [ERROR] Failed launching live_entry_scanner.py.
    exit /b 1
)

powershell -NoProfile -Command "Start-Sleep -Seconds 4"
start "" "http://127.0.0.1:5045"
call "%~dp0CHECK_SYSTEM_HEALTH.bat"
exit /b !ERRORLEVEL!
