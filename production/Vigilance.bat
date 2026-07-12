@echo off
title Vigilance
color 0B

set ROOT=%~dp0
cd /d "%ROOT%"

if exist "%ROOT%services\dotnet\dotnet.exe" set DOTNET_ROOT=%ROOT%services\dotnet

if not exist "config\.env" (
    echo.
    echo  Primera ejecucion detectada. Ejecutando instalacion...
    echo.
    powershell -ExecutionPolicy Bypass -File "%ROOT%scripts\setup.ps1"
    if errorlevel 1 (
        echo  ERROR: La instalacion fallo.
        pause
        exit /b 1
    )
    echo.
)

echo.
echo  VIGILANCE
echo  =========
echo.
echo  Iniciando servicios...
echo.

echo  [1/4] PostgreSQL...
services\pgsql\bin\pg_isready.exe -h localhost -p 5432 >nul 2>&1
if errorlevel 1 (
    services\pgsql\bin\pg_ctl.exe start -D data\pgsql -l logs\pgsql.log -w >nul 2>&1
)
echo        OK

echo  [2/4] Garnet...
powershell -Command "try { $tcp = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 6379); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if errorlevel 1 (
    start /B "" "services\garnet\garnet-server.exe" --port 6379 --bind 127.0.0.1 --memory 512m --checkpointdir data\garnet --logger-level Warning >logs\garnet.log 2>&1
    timeout /t 2 /nobreak >nul
)
powershell -Command "try { $tcp = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 6379); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if errorlevel 1 (
    echo        ERROR: Garnet no responde. Revisa logs\garnet.log
) else (
    echo        OK
)

echo  [3/4] Backend...
copy /y config\.env app\.env >nul 2>&1
set PYTHONPATH=%ROOT%app
start /B "" "app\venv\Scripts\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1 --app-dir app >logs\backend.log 2>&1
powershell -Command "for ($i = 0; $i -lt 30; $i++) { try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:8000/health | Out-Null; exit 0 } catch { Start-Sleep -Seconds 1 } }; exit 1" >nul 2>&1
if errorlevel 1 (
    echo        ERROR: El backend no responde. Revisa logs\backend.log
) else (
    echo        OK
)

echo  [4/4] Camera Agent...
if exist "camera-agent\main.py" (
    copy /y config\.env camera-agent\.env >nul 2>&1
    start /B "" "app\venv\Scripts\python.exe" camera-agent\main.py >logs\camera-agent.log 2>&1
    echo        OK
) else (
    echo        No disponible
)

echo.
echo  Servicios activos.
echo.
echo   App:     http://localhost:8000/
echo   Docs:    http://localhost:8000/api/docs
echo   Health:  http://localhost:8000/health
echo.
echo   Cierra esta ventana para detener.
echo.

timeout /t 3 /nobreak >nul
start "" "http://localhost:8000/"

powershell -ExecutionPolicy Bypass -Command "while ($true) { Start-Sleep -Seconds 30 }" 2>nul

echo.
echo  Deteniendo servicios...
powershell -ExecutionPolicy Bypass -File "%ROOT%scripts\stop.ps1"
