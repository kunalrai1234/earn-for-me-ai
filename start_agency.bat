@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Virtual environment not found. Running setup.bat first...
    call "%~dp0setup.bat"
    if not exist "%PYTHON_EXE%" exit /b 1
)

if not exist "data" mkdir "data"
if not exist "logs" mkdir "logs"

REM Check if an active instance already holds data\agency.pid or port 8501
"%PYTHON_EXE%" -c "import sys; from pathlib import Path; from freelancing_agency.desktop.instance_lock import SingleInstanceLock, is_port_in_use; lock = SingleInstanceLock(Path('data/agency.pid')); existing = lock.read_existing(); running = bool(existing and is_port_in_use('127.0.0.1', int(existing.get('dashboard_port', 8501)))); sys.exit(2 if running else 0)"
if errorlevel 2 (
    echo [INFO] AI Freelancing Agency is already running. Opening dashboard in browser...
    start "" "http://127.0.0.1:8501"
    exit /b 0
)

echo [INFO] Starting AI Freelancing Agency in standby mode with system tray + dashboard...
start "AI Freelancing Agency" /MIN "%PYTHON_EXE%" -m freelancing_agency.desktop.tray_app
exit /b 0
