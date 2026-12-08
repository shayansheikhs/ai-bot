@echo off
setlocal EnableDelayedExpansion
title Resume Gold Desk Forward Test
cd /d "%~dp0"
if "%GOLD_DESK_SOURCE%"=="" (
    set "GOLD_DESK_SOURCE=biquote"
)
echo ============================================================
echo   RESUME PAPER FORWARD TEST (PROVIDER: %GOLD_DESK_SOURCE% · SCALPER_ONLY · v4.1)
echo ============================================================

powershell -NoProfile -Command "$exists = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and $_.CommandLine -like '*forward_test.py*' }; if ($exists) { Write-Host '[ERROR] forward_test.py is already running - duplicate process blocked.'; exit 1 }"
if !ERRORLEVEL! NEQ 0 exit /b 1

if not exist "logs\forward_tests\forward_test_state.json" (
    echo [ERROR] No saved state found at logs\forward_tests\forward_test_state.json. Run START_FORWARD_TEST.bat first.
    exit /b 1
)

python -u forward_test.py --provider %GOLD_DESK_SOURCE% --resume --config SCALPER_ONLY %*
exit /b !ERRORLEVEL!
