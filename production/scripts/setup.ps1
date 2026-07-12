# ============================================================
# First-Time Setup (Windows)
# ============================================================
# Run as Administrator: .\scripts\setup.ps1
# Optional flags:
#   -SkipYolo        Skip downloading YOLO11n weights (~6MB)
#   -SkipDownloads   Skip downloading service binaries
# ============================================================

param(
    [switch]$SkipYolo,
    [switch]$SkipDownloads
)

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

$PG_VERSION = "15.13-1"

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

Write-Host "============================================" -ForegroundColor Cyan
Write-Host " Setup" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ── 1. Check and install prerequisites ──────────────────────

Write-Host "[1/9] Verificando prerequisitos..." -ForegroundColor Yellow

$pythonCmd = $null
foreach ($cmd in @("python3.11", "python3", "python")) {
    try {
        $ver = & $cmd --version 2>&1
        if ($ver -match "3\.11") {
            $pythonCmd = $cmd
            break
        }
    } catch {}
}

if (-not $pythonCmd) {
    Write-Host "ERROR: Python 3.11 no encontrado. Instala Python 3.11 y agrega al PATH." -ForegroundColor Red
    exit 1
}
Write-Host "  Python: $pythonCmd ($((& $pythonCmd --version 2>&1)))" -ForegroundColor Green

# Install Visual C++ Redistributable if missing (required by PyTorch)
$vcKey1 = "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
$vcKey2 = "HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
$vcInstalled = (Get-ItemProperty $vcKey1 -ErrorAction SilentlyContinue) -or (Get-ItemProperty $vcKey2 -ErrorAction SilentlyContinue)

if (-not $vcInstalled) {
    Write-Host "  Descargando Visual C++ Redistributable 2015-2022..." -ForegroundColor Yellow
    $vcUrl = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
    $vcInstaller = "$env:TEMP\vc_redist.x64.exe"
    Invoke-WebRequest -Uri $vcUrl -OutFile $vcInstaller -UseBasicParsing
    Write-Host "  Instalando Visual C++ Redistributable (modo silencioso)..."
    Start-Process -FilePath $vcInstaller -ArgumentList "/install", "/quiet", "/norestart" -Wait
    Remove-Item $vcInstaller -Force -ErrorAction SilentlyContinue
    Write-Host "  Visual C++ Redistributable instalado" -ForegroundColor Green
} else {
    Write-Host "  Visual C++ Redistributable: OK" -ForegroundColor Green
}

# ── 2. Create directory structure ────────────────────────────

Write-Host "[2/9] Creando estructura de directorios..." -ForegroundColor Yellow

$dirs = @("data\pgsql", "data\garnet", "data\clips", "data\models", "logs", "backups")
foreach ($d in $dirs) {
    New-Item -ItemType Directory -Path $d -Force | Out-Null
}
Write-Host "  Directorios creados" -ForegroundColor Green

# ── 3. Download PostgreSQL portable ─────────────────────────

