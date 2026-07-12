# ============================================================
# Stop All Services (Windows)
# ============================================================

$ErrorActionPreference = "SilentlyContinue"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Deteniendo servicios" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

# ── 1. Stop Camera Agent ─────────────────────────────────────

Write-Host "[1/3] Deteniendo Camera Agent..." -ForegroundColor Yellow
Get-Process -Name "python" -ErrorAction SilentlyContinue | Where-Object {
    try { $_.CommandLine -match "camera-agent" } catch { $false }
} | Stop-Process -Force
Write-Host "  Camera Agent detenido" -ForegroundColor Green

# ── 2. Stop Backend ──────────────────────────────────────────

Write-Host "[2/3] Deteniendo Backend..." -ForegroundColor Yellow
Get-Process -Name "python" -ErrorAction SilentlyContinue | Where-Object {
    try { $_.CommandLine -match "uvicorn.*main:app" } catch { $false }
} | Stop-Process -Force
Write-Host "  Backend detenido" -ForegroundColor Green

# ── 3. Stop Garnet ───────────────────────────────────────────

Write-Host "[3/4] Deteniendo Garnet..." -ForegroundColor Yellow
Stop-Process -Name "garnet-server" -Force -ErrorAction SilentlyContinue
Write-Host "  Garnet detenido" -ForegroundColor Green

# ── 4. Stop PostgreSQL ───────────────────────────────────────

Write-Host "[4/4] Deteniendo PostgreSQL..." -ForegroundColor Yellow
if (Test-Path "services\pgsql\bin\pg_ctl.exe") {
    & services\pgsql\bin\pg_ctl.exe stop -D data\pgsql -m fast 2>$null
}
Write-Host "  PostgreSQL detenido" -ForegroundColor Green

Write-Host ""
Write-Host "Todos los servicios detenidos." -ForegroundColor Green
Write-Host ""
