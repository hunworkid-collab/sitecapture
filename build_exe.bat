@echo off
chcp 65001 > nul
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
set "MODE=--onedir"
set "OUTPUT=%CD%\dist\SiteCapture"
if /i "%~1"=="--onefile" (
    set "MODE=--onefile"
    set "OUTPUT=%CD%\dist"
)
"%PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    %MODE% ^
    --windowed ^
    --name "SiteCapture" ^
    --paths "." ^
    --add-data "site_capture\resources;site_capture\resources" ^
    site_capture\app.py
if errorlevel 1 (
    pause
    exit /b 1
)
start "" /wait "%OUTPUT%\SiteCapture.exe" --check-install
if errorlevel 1 (
    echo 배포본 실행 또는 A2Z 글꼴 검증 실패
    pause
    exit /b 1
)
explorer "%OUTPUT%"
endlocal
