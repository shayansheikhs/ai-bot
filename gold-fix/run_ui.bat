@echo off
title Gold MT5 Trading Desk UI
color 0E
echo ========================================================
echo    Starting Gold Autonomous Trading Desk UI...
echo ========================================================
cd /d "%~dp0"

set "PY_EXE="
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Python\bin\python.exe" set "PY_EXE=%LOCALAPPDATA%\Python\bin\python.exe"
if not defined PY_EXE where py.exe >nul 2>&1 && set "PY_EXE=py"
if not defined PY_EXE set "PY_EXE=python"

"%PY_EXE%" gold_ui_server.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Server band ho gaya ya Python nahi mila.
    pause
)
pause