if (-not $SkipDownloads) {
    Write-Host "[3/9] Descargando PostgreSQL $PG_VERSION portable..." -ForegroundColor Yellow

    if (-not (Test-Path "services\pgsql\bin\pg_ctl.exe")) {
        $pgUrl = "https://get.enterprisedb.com/postgresql/postgresql-$PG_VERSION-windows-x64-binaries.zip"
        $pgZip = "services\postgresql.zip"

        New-Item -ItemType Directory -Path "services" -Force | Out-Null
        Write-Host "  Descargando PostgreSQL (~200MB)..."
        Invoke-WebRequest -Uri $pgUrl -OutFile $pgZip -UseBasicParsing

        Write-Host "  Extrayendo..."
        Expand-Archive -Path $pgZip -DestinationPath "services\pgsql-temp" -Force
        Move-Item "services\pgsql-temp\pgsql" "services\pgsql" -Force
        Remove-Item "services\pgsql-temp" -Recurse -Force
        Remove-Item $pgZip -Force
        Write-Host "  PostgreSQL instalado en services\pgsql\" -ForegroundColor Green
    } else {
        Write-Host "  PostgreSQL ya existe, omitiendo descarga" -ForegroundColor Green
    }

    # ── 4. Install Garnet ────────────────────────────────────

    Write-Host "[4/9] Instalando Garnet..." -ForegroundColor Yellow

    if (-not (Test-Path "services\garnet\garnet-server.exe")) {
        New-Item -ItemType Directory -Path "services\garnet" -Force | Out-Null

        # Version fijada: v1.0.99 es la ultima que publica variante net8.0;
        # .NET 8 es el runtime soportado en Windows Server 2016 (.NET 10 no carga ahi)
        $garnetUrl = "https://github.com/microsoft/garnet/releases/download/v1.0.99/win-x64-based-readytorun.zip"
        Write-Host "  Descargando Garnet v1.0.99 (variante net8.0)..."
        $garnetZip = "$env:TEMP\garnet-win.zip"
        Invoke-WebRequest -Uri $garnetUrl -OutFile $garnetZip -UseBasicParsing
        $garnetTemp = "$env:TEMP\garnet-extract"
        Expand-Archive -Path $garnetZip -DestinationPath $garnetTemp -Force

        # Copiar el exe net8.0 junto con sus DLLs nativas (lua54, native_device, ...)
        $serverExe = Get-ChildItem -Path $garnetTemp -Recurse -Filter "GarnetServer.exe" |
            Where-Object { $_.FullName -match "net8\.0" } |
            Select-Object -First 1
        if (-not $serverExe) { throw "GarnetServer.exe (net8.0) no encontrado dentro del zip descargado." }
        Get-ChildItem $serverExe.DirectoryName -File | Copy-Item -Destination "services\garnet\" -Force
        Copy-Item $serverExe.FullName "services\garnet\garnet-server.exe" -Force

        Remove-Item $garnetTemp -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item $garnetZip -Force -ErrorAction SilentlyContinue
        Write-Host "  Garnet instalado en services\garnet\" -ForegroundColor Green
    } else {
        Write-Host "  Garnet ya existe, omitiendo instalacion" -ForegroundColor Green
    }

    # GarnetServer.exe es framework-dependent (net8.0): asegurar runtime .NET 8.
    # Si el sistema no lo tiene, se instala local en services\dotnet (sin tocar el sistema);
    # los lanzadores exportan DOTNET_ROOT hacia esa carpeta.
    $needRuntime = $true
    $dotnetCmd = Get-Command dotnet -ErrorAction SilentlyContinue
    if ($dotnetCmd) {
        $runtimes = & dotnet --list-runtimes 2>$null
        if ($runtimes -match "Microsoft\.NETCore\.App 8\.") {
            $needRuntime = $false
            Write-Host "  Runtime .NET 8 del sistema detectado" -ForegroundColor Green
        }
    }
    if ($needRuntime -and (Test-Path "services\dotnet\shared\Microsoft.NETCore.App")) {
        $localRt = Get-ChildItem "services\dotnet\shared\Microsoft.NETCore.App" -Directory | Where-Object { $_.Name -like "8.*" }
        if ($localRt) {
            $needRuntime = $false
            Write-Host "  Runtime .NET 8 local ya existe en services\dotnet\" -ForegroundColor Green
        }
    }
    if ($needRuntime) {
        Write-Host "  Descargando runtime .NET 8 (instalacion local en services\dotnet\)..."
        $dotnetScript = "$env:TEMP\dotnet-install.ps1"
        Invoke-WebRequest -Uri "https://dot.net/v1/dotnet-install.ps1" -OutFile $dotnetScript -UseBasicParsing
        & $dotnetScript -Channel "8.0" -Runtime dotnet -InstallDir "$ROOT\services\dotnet" -NoPath
        Remove-Item $dotnetScript -Force -ErrorAction SilentlyContinue
        Write-Host "  Runtime .NET 8 instalado en services\dotnet\" -ForegroundColor Green
    }

} else {
    Write-Host "[3/9] Descarga de binarios omitida (flag -SkipDownloads)" -ForegroundColor Yellow
    Write-Host "[4/9] Descarga de binarios omitida (flag -SkipDownloads)" -ForegroundColor Yellow
}

# ── 5. Create Python venv ────────────────────────────────────

Write-Host "[5/9] Creando entorno virtual Python..." -ForegroundColor Yellow

if (-not (Test-Path "app\venv\Scripts\python.exe")) {
    & $pythonCmd -m venv app\venv
    if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno virtual." }
    Write-Host "  Instalando dependencias (esto puede tardar varios minutos)..."
    & app\venv\Scripts\pip install --upgrade pip wheel setuptools | Out-Null
    & app\venv\Scripts\pip install -r app\requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install fallo. Revisa requirements.txt y la conexion a internet." }
    Write-Host "  Entorno virtual creado y dependencias instaladas" -ForegroundColor Green
} else {
    Write-Host "  Entorno virtual ya existe, omitiendo" -ForegroundColor Green
}

if (Test-Path "camera-agent\requirements.txt") {
    Write-Host "  Instalando dependencias del camera agent..."
    & app\venv\Scripts\pip install -r camera-agent\requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install del camera agent fallo. Revisa camera-agent\requirements.txt." }
    Write-Host "  Dependencias del camera agent instaladas" -ForegroundColor Green
}

# ── 6. Initialize PostgreSQL ────────────────────────────────

Write-Host "[6/9] Inicializando base de datos PostgreSQL..." -ForegroundColor Yellow

