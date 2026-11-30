#!/bin/bash
# Respaldo de la base "hotel" de Atlas con mongodump (un solo archivo comprimido).
#
#   ./db/nosql/respaldo_mongo.sh            # -> backup/out/mongo_hotel_AAAAMMDD_HHMMSS.archive.gz
#   ./db/nosql/respaldo_mongo.sh ruta.gz    # nombre de salida propio
#
# El archivo incluye documentos, índices y validadores $jsonSchema de cada
# colección. No incluye usuarios ni roles: en Atlas no se puede usar
# --dumpDbUsersAndRoles; esos se recrean con 03_usuarios_roles_atlas.sh.
# Subirlo a la nube y borrar respaldos viejos lo hace backup/respaldo.py (Persona 3),
# que llama a este script.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$DIR/../.." && pwd)"
[ -f "$RAIZ/.env" ] || { echo "Falta $RAIZ/.env" >&2; exit 1; }
set -a; . "$RAIZ/.env"; set +a
: "${MONGO_ADMIN_URI:?define MONGO_ADMIN_URI en .env}"
DB="${MONGO_DB:-hotel}"

SALIDA="${1:-$RAIZ/backup/out/mongo_${DB}_$(date +%Y%m%d_%H%M%S).archive.gz}"
mkdir -p "$(dirname "$SALIDA")"

echo "Respaldando $DB -> $SALIDA"
# --readPreference=secondary: no carga al primario mientras la app escribe.
mongodump --uri="$MONGO_ADMIN_URI" --db="$DB" --readPreference=secondary \
  --gzip --archive="$SALIDA" --quiet

TAMANO=$(du -h "$SALIDA" | cut -f1)
echo "OK  $SALIDA ($TAMANO)"
