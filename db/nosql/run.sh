#!/bin/bash
# Ejecuta un script de db/nosql/ contra la base configurada en .env (Atlas).
#
#   ./db/nosql/run.sh 00_verificar_conexion.js
#   ./db/nosql/run.sh 01_create_collections.js
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$DIR/../.." && pwd)"
if [ ! -f "$RAIZ/.env" ]; then
  echo "Falta $RAIZ/.env (cp .env.example .env)" >&2
  exit 1
fi
# Lo que venga de la terminal (p. ej. MONGO_DB=otra ./run.sh ...) gana sobre .env.
MONGO_DB_TERMINAL="${MONGO_DB:-}"
set -a; . "$RAIZ/.env"; set +a

: "${MONGO_ADMIN_URI:?define MONGO_ADMIN_URI en .env}"
export MONGO_DB="${MONGO_DB_TERMINAL:-${MONGO_DB:-hotel}}"

if [ $# -lt 1 ]; then
  echo "Uso: $0 <script.js> [más scripts...]" >&2
  exit 1
fi

for script in "$@"; do
  ruta="$DIR/$script"
  [ -f "$ruta" ] || ruta="$script"
  echo "==> $script"
  mongosh "$MONGO_ADMIN_URI" --quiet --file "$ruta"
done
