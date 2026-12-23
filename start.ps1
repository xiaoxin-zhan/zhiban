param([ValidateRange(1024,65535)][int]$Port = 8766, [switch]$ApiOnly, [ValidateRange(0,2147483647)][int]$MaintainerId = 0)
$ErrorActionPreference = 'Stop'
$previousMaintainer = $env:ZHIBAN_MAINTAINER_ID
Push-Location -LiteralPath (Join-Path $PSScriptRoot 'backend')
try {
$env:ZHIBAN_MAINTAINER_ID = "$MaintainerId"
$python = Join-Path $PWD '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv --without-pip .venv
    if ($LASTEXITCODE) { throw 'Python 3.11 is required.' }
}
& $python -c "import importlib.util as u;exit(int(not all(u.find_spec(m) for m in ['fastapi','sqlalchemy','uvicorn','pytest','httpx'])))"
if ($LASTEXITCODE) {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv pip install --python $python --cache-dir .uvcache --link-mode copy -r requirements.txt
    } else {
        python -m pip --python $python install --disable-pip-version-check -r requirements.txt
    }
    if ($LASTEXITCODE) { throw 'Could not install dependencies.' }
}
$entry = if ($ApiOnly) { 'app.main:api_only' } else { 'app.main:combined' }
$page = if ($ApiOnly) { 'docs' } else { '' }
Write-Host "Open http://127.0.0.1:$Port/$page  |  Ctrl+C to stop"
& $python -m uvicorn $entry --factory --host 127.0.0.1 --port $Port --no-access-log
if ($LASTEXITCODE) { throw 'Startup failed. Check the port and database.' }
} finally {
    $env:ZHIBAN_MAINTAINER_ID = $previousMaintainer
    Pop-Location
}
