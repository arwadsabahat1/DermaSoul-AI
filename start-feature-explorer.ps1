$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExecutable = Join-Path $projectDirectory 'backend\venv\Scripts\python.exe'
$builder = Join-Path $projectDirectory 'tools\feature-explorer\build.py'
$htmlFile = Join-Path $projectDirectory 'tools\feature-explorer\index.html'
if (-not (Test-Path -LiteralPath $pythonExecutable -PathType Leaf)) {
    throw 'Backend Python environment is missing. The explorer uses Python only to refresh source locations; it does not start the backend.'
}
& $pythonExecutable -B $builder
if ($LASTEXITCODE -ne 0) { throw 'Feature-map validation failed. The previous HTML snapshot was not replaced.' }
$htmlUrl = ([System.Uri]$htmlFile).AbsoluteUri
$chromeExecutable = Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
if (Test-Path -LiteralPath $chromeExecutable -PathType Leaf) {
    Start-Process -FilePath $chromeExecutable -ArgumentList $htmlUrl
} else {
    Start-Process $htmlUrl
}
Write-Host "Feature explorer ready: $htmlFile"
Write-Host 'Read-only, offline page. No editor, backend, database or AI worker was started.'
