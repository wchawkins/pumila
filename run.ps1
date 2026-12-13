# Developer launcher for Windows (the twin of run.sh): create .venv, install smolcoder in editable mode,
# start the web UI. Run from PowerShell:  .\run.ps1   (extra arguments go to `smolcoder serve`)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) {
    Write-Host "Creating virtual environment in .venv..."
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv } else { python -m venv .venv }
    if ($LASTEXITCODE -ne 0) { throw "Couldn't create .venv: install Python 3.11+ from python.org" }
}

# Reinstall only when pyproject.toml changes.
$stamp = ".venv\.deps-ok"
if (-not (Test-Path $stamp) -or (Get-Item pyproject.toml).LastWriteTime -gt (Get-Item $stamp).LastWriteTime) {
    .venv\Scripts\python -m pip install --quiet --upgrade pip
    .venv\Scripts\python -m pip install --quiet -e ".[dev]"
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    New-Item -ItemType File -Force $stamp | Out-Null
}

try {
    Invoke-RestMethod -TimeoutSec 2 http://localhost:11434/api/version | Out-Null
} catch {
    Write-Host "Ollama isn't responding on localhost:11434. Start Ollama, or run: .venv\Scripts\smolcoder setup"
}

$port = if ($env:PORT) { $env:PORT } else { "8000" }
& .venv\Scripts\smolcoder serve --port $port @args
exit $LASTEXITCODE
