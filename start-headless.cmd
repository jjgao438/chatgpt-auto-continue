@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install.cmd first.
    pause
    exit /b 1
)
if not exist "settings.json" (
    echo Configure and save settings in start-dashboard.cmd first.
    pause
    exit /b 1
)
echo The task will use saved settings, attempt at most once per interval, and can switch the current conversation.
choice /m "Start lightweight scheduler without dashboard"
if errorlevel 2 exit /b 0
".venv\Scripts\python.exe" main.py loop
if errorlevel 1 pause
