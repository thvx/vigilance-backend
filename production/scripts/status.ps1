# ============================================================
# Service Status (Windows)
# ============================================================

$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Estado de servicios" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ── PostgreSQL ───────────────────────────────────────────────

$pgStatus = & services\pgsql\bin\pg_isready.exe -h localhost -p 5432 2>&1
if ($pgStatus -match "accepting") {
    Write-Host "  [OK]    PostgreSQL        localhost:5432" -ForegroundColor Green
} else {
    Write-Host "  [FAIL]  PostgreSQL        no responde" -ForegroundColor Red
}

# ── Garnet ───────────────────────────────────────────────────

try {
    $tcp = New-Object System.Net.Sockets.TcpClient("127.0.0.1", 6379)
    $tcp.Close()
    Write-Host "  [OK]    Garnet            localhost:6379" -ForegroundColor Green
} catch {
    Write-Host "  [FAIL]  Garnet            no responde" -ForegroundColor Red
}

# ── Backend ──────────────────────────────────────────────────

try {
    $health = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 5
    $data = $health.Content | ConvertFrom-Json
    $aiStatus = $data.ai_engine
    Write-Host "  [OK]    Backend API       http://localhost:8000  (AI: $aiStatus)" -ForegroundColor Green
} catch {
    Write-Host "  [FAIL]  Backend API       no responde" -ForegroundColor Red
}

# ── Camera Agent ─────────────────────────────────────────────

$agentProcess = Get-Process -Name "python" -ErrorAction SilentlyContinue | Where-Object {
    try { $_.CommandLine -match "camera-agent" } catch { $false }
}
if ($agentProcess) {
    Write-Host "  [OK]    Camera Agent      PID: $($agentProcess.Id)" -ForegroundColor Green
} else {
    Write-Host "  [----]  Camera Agent      no corriendo" -ForegroundColor Yellow
}

Write-Host ""
