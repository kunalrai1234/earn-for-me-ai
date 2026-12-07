@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   AI Freelancing Agency - System Diagnostics
echo ==================================================
echo.

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [FAIL] .venv\Scripts\python.exe not found. Run setup.bat first.
    exit /b 1
)

"%PYTHON_EXE%" -c "import sys; print('[OK] Python:', sys.version.split()[0])"
"%PYTHON_EXE%" -m py_compile dashboard/app.py && echo [OK] dashboard/app.py syntax valid || echo [FAIL] dashboard/app.py syntax error
"%PYTHON_EXE%" -c "import streamlit, apscheduler, pystray, keyring, pandas, openpyxl, pymupdf; print('[OK] Core GUI, scheduler, tray, keyring, spreadsheet, PDF packages present')"
"%PYTHON_EXE%" -c "from freelancing_agency.main import build_context; from freelancing_agency.desktop.instance_lock import is_port_in_use; ctx = build_context(); print('[OK] SQLite DB ready:', ctx.db.db_path); print('[INFO] Port 8501 in use:', is_port_in_use('127.0.0.1', 8501))"
"%PYTHON_EXE%" -c "import freelancing_agency.database; from freelancing_agency.security import SecretStore; s = SecretStore(); print('[OK] Gemini API key configured:', bool(s.get_secret('GEMINI_API_KEY'))); print('[OK] Telegram Bot token configured:', bool(s.get_secret('TELEGRAM_BOT_TOKEN')))"

echo.
echo Diagnostics finished.
