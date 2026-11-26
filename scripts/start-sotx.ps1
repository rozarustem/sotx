# Starts Sotx in Docker (Django + PostgreSQL) and opens it in the browser.
# Used by the "Sotx" desktop shortcut; can also be run by hand: powershell -File scripts\start-sotx.ps1
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$url = "http://localhost:8001/"

function Test-DockerRunning {
    docker info --format "{{.ServerVersion}}" *> $null
    return $LASTEXITCODE -eq 0
}

Write-Host "Sotx ishga tushirilmoqda..." -ForegroundColor Cyan

if (-not (Test-DockerRunning)) {
    Write-Host "Docker Desktop yoqilmoqda (1-2 daqiqa)..."
    Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
    for ($i = 0; $i -lt 90 -and -not (Test-DockerRunning); $i++) { Start-Sleep -Seconds 2 }
    if (-not (Test-DockerRunning)) { Write-Host "Docker Desktop ishga tushmadi." -ForegroundColor Red; Read-Host "Yopish uchun Enter"; exit 1 }
}

Set-Location $project
docker compose up -d
if ($LASTEXITCODE -ne 0) { Write-Host "Konteynerlarni yoqib bo'lmadi." -ForegroundColor Red; Read-Host "Yopish uchun Enter"; exit 1 }

Write-Host "Server tayyorlanmoqda..."
for ($i = 0; $i -lt 60; $i++) {
    try { if ((Invoke-WebRequest "$url`health/" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { break } } catch { }
    Start-Sleep -Seconds 2
}
Start-Process $url
