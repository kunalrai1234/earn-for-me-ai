@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   AI Freelancing Agency - Safe Update
echo ==================================================

where git >nul 2>&1
if not errorlevel 1 (
    if exist ".git" (
        git remote | findstr /r "." >nul 2>&1
        if not errorlevel 1 (
            echo [1/3] Pulling latest updates from git remote...
            git pull --ff-only
        ) else (
            echo [1/3] Local git repository only ^(no remote configured^); skipping git pull.
        )
    )
)

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] .venv missing. Please run setup.bat first.
    pause
    exit /b 1
)

echo [2/3] Updating Python dependencies...
"%PYTHON_EXE%" -m pip install -r requirements.txt

echo [3/3] Checking database schema and running quick syntax check...
"%PYTHON_EXE%" -m py_compile dashboard/app.py
"%PYTHON_EXE%" -c "from freelancing_agency.main import build_context; ctx = build_context(); print('Schema OK at', ctx.db.db_path)"

echo [SUCCESS] Update check complete.
pause
