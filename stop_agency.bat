@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo Stopping AI Freelancing Agency ...
set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if exist "%PYTHON_EXE%" (
    "%PYTHON_EXE%" -c "import os, signal, subprocess; from pathlib import Path; from freelancing_agency.desktop.instance_lock import SingleInstanceLock; p = Path('data/agency.pid'); lock = SingleInstanceLock(p); data = lock.read_existing(); pid = data.get('pid') if data else None; print('Found PID:', pid); (subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], check=False) if pid else None); p.unlink(missing_ok=True)"
)

REM Ensure no orphaned Python/Streamlit listener from the agency remains on port 8501
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-NetTCPConnection -LocalPort 8501 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { $p = Get-Process -Id $_ -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -like 'python*') { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } }"

if exist "data\agency.pid" del /f /q "data\agency.pid" >nul 2>&1
echo [SUCCESS] AI Freelancing Agency stopped safely.
