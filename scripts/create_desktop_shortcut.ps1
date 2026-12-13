$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TargetBat = Join-Path $RepoRoot "start_agency.bat"

if (-not (Test-Path $TargetBat)) {
    throw "start_agency.bat not found at $TargetBat"
}

$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "Earn for Me AI.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetBat
$Shortcut.WorkingDirectory = $RepoRoot
$Shortcut.Description = "Earn for Me AI - Autonomous Multi-Agent Freelancing Agency"
$Shortcut.WindowStyle = 7

$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$IconCandidate = Join-Path $RepoRoot "data\agency.ico"
if (Test-Path $IconCandidate) {
    $Shortcut.IconLocation = $IconCandidate
} elseif (Test-Path $PythonExe) {
    $Shortcut.IconLocation = "$PythonExe,0"
}

$Shortcut.Save()
Write-Output "Created desktop shortcut: $ShortcutPath -> $TargetBat"
