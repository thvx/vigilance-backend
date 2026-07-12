# ============================================================
# Unregister Windows Services
# ============================================================

$ErrorActionPreference = "SilentlyContinue"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

$nssm = $null
if (Test-Path "$ROOT\services\nssm\nssm.exe") {
    $nssm = "$ROOT\services\nssm\nssm.exe"
} elseif (Get-Command nssm -ErrorAction SilentlyContinue) {
    $nssm = "nssm"
} else {
    Write-Host "ERROR: NSSM no encontrado." -ForegroundColor Red
    exit 1
}

Write-Host "Deteniendo y removiendo servicios..." -ForegroundColor Yellow

$services = @("VigilanceCameraAgent", "VigilanceBackend", "VigilanceCache", "VigilanceDB")

foreach ($svc in $services) {
    Write-Host "  Removiendo $svc..." -NoNewline
    & $nssm stop $svc 2>$null
    & $nssm remove $svc confirm 2>$null
    Write-Host " OK" -ForegroundColor Green
}

Write-Host ""
Write-Host "Servicios removidos." -ForegroundColor Green
Write-Host ""
