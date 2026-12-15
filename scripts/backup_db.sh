#!/usr/bin/env bash
# Respaldo lógico de Tarifapp.
#
# Uso local (SQLite):
#   ./scripts/backup_db.sh
#
# Uso contra producción (Postgres de Render):
#   DATABASE_URL='postgresql://...' ./scripts/backup_db.sh
#
# El archivo queda en backups/ (ignorado por git) con permisos 600.
# Para restaurar (sobrescribe filas con el mismo pk):
#   gunzip -c archivo.json.gz > /tmp/tarifapp.json
#   backend/.venv/bin/python backend/manage.py loaddata /tmp/tarifapp.json
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/backend"

if [[ ! -x .venv/bin/python ]]; then
  echo "No existe backend/.venv. Crea el entorno e instala requirements.txt." >&2
  exit 1
fi

mkdir -p "$ROOT/backups"
umask 077
STAMP="$(date +%Y%m%d-%H%M%S)"
LABEL="${BACKUP_LABEL:-local}"
OUT="$ROOT/backups/tarifapp-$LABEL-$STAMP-$$.json.gz"

.venv/bin/python manage.py backup_data | gzip > "$OUT"

chmod 600 "$OUT"
find "$ROOT/backups" -name 'tarifapp-*.json.gz' -type f -mtime +30 -delete
echo "Respaldo creado: $OUT"
echo "Tamaño: $(du -h "$OUT" | cut -f1)"
