$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Venv = Join-Path $ProjectRoot ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Pip = Join-Path $Venv "Scripts\pip.exe"

Set-Location $ProjectRoot

if (!(Test-Path $Python)) {
    python -m venv .venv
}

& $Python -m pip install --upgrade pip
& $Pip install -r requirements.txt

Write-Host "Bootstrap complete."
Write-Host "Next: place Google OAuth JSON at secrets\client_secret.json, then run:"
Write-Host ".\.venv\Scripts\python.exe -m yt_ai_agent auth"
