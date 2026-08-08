@echo off
chcp 65001 > nul
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name "SiteCapture" ^
    --paths "." ^
    --add-data "site_capture\resources;site_capture\resources" ^
    site_capture\app.py
if errorlevel 1 (
    pause
    exit /b 1
)
explorer "%CD%\dist\SiteCapture"
endlocal
