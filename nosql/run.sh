#!/bin/bash
# Ejecuta un script de nosql/ contra la base configurada en .env (local o Atlas).
#
#   ./nosql/run.sh 00_verificar_conexion.js
#   ./nosql/run.sh 01_create_collections.js
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
if [ ! -f "$RAIZ/.env" ]; then
  echo "Falta $RAIZ/.env (cp .env.example .env)" >&2
  exit 1
fi
set -a; . "$RAIZ/.env"; set +a

: "${MONGO_ADMIN_URI:?define MONGO_ADMIN_URI en .env}"
export MONGO_DB="${MONGO_DB:-hotel}"

if [ $# -lt 1 ]; then
  echo "Uso: $0 <script.js> [más scripts...]" >&2
  exit 1
fi

for script in "$@"; do
  ruta="$RAIZ/nosql/$script"
  [ -f "$ruta" ] || ruta="$script"
  echo "==> $script"
  mongosh "$MONGO_ADMIN_URI" --quiet --file "$ruta"
done
