# ============================================================
# Register Windows Services (NSSM)
# ============================================================
# Run as Administrator: .\scripts\install-services.ps1
# ============================================================

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ── Ensure NSSM is available ─────────────────────────────────

$nssm = $null
if (Test-Path "services\nssm\nssm.exe") {
    $nssm = "$ROOT\services\nssm\nssm.exe"
} elseif (Get-Command nssm -ErrorAction SilentlyContinue) {
    $nssm = "nssm"
} else {
    Write-Host "  Descargando NSSM..." -ForegroundColor Yellow
    $nssmZip = "$env:TEMP\nssm.zip"
    Invoke-WebRequest -Uri "https://nssm.cc/release/nssm-2.24.zip" -OutFile $nssmZip -UseBasicParsing
    $nssmTemp = "$env:TEMP\nssm-extract"
    Expand-Archive -Path $nssmZip -DestinationPath $nssmTemp -Force

    New-Item -ItemType Directory -Path "services\nssm" -Force | Out-Null

    # Prefer win64 binary
    $nssmExe = Get-ChildItem -Path $nssmTemp -Recurse -Filter "nssm.exe" |
        Where-Object { $_.FullName -match "win64" } |
        Select-Object -First 1
    if (-not $nssmExe) {
        $nssmExe = Get-ChildItem -Path $nssmTemp -Recurse -Filter "nssm.exe" | Select-Object -First 1
    }

    Copy-Item $nssmExe.FullName "services\nssm\nssm.exe" -Force
    Remove-Item $nssmTemp -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item $nssmZip -Force -ErrorAction SilentlyContinue

    $nssm = "$ROOT\services\nssm\nssm.exe"
    Write-Host "  NSSM descargado en services\nssm\" -ForegroundColor Green
}

Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Registrando servicios Windows" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ── 1. PostgreSQL ────────────────────────────────────────────

Write-Host "Registrando VigilanceDB..." -ForegroundColor Yellow
& $nssm install VigilanceDB "$ROOT\services\pgsql\bin\pg_ctl.exe"
& $nssm set VigilanceDB AppParameters "start -D `"$ROOT\data\pgsql`" -w"
& $nssm set VigilanceDB AppDirectory "$ROOT"
& $nssm set VigilanceDB AppStopMethodSkip 6
& $nssm set VigilanceDB AppExit Default Exit
& $nssm set VigilanceDB Start SERVICE_AUTO_START
& $nssm set VigilanceDB AppStdout "$ROOT\logs\pgsql.log"
& $nssm set VigilanceDB AppStderr "$ROOT\logs\pgsql-error.log"
& $nssm set VigilanceDB AppRotateFiles 1
& $nssm set VigilanceDB AppRotateBytes 10485760
Write-Host "  VigilanceDB registrado" -ForegroundColor Green

# ── 2. Garnet ────────────────────────────────────────────────

Write-Host "Registrando VigilanceCache..." -ForegroundColor Yellow
& $nssm install VigilanceCache "$ROOT\services\garnet\garnet-server.exe"
& $nssm set VigilanceCache AppParameters "--port 6379 --bind 127.0.0.1 --memory 512m --checkpointdir `"$ROOT\data\garnet`" --logger-level Warning"
& $nssm set VigilanceCache AppDirectory "$ROOT"
& $nssm set VigilanceCache DependOnService VigilanceDB
& $nssm set VigilanceCache Start SERVICE_AUTO_START
& $nssm set VigilanceCache AppStdout "$ROOT\logs\garnet.log"
& $nssm set VigilanceCache AppStderr "$ROOT\logs\garnet-error.log"
& $nssm set VigilanceCache AppRotateFiles 1
& $nssm set VigilanceCache AppRotateBytes 10485760

# Set DOTNET_ROOT if Garnet was installed via dotnet tool (framework-dependent)
if (Test-Path "$ROOT\services\dotnet\dotnet.exe") {
    & $nssm set VigilanceCache AppEnvironmentExtra "DOTNET_ROOT=$ROOT\services\dotnet"
}

Write-Host "  VigilanceCache registrado" -ForegroundColor Green

# ── 3. Backend ───────────────────────────────────────────────

Write-Host "Registrando VigilanceBackend..." -ForegroundColor Yellow
& $nssm install VigilanceBackend "$ROOT\app\venv\Scripts\python.exe"
& $nssm set VigilanceBackend AppParameters "-m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1"
& $nssm set VigilanceBackend AppDirectory "$ROOT\app"
& $nssm set VigilanceBackend DependOnService VigilanceDB VigilanceCache
& $nssm set VigilanceBackend Start SERVICE_AUTO_START
& $nssm set VigilanceBackend AppStdout "$ROOT\logs\backend.log"
& $nssm set VigilanceBackend AppStderr "$ROOT\logs\backend-error.log"
& $nssm set VigilanceBackend AppRotateFiles 1
& $nssm set VigilanceBackend AppRotateBytes 10485760
& $nssm set VigilanceBackend AppEnvironmentExtra "PYTHONPATH=$ROOT\app"
Write-Host "  VigilanceBackend registrado" -ForegroundColor Green

# ── 4. Camera Agent ──────────────────────────────────────────

Write-Host "Registrando VigilanceCameraAgent..." -ForegroundColor Yellow
& $nssm install VigilanceCameraAgent "$ROOT\app\venv\Scripts\python.exe"
& $nssm set VigilanceCameraAgent AppParameters "main.py"
& $nssm set VigilanceCameraAgent AppDirectory "$ROOT\camera-agent"
& $nssm set VigilanceCameraAgent DependOnService VigilanceBackend
& $nssm set VigilanceCameraAgent Start SERVICE_AUTO_START
& $nssm set VigilanceCameraAgent AppStdout "$ROOT\logs\camera-agent.log"
& $nssm set VigilanceCameraAgent AppStderr "$ROOT\logs\camera-agent-error.log"
& $nssm set VigilanceCameraAgent AppRotateFiles 1
& $nssm set VigilanceCameraAgent AppRotateBytes 10485760
Write-Host "  VigilanceCameraAgent registrado" -ForegroundColor Green

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host " Servicios registrados exitosamente" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "Los servicios iniciaran automaticamente con Windows." -ForegroundColor Cyan
Write-Host "Para iniciar ahora: net start VigilanceDB" -ForegroundColor Cyan
Write-Host "Para desinstalar:   .\scripts\uninstall.ps1" -ForegroundColor Cyan
Write-Host ""
