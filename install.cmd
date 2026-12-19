@echo off
setlocal
cd /d "%~dp0"
echo ChatGPT Auto Continue - local installation
if exist ".venv\Scripts\python.exe" goto :deps
where py.exe >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
    if exist ".venv\Scripts\python.exe" goto :deps
)
python -c "import sys; exit(int(sys.version_info[:2] < (3, 9)))" >nul 2>&1
if errorlevel 1 goto :no_python
python -m venv .venv
if errorlevel 1 goto :failed
:deps
".venv\Scripts\python.exe" -c "import tkinter as tk; r=tk.Tk(); r.withdraw(); r.destroy()"
if errorlevel 1 (
    echo Python Tcl/Tk is unavailable. Repair Python with Tcl/Tk support, then retry.
    goto :failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m unittest discover -s tests -v
if errorlevel 1 goto :failed
echo Installation complete. Double-click start-dashboard.cmd.
pause
exit /b 0
:no_python
echo Python 3.9 or newer is required. Install Python and run this file again.
echo https://www.python.org/downloads/windows/
pause
exit /b 1
:failed
echo Installation failed. Check the error above. No monitoring has been started.
pause
exit /b 1
