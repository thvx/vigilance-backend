#!/usr/bin/env bash
# ============================================================
# Start All Services (macOS / Linux)
# ============================================================
# Usage: bash scripts/start.sh
# ============================================================

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "============================================"
echo " Iniciando servicios"
echo "============================================"

# ── Detect PostgreSQL binary path ────────────────────────────

if [ -d "services/pgsql/bin" ]; then
    PG_BIN="services/pgsql/bin"
elif [ "$(uname)" = "Darwin" ]; then
    PG_BIN="$(brew --prefix postgresql@15 2>/dev/null)/bin"
else
    PG_BIN="/usr/lib/postgresql/15/bin"
fi

# ── Load .env ────────────────────────────────────────────────

if [ ! -f "config/.env" ]; then
    echo "ERROR: config/.env no encontrado. Ejecuta setup.sh primero."
    exit 1
fi

# ── 1. Start PostgreSQL ──────────────────────────────────────

echo "[1/4] Iniciando PostgreSQL..."

if "$PG_BIN/pg_isready" -h localhost -p 5432 &>/dev/null; then
    echo "  PostgreSQL ya esta corriendo"
else
    "$PG_BIN/pg_ctl" start -D data/pgsql -l logs/pgsql.log -w
    echo "  PostgreSQL iniciado"
fi

# ── 2. Start Garnet ──────────────────────────────────────────

echo "[2/4] Iniciando Garnet..."

if nc -z 127.0.0.1 6379 2>/dev/null; then
    echo "  Garnet ya esta corriendo en puerto 6379"
else
    nohup services/garnet/garnet-server \
        --port 6379 \
        --bind 127.0.0.1 \
        --memory 512m \
        --checkpointdir data/garnet \
        --logger-level Warning \
        > logs/garnet.log 2>&1 &

    echo $! > logs/garnet.pid
    sleep 2

    if nc -z 127.0.0.1 6379 2>/dev/null; then
        echo "  Garnet iniciado en puerto 6379"
    else
        echo "  AVISO: Garnet puede estar iniciando, verifica con status.sh"
    fi
fi

# ── 3. Start Backend ─────────────────────────────────────────

echo "[3/4] Iniciando Backend API..."

cp config/.env app/.env

export PYTHONPATH="$ROOT/app"

if curl -sf http://localhost:8000/health &>/dev/null; then
    echo "  Backend ya esta corriendo"
else
    cd app
    nohup ../app/venv/bin/python -m uvicorn main:app \
        --host 0.0.0.0 \
        --port 8000 \
        --workers 4 \
        > ../logs/backend.log 2>&1 &

    echo $! > ../logs/backend.pid
    cd ..

    sleep 5

    if curl -sf http://localhost:8000/health &>/dev/null; then
        echo "  Backend iniciado en puerto 8000"
    else
        echo "  AVISO: Backend puede estar cargando modelos AI. Verifica en unos segundos."
    fi
fi

# ── 4. Start Camera Agent ────────────────────────────────────

echo "[4/4] Iniciando Camera Agent..."

if [ -f "camera-agent/main.py" ]; then
    cp config/.env camera-agent/.env

    if pgrep -f "camera-agent/main.py" &>/dev/null; then
        echo "  Camera Agent ya esta corriendo"
    else
        cd camera-agent
        nohup ../app/venv/bin/python main.py > ../logs/camera-agent.log 2>&1 &
        echo $! > ../logs/camera-agent.pid
        cd ..
        echo "  Camera Agent iniciado"
    fi
else
    echo "  Camera Agent no encontrado, omitiendo"
fi

# ── Summary ──────────────────────────────────────────────────

echo ""
echo "============================================"
echo " Servicios iniciados"
echo "============================================"
echo ""
echo "  PostgreSQL:    localhost:5432"
echo "  Garnet:        localhost:6379"
echo "  Backend API:   http://localhost:8000"
echo "  Frontend:      http://localhost:8000/"
echo "  API Docs:      http://localhost:8000/api/docs"
echo "  Health:        http://localhost:8000/health"
echo ""
echo "Para verificar: bash scripts/status.sh"
echo "Para detener:   bash scripts/stop.sh"
echo ""
