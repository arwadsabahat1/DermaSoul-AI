$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath (Join-Path $ProjectRoot 'backend')
while ($true) {
    & '.\venv\Scripts\python.exe' -B -m app.workers.analysis_worker
    if ($LASTEXITCODE -eq 0) { break }
    Write-Warning 'Analysis worker stopped unexpectedly; restarting in 3 seconds.'
    Start-Sleep -Seconds 3
}
