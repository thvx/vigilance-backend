#!/usr/bin/env bash
# ============================================================
# Service Status (macOS / Linux)
# ============================================================

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -d "services/pgsql/bin" ]; then
    PG_BIN="services/pgsql/bin"
elif [ "$(uname)" = "Darwin" ]; then
    PG_BIN="$(brew --prefix postgresql@15 2>/dev/null)/bin"
else
    PG_BIN="/usr/lib/postgresql/15/bin"
fi

echo ""
echo "============================================"
echo " Estado de servicios"
echo "============================================"
echo ""

# PostgreSQL
if "$PG_BIN/pg_isready" -h localhost -p 5432 &>/dev/null; then
    echo "  [OK]    PostgreSQL        localhost:5432"
else
    echo "  [FAIL]  PostgreSQL        no responde"
fi

# Garnet
if nc -z 127.0.0.1 6379 2>/dev/null; then
    echo "  [OK]    Garnet            localhost:6379"
else
    echo "  [FAIL]  Garnet            no responde"
fi

# Backend
if curl -sf http://localhost:8000/health &>/dev/null; then
    AI_STATUS=$(curl -sf http://localhost:8000/health | python3 -c "import sys,json; print(json.load(sys.stdin).get('ai_engine','unknown'))" 2>/dev/null || echo "unknown")
    echo "  [OK]    Backend API       http://localhost:8000  (AI: $AI_STATUS)"
else
    echo "  [FAIL]  Backend API       no responde"
fi

# Camera Agent
if pgrep -f "camera-agent/main.py" &>/dev/null; then
    PID=$(pgrep -f "camera-agent/main.py")
    echo "  [OK]    Camera Agent      PID: $PID"
else
    echo "  [----]  Camera Agent      no corriendo"
fi

echo ""
