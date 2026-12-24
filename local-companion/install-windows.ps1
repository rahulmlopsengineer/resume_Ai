param(
  [string]$AllowedOrigins = "http://localhost:3000,http://127.0.0.1:3000",
  [int]$Port = 43110
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

if (-not (Test-Path ".venv")) {
  py -3 -m venv .venv
}

.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Write-Host ""
Write-Host "ResumeAI Local Companion installed successfully."
Write-Host "Allowed origins: $AllowedOrigins"
Write-Host "Run .\start-companion.ps1 (or double-click start-companion.bat) to start on http://127.0.0.1:$Port"
