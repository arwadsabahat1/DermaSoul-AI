$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExecutable = Join-Path $projectDirectory 'backend\venv\Scripts\python.exe'
$dashboardScript = Join-Path $projectDirectory 'tests\dashboard\server.py'
$logDirectory = Join-Path $projectDirectory '.tools\test-dashboard'
$dashboardUrl = 'http://127.0.0.1:8766'
if (-not (Test-Path -LiteralPath $pythonExecutable)) { throw 'Backend virtual environment is missing. Run the project setup first.' }
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$existing = $null
try { $existing = Invoke-RestMethod -Uri "$dashboardUrl/health" -TimeoutSec 2 } catch {}
if ($existing -and $existing.service -eq 'dermasoul-local-test-dashboard') {
    Write-Host "Test dashboard is already running: $dashboardUrl"
} else {
    Start-Process -FilePath $pythonExecutable -ArgumentList @('-B', ('"' + $dashboardScript + '"'), '--port', '8766') `
        -WorkingDirectory $projectDirectory -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDirectory 'server.stdout.log') `
        -RedirectStandardError (Join-Path $logDirectory 'server.stderr.log') | Out-Null
    $ready = $false
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            $result = Invoke-RestMethod -Uri "$dashboardUrl/health" -TimeoutSec 2
            if ($result.service -eq 'dermasoul-local-test-dashboard') { $ready = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw "Dashboard did not start. Check $logDirectory\server.stderr.log" }
    Write-Host "Test dashboard ready: $dashboardUrl"
}
$chromeExecutable = Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
if (Test-Path -LiteralPath $chromeExecutable) { Start-Process -FilePath $chromeExecutable -ArgumentList $dashboardUrl }
else { Start-Process $dashboardUrl }
Write-Host 'Choose Full automated suite, then press Run tests. Existing app services remain running.'
