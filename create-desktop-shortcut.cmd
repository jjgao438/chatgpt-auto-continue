@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Run install.cmd first.
    pause
    exit /b 1
)
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $r=(Get-Location).Path; $d=[Environment]::GetFolderPath('Desktop'); if(-not $d){throw 'Desktop folder not found'}; $s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut((Join-Path $d 'ChatGPT-Timer.lnk')); $l.TargetPath=Join-Path $r '.venv\Scripts\pythonw.exe'; $l.Arguments=[char]34+(Join-Path $r 'dashboard.py')+[char]34; $l.WorkingDirectory=$r; $l.Description='ChatGPT Timer'; $l.Save(); Write-Host 'Desktop shortcut created.'"
if errorlevel 1 echo Could not create shortcut.
pause
