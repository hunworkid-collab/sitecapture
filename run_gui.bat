@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m site_capture.app
) else (
  python -m site_capture.app
)
if errorlevel 1 (
  pause
  exit /b 1
)
endlocal
