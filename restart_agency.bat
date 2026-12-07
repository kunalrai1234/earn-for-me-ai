@echo off
setlocal
cd /d "%~dp0"

echo Restarting AI Freelancing Agency ...
call "%~dp0stop_agency.bat"
timeout /t 2 /nobreak >nul
call "%~dp0start_agency.bat"
