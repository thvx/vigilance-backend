# ============================================================
# Start All Services (Windows)
# ============================================================
# Run: .\scripts\start.ps1
# ============================================================

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Vigilance — Iniciando servicios" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

# ── Load .env ────────────────────────────────────────────────

if (-not (Test-Path "config\.env")) {
    Write-Host "ERROR: config\.env no encontrado. Ejecuta setup.ps1 primero." -ForegroundColor Red
    exit 1
}

# ── 1. Start PostgreSQL ──────────────────────────────────────

Write-Host "[1/4] Iniciando PostgreSQL..." -ForegroundColor Yellow

$pgRunning = & services\pgsql\bin\pg_isready.exe -h localhost -p 5432 2>&1
if ($pgRunning -match "accepting") {
    Write-Host "  PostgreSQL ya esta corriendo" -ForegroundColor Green
} else {
    & services\pgsql\bin\pg_ctl.exe start -D data\pgsql -l logs\pgsql.log -w
    Write-Host "  PostgreSQL iniciado" -ForegroundColor Green
}

# ── 2. Start Garnet ──────────────────────────────────────────

Write-Host "[2/4] Iniciando Garnet..." -ForegroundColor Yellow

# Set DOTNET_ROOT if Garnet was installed via dotnet tool (not a native AOT binary)
if (Test-Path "$ROOT\services\dotnet\dotnet.exe") {
    $env:DOTNET_ROOT = "$ROOT\services\dotnet"
}

$garnetProcess = Get-Process -Name "garnet-server" -ErrorAction SilentlyContinue
if ($garnetProcess) {
    Write-Host "  Garnet ya esta corriendo (PID: $($garnetProcess.Id))" -ForegroundColor Green
} else {
    $garnetArgs = "--port", "6379", "--bind", "127.0.0.1", "--memory", "512m", "--checkpointdir", "data\garnet", "--logger-level", "Warning"
    Start-Process -FilePath "services\garnet\garnet-server.exe" `
        -ArgumentList $garnetArgs `
        -RedirectStandardOutput "logs\garnet.log" `
        -RedirectStandardError "logs\garnet-error.log" `
        -WindowStyle Hidden

    Start-Sleep -Seconds 2

    try {
        $tcp = New-Object System.Net.Sockets.TcpClient("127.0.0.1", 6379)
        $tcp.Close()
        Write-Host "  Garnet iniciado en puerto 6379" -ForegroundColor Green
    } catch {
        Write-Host "  AVISO: Garnet puede estar iniciando, verifica con status.ps1" -ForegroundColor Yellow
    }
}

# ── 3. Start Backend ─────────────────────────────────────────

Write-Host "[3/4] Iniciando Backend API..." -ForegroundColor Yellow

Copy-Item config\.env app\.env -Force

$env:PYTHONPATH = "$ROOT\app"

$backendProcess = Get-Process -Name "python" -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -match "uvicorn.*main:app"
} 2>$null

if ($backendProcess) {
    Write-Host "  Backend ya esta corriendo (PID: $($backendProcess.Id))" -ForegroundColor Green
} else {
    Start-Process -FilePath "app\venv\Scripts\python.exe" `
        -ArgumentList "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1" `
        -WorkingDirectory "app" `
        -RedirectStandardOutput "..\logs\backend.log" `
        -RedirectStandardError "..\logs\backend-error.log" `
        -WindowStyle Hidden

    Start-Sleep -Seconds 5

    try {
        $health = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 10
        Write-Host "  Backend iniciado en puerto 8000" -ForegroundColor Green
    } catch {
        Write-Host "  AVISO: Backend puede estar cargando modelos AI. Verifica en unos segundos." -ForegroundColor Yellow
    }
}

# ── 4. Start Camera Agent ────────────────────────────────────

Write-Host "[4/4] Iniciando Camera Agent..." -ForegroundColor Yellow

if (Test-Path "camera-agent\main.py") {
    Copy-Item config\.env camera-agent\.env -Force

    $agentProcess = Get-Process -Name "python" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -match "camera-agent"
    } 2>$null

    if ($agentProcess) {
        Write-Host "  Camera Agent ya esta corriendo" -ForegroundColor Green
    } else {
        Start-Process -FilePath "app\venv\Scripts\python.exe" `
            -ArgumentList "main.py" `
            -WorkingDirectory "camera-agent" `
            -RedirectStandardOutput "..\logs\camera-agent.log" `
            -RedirectStandardError "..\logs\camera-agent-error.log" `
            -WindowStyle Hidden

        Write-Host "  Camera Agent iniciado" -ForegroundColor Green
    }
} else {
    Write-Host "  Camera Agent no encontrado, omitiendo" -ForegroundColor Yellow
}

# ── Summary ──────────────────────────────────────────────────

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host " Servicios iniciados" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  PostgreSQL:    localhost:5432" -ForegroundColor Cyan
Write-Host "  Garnet:        localhost:6379" -ForegroundColor Cyan
Write-Host "  Backend API:   http://localhost:8000" -ForegroundColor Cyan
Write-Host "  Frontend:      http://localhost:8000/" -ForegroundColor Cyan
Write-Host "  API Docs:      http://localhost:8000/api/docs" -ForegroundColor Cyan
Write-Host "  Health:        http://localhost:8000/health" -ForegroundColor Cyan
Write-Host ""
Write-Host "Para verificar: .\scripts\status.ps1" -ForegroundColor Cyan
Write-Host "Para detener:   .\scripts\stop.ps1" -ForegroundColor Cyan
Write-Host ""
