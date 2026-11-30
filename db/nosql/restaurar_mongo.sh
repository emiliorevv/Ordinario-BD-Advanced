#!/bin/bash
# Restaura la base "hotel" en Atlas desde un archivo de respaldo_mongo.sh.
#
#   ./db/nosql/restaurar_mongo.sh backup/out/mongo_hotel_AAAAMMDD_HHMMSS.archive.gz
#
# REEMPLAZA las colecciones (--drop): lo que se escribió después del respaldo se
# pierde. Pide confirmación salvo que se pase CONFIRMAR=si.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$DIR/../.." && pwd)"
[ -f "$RAIZ/.env" ] || { echo "Falta $RAIZ/.env" >&2; exit 1; }
set -a; . "$RAIZ/.env"; set +a
: "${MONGO_ADMIN_URI:?define MONGO_ADMIN_URI en .env}"
DB="${MONGO_DB:-hotel}"

ARCHIVO="${1:?Uso: $0 <archivo.archive.gz>}"
[ -f "$ARCHIVO" ] || { echo "No existe $ARCHIVO" >&2; exit 1; }

if [ "${CONFIRMAR:-}" != "si" ]; then
  read -r -p "Esto reemplaza las colecciones de '$DB' con $ARCHIVO. ¿Continuar? (si/no) " r
  [ "$r" = "si" ] || { echo "Cancelado."; exit 1; }
fi

echo "Restaurando $ARCHIVO -> $DB"
mongorestore --uri="$MONGO_ADMIN_URI" --nsInclude="$DB.*" --drop \
  --gzip --archive="$ARCHIVO" --quiet

echo "OK  restaurado. Documentos por colección:"
mongosh "$MONGO_ADMIN_URI" --quiet --eval "
  const h = db.getSiblingDB('$DB');
  h.getCollectionNames().sort().forEach(c => print('  ' + c.padEnd(18) + h.getCollection(c).countDocuments()));
"
