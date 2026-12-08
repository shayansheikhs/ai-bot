@echo off
setlocal EnableDelayedExpansion
title Start Gold Desk Forward Test
cd /d "%~dp0"
if "%GOLD_DESK_SOURCE%"=="" (
    set "GOLD_DESK_SOURCE=biquote"
)
echo ============================================================
echo   PAPER FORWARD TEST (PROVIDER: %GOLD_DESK_SOURCE% · SCALPER_ONLY · v4.1 FROZEN)
echo   Usage: START_FORWARD_TEST.bat [--hours 4^|--hours 24^|--days 7^|--days 30^|--days 90^|--resume]
echo ============================================================

powershell -NoProfile -Command "$exists = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and $_.CommandLine -like '*forward_test.py*' }; if ($exists) { Write-Host '[ERROR] forward_test.py is already running - duplicate process blocked.'; exit 1 }"
if !ERRORLEVEL! NEQ 0 exit /b 1

if /I "%GOLD_DESK_SOURCE%"=="oanda" (
    python -u verify_oanda_connection.py
    if !ERRORLEVEL! NEQ 0 (
        echo [BLOCKED] OANDA Practice XAU_USD unavailable. Set GOLD_DESK_SOURCE=biquote or supply valid XAU_USD credentials.
        exit /b 2
    )
) else (
    python -u verify_biquote_connection.py
    set "BQ_CHK=!ERRORLEVEL!"
    if not "!BQ_CHK!"=="0" if not "!BQ_CHK!"=="3" (
        echo [BLOCKED] Biquote API verification failed with code !BQ_CHK!.
        exit /b 1
    )
)

set "HAS_PROVIDER=0"
for %%A in (%*) do (
    if /I "%%~A"=="--provider" set "HAS_PROVIDER=1"
)

if "%~1"=="" (
    python -u forward_test.py --provider %GOLD_DESK_SOURCE% --hours 4 --config SCALPER_ONLY
) else if "!HAS_PROVIDER!"=="1" (
    python -u forward_test.py %* --config SCALPER_ONLY
) else (
    python -u forward_test.py --provider %GOLD_DESK_SOURCE% %* --config SCALPER_ONLY
)
exit /b !ERRORLEVEL!
