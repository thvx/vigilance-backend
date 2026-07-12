#!/usr/bin/env bash
# ============================================================
# First-Time Setup (macOS / Linux)
# ============================================================
# Usage: bash scripts/setup.sh [--skip-yolo] [--skip-downloads]
# ============================================================

set -euo pipefail

SKIP_YOLO=false
SKIP_DOWNLOADS=false
for arg in "$@"; do
    case $arg in
        --skip-yolo) SKIP_YOLO=true ;;
        --skip-downloads) SKIP_DOWNLOADS=true ;;
    esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PG_VERSION="15"

echo "============================================"
echo " Setup"
echo "============================================"
echo ""

# ── 1. Check prerequisites ──────────────────────────────────

echo "[1/9] Verificando prerequisitos..."

PYTHON_CMD=""
for cmd in python3.11 python3 python; do
    if command -v $cmd &>/dev/null; then
        ver=$($cmd --version 2>&1)
        if echo "$ver" | grep -q "3.11"; then
            PYTHON_CMD=$cmd
            break
        fi
    fi
done

if [ -z "$PYTHON_CMD" ]; then
    echo "ERROR: Python 3.11 no encontrado."
    echo "  macOS: brew install python@3.11"
    echo "  Linux: sudo apt install python3.11 python3.11-venv"
    exit 1
fi
echo "  Python: $PYTHON_CMD ($($PYTHON_CMD --version 2>&1))"

# ── 2. Create directory structure ────────────────────────────

echo "[2/9] Creando estructura de directorios..."

mkdir -p data/{pgsql,garnet,clips,models} logs backups services
echo "  Directorios creados"

# ── 3. Download/Install PostgreSQL ───────────────────────────

if [ "$SKIP_DOWNLOADS" = false ]; then
    echo "[3/9] Configurando PostgreSQL..."

    if [ "$(uname)" = "Darwin" ]; then
        if ! command -v pg_ctl &>/dev/null; then
            echo "  Instalando PostgreSQL via Homebrew..."
            brew install postgresql@$PG_VERSION
            brew link postgresql@$PG_VERSION --force
        fi
        PG_BIN="$(brew --prefix postgresql@$PG_VERSION)/bin"
    else
        if ! command -v pg_ctl &>/dev/null; then
            echo "  Instalando PostgreSQL..."
            sudo apt-get update && sudo apt-get install -y postgresql-$PG_VERSION
        fi
        PG_BIN="/usr/lib/postgresql/$PG_VERSION/bin"
    fi
    echo "  PostgreSQL disponible: $PG_BIN"

    # ── 4. Install Garnet (dotnet tool) ─────────────────────

    echo "[4/9] Instalando Garnet..."

    if [ ! -f "services/garnet/garnet-server" ]; then
        if ! command -v dotnet &>/dev/null; then
            echo "  ERROR: .NET SDK no encontrado."
            echo "  macOS: brew install dotnet@8"
            echo "  Linux: https://dotnet.microsoft.com/download/dotnet/8.0"
            exit 1
        fi
        dotnet tool install garnet-server --tool-path services/garnet
        echo "  Garnet instalado en services/garnet/"
    else
        echo "  Garnet ya existe, omitiendo instalacion"
    fi
else
    echo "[3/9] Descarga omitida (flag --skip-downloads)"
    echo "[4/9] Descarga omitida (flag --skip-downloads)"
    PG_BIN="$(command -v pg_ctl | xargs dirname 2>/dev/null || echo '/usr/lib/postgresql/15/bin')"
fi

# ── 5. Create Python venv ────────────────────────────────────

echo "[5/9] Creando entorno virtual Python..."

if [ ! -f "app/venv/bin/python" ]; then
    $PYTHON_CMD -m venv app/venv
    echo "  Instalando dependencias (esto puede tardar varios minutos)..."
    app/venv/bin/pip install --upgrade pip wheel setuptools > /dev/null
    app/venv/bin/pip install -r app/requirements.txt
    echo "  Entorno virtual creado y dependencias instaladas"
else
    echo "  Entorno virtual ya existe, omitiendo"
fi

