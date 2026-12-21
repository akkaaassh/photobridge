@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1"
if errorlevel 1 (
  echo.
  echo Installation did not finish. Read the message above.
  pause
  exit /b 1
)
echo.
echo PhotoBridge is installed. Use the Start menu or desktop shortcut.
pause
