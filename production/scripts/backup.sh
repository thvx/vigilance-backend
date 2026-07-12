#!/usr/bin/env bash
# ============================================================
# Database Backup (macOS / Linux)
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

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="backups"
MAX_BACKUPS=10

mkdir -p "$BACKUP_DIR"

echo "Creando backup de base de datos..."

BACKUP_FILE="$BACKUP_DIR/vigilance_$TIMESTAMP.sql"
"$PG_BIN/pg_dump" -U vigilance -h localhost vigilance > "$BACKUP_FILE"

SIZE=$(du -h "$BACKUP_FILE" | cut -f1)
echo "Backup creado: $BACKUP_FILE ($SIZE)"

# Rotate old backups
BACKUP_COUNT=$(ls -1 "$BACKUP_DIR"/vigilance_*.sql 2>/dev/null | wc -l)
if [ "$BACKUP_COUNT" -gt "$MAX_BACKUPS" ]; then
    ls -1t "$BACKUP_DIR"/vigilance_*.sql | tail -n +$((MAX_BACKUPS + 1)) | while read -r old; do
        rm "$old"
        echo "  Backup antiguo eliminado: $(basename "$old")"
    done
fi

echo ""
