@echo off
title Stop Gold Intelligence Desk Bot
cd /d "%~dp0"
echo Stopping Gold Desk background processes gracefully (forward_test, live_entry_scanner, gold_ui_server)...
if not exist "logs\forward_tests" mkdir "logs\forward_tests"
echo stop>"logs\forward_tests\forward_test.stop"

powershell -NoProfile -Command ^
  "$sentinel = Join-Path (Get-Location) 'logs\forward_tests\forward_test.stop';" ^
  "$deadline = (Get-Date).AddSeconds(20);" ^
  "while ((Get-Date) -lt $deadline) {" ^
  "  $ft = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and $_.CommandLine -like '*forward_test.py*' };" ^
  "  if (-not $ft) { break }" ^
  "  Write-Host ('Waiting for forward_test.py PID(s) ' + (($ft | ForEach-Object { $_.ProcessId }) -join ', ') + ' to flush state/reports/journal...');" ^
  "  Start-Sleep -Seconds 1;" ^
  "}" ^
  "$targets = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and ($_.CommandLine -like '*forward_test.py*' -or $_.CommandLine -like '*live_entry_scanner.py*' -or $_.CommandLine -like '*gold_ui_server.py*') };" ^
  "foreach ($proc in $targets) {" ^
  "  $pidVal = [int]$proc.ProcessId;" ^
  "  $pObj = Get-Process -Id $pidVal -ErrorAction SilentlyContinue;" ^
  "  if ($null -eq $pObj) { continue }" ^
  "  $exitedGracefully = $false;" ^
  "  try {" ^
  "    if ($pObj.MainWindowHandle -ne 0) {" ^
  "      $null = $pObj.CloseMainWindow();" ^
  "      $exitedGracefully = $pObj.WaitForExit(3000);" ^
  "    }" ^
  "  } catch {}" ^
  "  if ($exitedGracefully) {" ^
  "    Write-Host ('PID ' + $pidVal + ' exited gracefully: ' + $proc.CommandLine);" ^
  "  } else {" ^
  "    Write-Host ('PID ' + $pidVal + ' did not exit within grace window; stopping fallback: ' + $proc.CommandLine);" ^
  "    Stop-Process -Id $pidVal -Force -ErrorAction SilentlyContinue;" ^
  "  }" ^
  "}" ^
  "if (Test-Path $sentinel) { Remove-Item -Force $sentinel -ErrorAction SilentlyContinue };" ^
  "$left = Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and ($_.CommandLine -like '*forward_test.py*' -or $_.CommandLine -like '*live_entry_scanner.py*' -or $_.CommandLine -like '*gold_ui_server.py*') };" ^
  "if ($left) { Write-Host 'WARNING: Remaining processes detected:'; $left | ForEach-Object { Write-Host ('  PID ' + $_.ProcessId + ': ' + $_.CommandLine) }; exit 1 } else { Write-Host 'Verified: 0 Gold Desk processes remaining.' }"
if %ERRORLEVEL% NEQ 0 exit /b 1
echo Done. Safe shutdown complete.
