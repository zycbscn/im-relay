$ErrorActionPreference = "Stop"

$desktop = $PSScriptRoot
$venv = Join-Path $desktop ".venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host "creating virtualenv..."
    python -m virtualenv -q $venv
}

Write-Host "installing build dependencies..."
& $python -m pip install -q --disable-pip-version-check pywebview==5.3.2 pyinstaller==6.11.1 pystray==0.19.5 pillow

Write-Host "building with pyinstaller..."
& (Join-Path $venv "Scripts\pyinstaller.exe") `
    --noconfirm --clean --windowed --onedir `
    --name IMRelay `
    --icon (Join-Path $desktop "app.ico") `
    --collect-all webview `
    --collect-all clr_loader `
    --collect-all pystray `
    --collect-all PIL `
    --distpath (Join-Path $desktop "dist") `
    --workpath (Join-Path $desktop "build") `
    --specpath $desktop `
    (Join-Path $desktop "desktop.py")

$exe = Join-Path $desktop "dist\IMRelay\IMRelay.exe"
if (Test-Path -LiteralPath $exe) {
    Copy-Item -LiteralPath (Join-Path $desktop "app.ico") -Destination (Join-Path $desktop "dist\IMRelay\app.ico") -Force
    Write-Host "build ok: $exe"
} else {
    throw "build failed: $exe not found"
}