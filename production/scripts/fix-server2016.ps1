# ============================================================
# Fix de compatibilidad Windows Server 2016 (in-place)
# ============================================================
# Aplica sobre una instalacion existente, sin re-descargar todo:
#   1. torch/numpy/opencv fijados a versiones que cargan en Server 2016
#   2. Garnet v1.0.99 variante net8.0 (reemplaza la net10.0)
#   3. Runtime .NET 8 local (elimina el .NET 10, que no carga en Server 2016)
#   4. Pesos YOLO11n
# Ejecutar desde la raiz o desde scripts\:
#   powershell -ExecutionPolicy Bypass -File scripts\fix-server2016.ps1
# ============================================================

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Fix Windows Server 2016" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

# ── 1. Fijar torch/numpy/opencv en el venv existente ────────

Write-Host "[1/4] Instalando torch 2.3.1 y dependencias compatibles..." -ForegroundColor Yellow

& app\venv\Scripts\pip install torch==2.3.1 torchvision==0.18.1 numpy==1.26.4 opencv-python==4.9.0.80 opencv-python-headless==4.9.0.80
if ($LASTEXITCODE -ne 0) { throw "pip install fallo (exit $LASTEXITCODE)." }

& app\venv\Scripts\python -c "import torch; print('  torch', torch.__version__, 'carga OK')"
if ($LASTEXITCODE -ne 0) {
    throw "torch 2.3.1 tampoco carga en este sistema. Reporta la salida anterior."
}
Write-Host "  torch verificado" -ForegroundColor Green

# ── 2. Reemplazar Garnet por la variante net8.0 ──────────────

Write-Host "[2/4] Instalando Garnet v1.0.99 (net8.0)..." -ForegroundColor Yellow

$garnetUrl = "https://github.com/microsoft/garnet/releases/download/v1.0.99/win-x64-based-readytorun.zip"
$garnetZip = "$env:TEMP\garnet-win.zip"
Invoke-WebRequest -Uri $garnetUrl -OutFile $garnetZip -UseBasicParsing
$garnetTemp = "$env:TEMP\garnet-extract"
Expand-Archive -Path $garnetZip -DestinationPath $garnetTemp -Force

$serverExe = Get-ChildItem -Path $garnetTemp -Recurse -Filter "GarnetServer.exe" |
    Where-Object { $_.FullName -match "net8\.0" } |
    Select-Object -First 1
if (-not $serverExe) { throw "GarnetServer.exe (net8.0) no encontrado dentro del zip." }

Remove-Item "services\garnet\*" -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path "services\garnet" -Force | Out-Null
Get-ChildItem $serverExe.DirectoryName -File | Copy-Item -Destination "services\garnet\" -Force
Copy-Item $serverExe.FullName "services\garnet\garnet-server.exe" -Force

Remove-Item $garnetTemp -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $garnetZip -Force -ErrorAction SilentlyContinue
Write-Host "  Garnet net8.0 instalado" -ForegroundColor Green

# ── 3. Runtime .NET 8 local (y quitar el 10) ─────────────────

Write-Host "[3/4] Instalando runtime .NET 8 local..." -ForegroundColor Yellow

# El exe usa rollForward LatestMajor: si queda un runtime 10.x lo preferiria
# y volveria a fallar, por eso se elimina.
if (Test-Path "services\dotnet\shared\Microsoft.NETCore.App") {
    Get-ChildItem "services\dotnet\shared\Microsoft.NETCore.App" -Directory |
        Where-Object { $_.Name -notlike "8.*" } |
        Remove-Item -Recurse -Force
}
if (Test-Path "services\dotnet\host") {
    Remove-Item "services\dotnet\host" -Recurse -Force
}

$hasNet8 = (Test-Path "services\dotnet\shared\Microsoft.NETCore.App") -and
    (Get-ChildItem "services\dotnet\shared\Microsoft.NETCore.App" -Directory | Where-Object { $_.Name -like "8.*" })
if (-not $hasNet8) {
    $dotnetScript = "$env:TEMP\dotnet-install.ps1"
    Invoke-WebRequest -Uri "https://dot.net/v1/dotnet-install.ps1" -OutFile $dotnetScript -UseBasicParsing
    & $dotnetScript -Channel "8.0" -Runtime dotnet -InstallDir "$ROOT\services\dotnet" -NoPath
    Remove-Item $dotnetScript -Force -ErrorAction SilentlyContinue
}
Write-Host "  Runtime .NET 8 listo en services\dotnet\" -ForegroundColor Green

# Verificar que Garnet arranca con este runtime
$env:DOTNET_ROOT = "$ROOT\services\dotnet"
& services\garnet\garnet-server.exe --version
if ($LASTEXITCODE -ne 0) {
    throw "garnet-server.exe no pudo ejecutarse (exit $LASTEXITCODE). Revisa la salida anterior."
}
Write-Host "  Garnet verificado" -ForegroundColor Green

# ── 4. Pesos YOLO11n ─────────────────────────────────────────

Write-Host "[4/4] Descargando pesos YOLO11n (~6MB)..." -ForegroundColor Yellow

& app\venv\Scripts\python -c "from ultralytics import YOLO; YOLO('data/models/yolo11n.pt'); print('  Pesos YOLO11n OK')"
if ($LASTEXITCODE -ne 0) { throw "Descarga de pesos YOLO11n fallo (exit $LASTEXITCODE)." }

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host " Fix aplicado. Ejecuta Vigilance.bat" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
