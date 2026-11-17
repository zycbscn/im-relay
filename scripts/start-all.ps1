$ErrorActionPreference = "SilentlyContinue"

$root = "D:\projects\im-relay"
$serverPython = Join-Path $root "server\.venv\Scripts\python.exe"
$serverDir = Join-Path $root "server"
$serverLog = Join-Path $root "server\data\server.log"
$serverErr = Join-Path $root "server\data\server.err.log"
$adminToken = if ($env:IM_RELAY_ADMIN_TOKEN) { $env:IM_RELAY_ADMIN_TOKEN } else { "dev-admin-token" }
$port = 8010

New-Item -ItemType Directory -Force -Path (Join-Path $root "server\data") | Out-Null

$listening = Test-NetConnection -ComputerName 127.0.0.1 -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue
if (-not $listening) {
    Start-Process -FilePath $serverPython `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$port" `
        -WorkingDirectory $serverDir -WindowStyle Hidden `
        -RedirectStandardOutput $serverLog -RedirectStandardError $serverErr
    Start-Sleep -Seconds 4
}

for ($i = 0; $i -lt 15; $i++) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 3
        if ($health.ok) { break }
    } catch {
        Start-Sleep -Seconds 2
    }
}

try {
    $headers = @{ Authorization = "Bearer $adminToken" }
    Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/agent/start" -Method Post -Headers $headers -TimeoutSec 20 | Out-Null
} catch {
    Write-Output "agent start skipped: $($_.Exception.Message)"
}

Write-Output "IM Relay ready on http://127.0.0.1:$port/"