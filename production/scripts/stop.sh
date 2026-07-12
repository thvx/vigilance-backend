#!/usr/bin/env bash
# ============================================================
# Stop All Services (macOS / Linux)
# ============================================================

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "============================================"
echo " Deteniendo servicios"
echo "============================================"

# ── Detect PostgreSQL binary path ────────────────────────────

if [ -d "services/pgsql/bin" ]; then
    PG_BIN="services/pgsql/bin"
elif [ "$(uname)" = "Darwin" ]; then
    PG_BIN="$(brew --prefix postgresql@15 2>/dev/null)/bin"
else
    PG_BIN="/usr/lib/postgresql/15/bin"
fi

# ── 1. Stop Camera Agent ─────────────────────────────────────

echo "[1/4] Deteniendo Camera Agent..."
if [ -f "logs/camera-agent.pid" ]; then
    kill "$(cat logs/camera-agent.pid)" 2>/dev/null || true
    rm -f logs/camera-agent.pid
fi
pkill -f "camera-agent/main.py" 2>/dev/null || true
echo "  Camera Agent detenido"

# ── 2. Stop Backend ──────────────────────────────────────────

echo "[2/4] Deteniendo Backend..."
if [ -f "logs/backend.pid" ]; then
    kill "$(cat logs/backend.pid)" 2>/dev/null || true
    rm -f logs/backend.pid
fi
pkill -f "uvicorn main:app" 2>/dev/null || true
echo "  Backend detenido"

# ── 3. Stop Garnet ───────────────────────────────────────────

echo "[3/4] Deteniendo Garnet..."
if [ -f "logs/garnet.pid" ]; then
    kill "$(cat logs/garnet.pid)" 2>/dev/null || true
    rm -f logs/garnet.pid
fi
pkill -f "garnet-server" 2>/dev/null || true
echo "  Garnet detenido"

# ── 4. Stop PostgreSQL ───────────────────────────────────────

echo "[4/4] Deteniendo PostgreSQL..."
"$PG_BIN/pg_ctl" stop -D data/pgsql -m fast 2>/dev/null || true
echo "  PostgreSQL detenido"

echo ""
echo "Todos los servicios detenidos."
echo ""