# ── 6. Initialize PostgreSQL ────────────────────────────────

echo "[6/9] Inicializando base de datos PostgreSQL..."

if [ ! -f "data/pgsql/PG_VERSION" ]; then
    "$PG_BIN/initdb" -D data/pgsql -U vigilance -E UTF8 -A trust
    echo "  Base de datos inicializada"
fi

echo "  Iniciando PostgreSQL temporalmente..."
"$PG_BIN/pg_ctl" start -D data/pgsql -l logs/pgsql-setup.log -w
"$PG_BIN/createdb" -U vigilance vigilance 2>/dev/null || echo "  Base de datos 'vigilance' ya existe"
echo "  PostgreSQL listo"

# ── 7. Generate .env ─────────────────────────────────────────

echo "[7/9] Configurando entorno..."

if [ ! -f "config/.env" ]; then
    SECRET_KEY=$(app/venv/bin/python -c "import secrets; print(secrets.token_hex(32))")
    PG_PASSWORD=$(app/venv/bin/python -c "import secrets; print(secrets.token_hex(16))")
    SERVER_TOKEN=$(app/venv/bin/python -c "import secrets; print(secrets.token_hex(24))")
    SEED_PWD=$(app/venv/bin/python -c "import secrets; print(secrets.token_hex(8))")

    sed -e "s|SECRET_KEY=CHANGE_ME_AT_LEAST_32_CHARACTERS_LONG|SECRET_KEY=$SECRET_KEY|" \
        -e "s|POSTGRES_PASSWORD=CHANGE_ME|POSTGRES_PASSWORD=$PG_PASSWORD|" \
        -e "s|DATABASE_URL=postgresql+asyncpg://vigilance:CHANGE_ME@|DATABASE_URL=postgresql+asyncpg://vigilance:$PG_PASSWORD@|" \
        -e "s|\"local_1\": \"CHANGE_ME\"|\"local_1\": \"$SERVER_TOKEN\"|" \
        -e "s|BACKEND_TOKEN=CHANGE_ME|BACKEND_TOKEN=$SERVER_TOKEN|" \
        -e "s|SEED_USER_PASSWORD=CHANGE_ME|SEED_USER_PASSWORD=$SEED_PWD|" \
        config/.env.template > config/.env

    echo "  Archivo config/.env generado con credenciales aleatorias"
    echo "  IMPORTANTE: Revisa config/.env y ajusta los valores"

    "$PG_BIN/psql" -U vigilance -d vigilance -c "ALTER USER vigilance PASSWORD '$PG_PASSWORD';"
    sed -i.bak 's/trust/md5/g' data/pgsql/pg_hba.conf && rm -f data/pgsql/pg_hba.conf.bak
    "$PG_BIN/pg_ctl" reload -D data/pgsql
else
    echo "  config/.env ya existe, omitiendo generacion"
fi

# ── 8. Run migrations ────────────────────────────────────────

echo "[8/9] Ejecutando migraciones de base de datos..."

export PYTHONPATH="$ROOT/app"
cp config/.env app/.env
cd app && ../app/venv/bin/python -m alembic -c ../config/alembic.ini upgrade head && cd ..
echo "  Migraciones completadas"

# ── 9. Pre-download YOLO11n weights (optional) ────────────────

if [ "$SKIP_YOLO" = false ]; then
    echo "[9/9] Descargando pesos YOLO11n (~6MB)..."
    app/venv/bin/python -c "from ultralytics import YOLO; YOLO('data/models/yolo11n.pt'); print('Pesos YOLO11n descargados.')"
    echo "  Pesos YOLO11n descargados"
else
    echo "[9/9] Descarga de YOLO11n omitida (flag --skip-yolo)"
fi

# ── Cleanup ──────────────────────────────────────────────────

echo ""
echo "Deteniendo PostgreSQL temporal..."
"$PG_BIN/pg_ctl" stop -D data/pgsql -m fast

echo ""
echo "============================================"
echo " Setup completado exitosamente"
echo "============================================"
echo ""
echo "Credenciales guardadas en: config/.env"
echo ""
echo "Siguiente paso: bash scripts/start.sh"
echo ""
