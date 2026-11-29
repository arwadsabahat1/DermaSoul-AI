<#
DermaSoul AI - start the backend and the frontend in two new PowerShell windows.
Run setup.ps1 once before using this.

    powershell -ExecutionPolicy Bypass -File .\start.ps1
#>
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"

if (-not (Test-Path (Join-Path $Backend "venv\Scripts\python.exe"))) {
    Write-Host "Backend environment not found - run setup.ps1 first." -ForegroundColor Red
    exit 1
}
Push-Location -LiteralPath $Backend
try {
    & '.\venv\Scripts\python.exe' -B -m app.scripts.migrate_email_verification
    if ($LASTEXITCODE -ne 0) { throw 'Email-verification migration failed; startup stopped.' }
    & '.\venv\Scripts\python.exe' -B -m app.scripts.migrate_analysis_queue
    if ($LASTEXITCODE -ne 0) { throw 'Analysis queue migration failed; startup stopped.' }
} finally { Pop-Location }
Start-Process powershell -WindowStyle Hidden -WorkingDirectory $Backend -ArgumentList @(
    "-NoExit", "-Command",
    ".\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8010")
Start-Process powershell -WindowStyle Hidden -WorkingDirectory $Frontend -ArgumentList @("-NoExit", "-Command", "npm.cmd run dev")
Start-Process powershell -WindowStyle Hidden -WorkingDirectory $Root -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $Root 'start-analysis-worker.ps1') + '"'))
Write-Host 'Analysis worker started (one analysis at a time; restarts after failures).'
Write-Host "Backend : http://127.0.0.1:8010/health"
Write-Host "Frontend: http://localhost:5173  (opens once Vite has started)"
