$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Anchors = Join-Path $Root "anchors.bin"

if (-not (Test-Path $Python)) {
    throw "Missing .venv. Follow ops/host-node/README.md first."
}
if (-not (Test-Path $Anchors)) {
    throw "Missing anchors.bin. Build it with: $Python ops/host-node/build-host-anchors.py"
}

& $Python -c "import websockets"
if ($LASTEXITCODE -ne 0) {
    throw "Missing Python dependency 'websockets'. Run: $Python -m pip install -r requirements.txt"
}

& $Python (Join-Path $Root "lweb13_bus.py") --anchors $Anchors @args
exit $LASTEXITCODE
