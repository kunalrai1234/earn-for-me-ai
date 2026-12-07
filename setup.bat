@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==================================================
echo   AI Freelancing Agency - First-Time Setup
echo ==================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11+ was not found on PATH.
    echo Please install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/5] Existing .venv found.
)

echo [2/5] Upgrading pip and installing dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    pause
    exit /b 1
)

if not exist "data" mkdir "data"
if not exist "logs" mkdir "logs"
if not exist "data\deliverables" mkdir "data\deliverables"
if not exist "data\browser_profiles" mkdir "data\browser_profiles"

echo [3/5] Initializing local SQLite database and agent registry ...
".venv\Scripts\python.exe" -c "from freelancing_agency.main import build_context; ctx = build_context(); print('Database initialized at:', ctx.db.db_path)"
if errorlevel 1 (
    echo [ERROR] Database initialization failed.
    pause
    exit /b 1
)

echo [4/5] Checking Playwright Chromium browser availability ...
".venv\Scripts\python.exe" -m playwright install chromium

echo [5/5] Creating Desktop shortcut "AI Freelancing Agency" ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\create_desktop_shortcut.ps1"

echo.
echo [SUCCESS] Setup complete! You can now double-click "AI Freelancing Agency" on your Desktop.
pause
