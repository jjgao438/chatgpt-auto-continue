# Run explicitly from PowerShell after configuring the tray.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$startup = [Environment]::GetFolderPath('Startup')
$linkPath = Join-Path $startup 'ChatGPT Auto Continue.lnk'
if ($Remove) {
    if (Test-Path $linkPath) { Remove-Item -LiteralPath $linkPath }
    Write-Host 'Startup shortcut removed.'
    exit
}
$exe = Join-Path $PSScriptRoot 'ChatGPT-Auto-Continue.exe'
if (Test-Path $exe) {
    $target = $exe
    $arguments = ''
} else {
    $python = Get-Item -LiteralPath (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -ErrorAction Stop
    $target = $python.FullName
    $arguments = '"' + (Join-Path $PSScriptRoot 'dashboard.py') + '"'
}
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($linkPath)
$link.TargetPath = $target
$link.Arguments = $arguments
$link.WorkingDirectory = $PSScriptRoot
$link.Save()
Write-Host 'Startup shortcut installed. Dashboard opens stopped; explicitly start the task.'

