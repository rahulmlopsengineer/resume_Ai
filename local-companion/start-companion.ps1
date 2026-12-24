param(
  [string]$AllowedOrigins = "",
  [int]$Port = 43110
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

if (-not (Test-Path ".venv\Scripts\python.exe")) {
  Write-Host "Virtual environment not found. Running install-windows.ps1 first..."
  & "$ScriptDir\install-windows.ps1" -Port $Port
}

if ($AllowedOrigins) {
  $env:COMPANION_ALLOWED_ORIGINS = $AllowedOrigins
}
$env:COMPANION_PORT = "$Port"

Write-Host "Starting ResumeAI Local Companion on http://127.0.0.1:$Port ..."
Write-Host "Open http://127.0.0.1:$Port/ in your browser to view the pairing code or authorize a Vercel HTTPS origin."
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $Port