if (-not (Test-Path "data\pgsql\PG_VERSION")) {
    & services\pgsql\bin\initdb.exe -D data\pgsql -U vigilance -E UTF8 -A trust
    Write-Host "  Base de datos inicializada" -ForegroundColor Green

    Write-Host "  Iniciando PostgreSQL temporalmente..."
    & services\pgsql\bin\pg_ctl.exe start -D data\pgsql -l logs\pgsql-setup.log -w

    & services\pgsql\bin\createdb.exe -U vigilance vigilance
    Write-Host "  Base de datos 'vigilance' creada" -ForegroundColor Green
} else {
    Write-Host "  Base de datos ya inicializada, iniciando temporalmente..." -ForegroundColor Green
    & services\pgsql\bin\pg_ctl.exe start -D data\pgsql -l logs\pgsql-setup.log -w
}

# ── 7. Generate .env ─────────────────────────────────────────

Write-Host "[7/9] Configurando entorno..." -ForegroundColor Yellow

if (-not (Test-Path "config\.env")) {
    $secretKey = & app\venv\Scripts\python -c "import secrets; print(secrets.token_hex(32))"
    $pgPassword = & app\venv\Scripts\python -c "import secrets; print(secrets.token_hex(16))"
    $serverToken = & app\venv\Scripts\python -c "import secrets; print(secrets.token_hex(24))"
    $seedPassword = & app\venv\Scripts\python -c "import secrets; print(secrets.token_hex(8))"

    $envContent = Get-Content "config\.env.template" -Raw
    $envContent = $envContent -replace "SECRET_KEY=CHANGE_ME_AT_LEAST_32_CHARACTERS_LONG", "SECRET_KEY=$secretKey"
    $envContent = $envContent -replace "POSTGRES_PASSWORD=CHANGE_ME", "POSTGRES_PASSWORD=$pgPassword"
    $envContent = $envContent -replace "DATABASE_URL=postgresql\+asyncpg://vigilance:CHANGE_ME@", "DATABASE_URL=postgresql+asyncpg://vigilance:${pgPassword}@"
    $envContent = $envContent -replace 'LOCAL_SERVER_TOKENS=\{"local_1": "CHANGE_ME"\}', "LOCAL_SERVER_TOKENS={`"local_1`": `"$serverToken`"}"
    $envContent = $envContent -replace "BACKEND_TOKEN=CHANGE_ME", "BACKEND_TOKEN=$serverToken"
    $envContent = $envContent -replace "SEED_USER_PASSWORD=CHANGE_ME", "SEED_USER_PASSWORD=$seedPassword"

    Set-Content -Path "config\.env" -Value $envContent
    Write-Host "  Archivo config\.env generado con credenciales aleatorias" -ForegroundColor Green
    Write-Host "  IMPORTANTE: Revisa config\.env y ajusta los valores segun necesites" -ForegroundColor Yellow

    & services\pgsql\bin\psql.exe -U vigilance -d vigilance -c "ALTER USER vigilance PASSWORD '$pgPassword';"

    $pgHba = "data\pgsql\pg_hba.conf"
    (Get-Content $pgHba) -replace "trust", "md5" | Set-Content $pgHba
    & services\pgsql\bin\pg_ctl.exe reload -D data\pgsql
} else {
    Write-Host "  config\.env ya existe, omitiendo generacion" -ForegroundColor Green
}

# ── 8. Run migrations ────────────────────────────────────────

Write-Host "[8/9] Ejecutando migraciones de base de datos..." -ForegroundColor Yellow

$env:PYTHONPATH = "$ROOT\app"
Copy-Item config\.env app\.env -Force
& app\venv\Scripts\python -m alembic -c config\alembic.ini upgrade head
if ($LASTEXITCODE -ne 0) {
    throw "Alembic migration failed (exit $LASTEXITCODE). Revisa los logs de PostgreSQL."
}
Write-Host "  Migraciones completadas" -ForegroundColor Green

# ── 9. Pre-download YOLO11n weights (optional) ────────────────

if (-not $SkipYolo) {
    Write-Host "[9/9] Descargando pesos YOLO11n (~6MB)..." -ForegroundColor Yellow
    & app\venv\Scripts\python -c "from ultralytics import YOLO; YOLO('data/models/yolo11n.pt'); print('Pesos YOLO11n descargados.')"
    if ($LASTEXITCODE -ne 0) { throw "Descarga de pesos YOLO11n fallo (exit $LASTEXITCODE). Revisa la salida anterior." }
    Write-Host "  Pesos YOLO11n descargados" -ForegroundColor Green
} else {
    Write-Host "[9/9] Descarga de YOLO11n omitida (flag -SkipYolo)" -ForegroundColor Yellow
}

# ── Cleanup ──────────────────────────────────────────────────

Write-Host ""
Write-Host "Deteniendo PostgreSQL temporal..."
& services\pgsql\bin\pg_ctl.exe stop -D data\pgsql -m fast

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host " Setup completado exitosamente" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "Credenciales guardadas en: config\.env" -ForegroundColor Cyan
Write-Host "Seed password: $seedPassword" -ForegroundColor Cyan
Write-Host ""
Write-Host "Siguiente paso: .\scripts\start.ps1" -ForegroundColor Cyan
Write-Host ""
