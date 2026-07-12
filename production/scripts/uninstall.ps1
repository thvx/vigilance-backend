# ============================================================
# Vigilance — Desinstalador (Windows)
# ============================================================

$ErrorActionPreference = "SilentlyContinue"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

Write-Host ""
Write-Host "  ============================================" -ForegroundColor Yellow
Write-Host "   VIGILANCE — Desinstalador" -ForegroundColor Yellow
Write-Host "  ============================================" -ForegroundColor Yellow
Write-Host ""

$confirm = Read-Host "  Esto detendra Vigilance y eliminara accesos directos. Continuar? (S/N)"
if ($confirm -notmatch "^[Ss]$") {
    Write-Host "  Cancelado." -ForegroundColor Yellow
    exit 0
}

# ── 1. Stop services ─────────────────────────────────────────

Write-Host ""
Write-Host "  [1/3] Deteniendo servicios..." -ForegroundColor Yellow
& "$ROOT\scripts\stop.ps1" 2>$null

# ── 2. Remove Windows services ───────────────────────────────

Write-Host "  [2/3] Removiendo servicios Windows..." -ForegroundColor Yellow
if (Test-Path "$ROOT\scripts\uninstall-services.ps1") {
    & "$ROOT\scripts\uninstall-services.ps1" 2>$null
}

# ── 3. Remove shortcuts ──────────────────────────────────────

Write-Host "  [3/3] Removiendo accesos directos..." -ForegroundColor Yellow

$desktopPath = [Environment]::GetFolderPath("Desktop")
Remove-Item "$desktopPath\Vigilance.lnk" -Force -ErrorAction SilentlyContinue

$startMenuPath = [Environment]::GetFolderPath("Programs")
Remove-Item "$startMenuPath\Vigilance" -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "  Accesos directos removidos" -ForegroundColor Green

Write-Host ""
Write-Host "  ============================================" -ForegroundColor Green
Write-Host "   Desinstalacion completada" -ForegroundColor Green
Write-Host "  ============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  La carpeta de datos NO fue eliminada." -ForegroundColor Cyan
Write-Host "  Para eliminar todo: borra la carpeta $ROOT" -ForegroundColor Cyan
Write-Host ""

pause
