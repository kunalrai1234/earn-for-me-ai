@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] .venv\Scripts\python.exe not found. Run setup.bat first.
    pause
    exit /b 1
)

echo ==================================================
echo   Earn for Me AI - Local Browser Worker
echo ==================================================
echo Executing queued local browser tasks (outbound-only, localhost Chrome)...
"%PYTHON_EXE%" -m freelancing_agency.browser.local_worker
