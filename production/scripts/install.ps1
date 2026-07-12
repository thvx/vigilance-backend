# ============================================================
# Vigilance — Instalador (Windows)
# ============================================================
# Ejecuta el setup inicial + crea accesos directos.
# Run as Administrator: .\scripts\install.ps1
#
# Opciones:
#   -SkipSetup       Omitir setup si ya se ejecuto antes
#   -AutoStart       Registrar como servicios Windows (inicia con el sistema)
# ============================================================

param(
    [switch]$SkipSetup,
    [switch]$AutoStart
)

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

Write-Host ""
Write-Host "  ============================================" -ForegroundColor Cyan
Write-Host "         VIGILANCE — Instalador" -ForegroundColor Cyan
Write-Host "  ============================================" -ForegroundColor Cyan
Write-Host ""

# ── 1. Run setup ─────────────────────────────────────────────

if (-not $SkipSetup) {
    Write-Host "[1/4] Ejecutando setup inicial..." -ForegroundColor Yellow
    Write-Host ""
    & "$ROOT\scripts\setup.ps1"
    Write-Host ""
} else {
    Write-Host "[1/4] Setup omitido (flag -SkipSetup)" -ForegroundColor Yellow
}

# ── 2. Create Desktop shortcut ───────────────────────────────

Write-Host "[2/4] Creando acceso directo en Escritorio..." -ForegroundColor Yellow

$desktopPath = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktopPath "Vigilance.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "$ROOT\Vigilance.bat"
$shortcut.WorkingDirectory = $ROOT
$shortcut.Description = "Vigilance — Sistema de Vigilancia Distribuida"
$shortcut.WindowStyle = 1

# Use a system icon (shield/camera)
$shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,63"

$shortcut.Save()
Write-Host "  Acceso directo creado: $shortcutPath" -ForegroundColor Green

# ── 3. Create Start Menu entry ───────────────────────────────

Write-Host "[3/4] Creando entrada en Menu Inicio..." -ForegroundColor Yellow

$startMenuPath = [Environment]::GetFolderPath("Programs")
$vigilanceMenu = Join-Path $startMenuPath "Vigilance"
New-Item -ItemType Directory -Path $vigilanceMenu -Force | Out-Null

# Main app shortcut
$shortcut = $shell.CreateShortcut("$vigilanceMenu\Vigilance.lnk")
$shortcut.TargetPath = "$ROOT\Vigilance.bat"
$shortcut.WorkingDirectory = $ROOT
$shortcut.Description = "Iniciar Vigilance"
$shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,63"
$shortcut.WindowStyle = 1
$shortcut.Save()

# Stop shortcut
$shortcut = $shell.CreateShortcut("$vigilanceMenu\Detener Vigilance.lnk")
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-ExecutionPolicy Bypass -File `"$ROOT\scripts\stop.ps1`""
$shortcut.WorkingDirectory = $ROOT
$shortcut.Description = "Detener todos los servicios de Vigilance"
$shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,94"
$shortcut.Save()

# Status shortcut
$shortcut = $shell.CreateShortcut("$vigilanceMenu\Estado Vigilance.lnk")
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-ExecutionPolicy Bypass -NoExit -File `"$ROOT\scripts\status.ps1`""
$shortcut.WorkingDirectory = $ROOT
$shortcut.Description = "Ver estado de los servicios"
$shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,76"
$shortcut.Save()

# Uninstall shortcut
$shortcut = $shell.CreateShortcut("$vigilanceMenu\Desinstalar Vigilance.lnk")
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-ExecutionPolicy Bypass -File `"$ROOT\scripts\uninstall.ps1`""
$shortcut.WorkingDirectory = $ROOT
$shortcut.Description = "Desinstalar Vigilance"
$shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,84"
$shortcut.Save()

Write-Host "  Menu Inicio creado: $vigilanceMenu" -ForegroundColor Green

# ── 4. Register as Windows services (optional) ──────────────

if ($AutoStart) {
    Write-Host "[4/4] Registrando como servicios Windows..." -ForegroundColor Yellow
    & "$ROOT\scripts\install-services.ps1"
    Write-Host ""
    Write-Host "  Vigilance iniciara automaticamente con Windows." -ForegroundColor Green
} else {
    Write-Host "[4/4] Auto-inicio omitido." -ForegroundColor Yellow
    Write-Host "  Para que inicie con Windows: .\scripts\install.ps1 -AutoStart" -ForegroundColor Yellow
}

# ── Done ─────────────────────────────────────────────────────

Write-Host ""
Write-Host "  ============================================" -ForegroundColor Green
Write-Host "   Instalacion completada" -ForegroundColor Green
Write-Host "  ============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  Acceso directo en el Escritorio:  Vigilance" -ForegroundColor Cyan
Write-Host "  Menu Inicio:                      Vigilance" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Haz doble clic en el icono para iniciar." -ForegroundColor Cyan
Write-Host "  Cierra la ventana para detener." -ForegroundColor Cyan
Write-Host ""
