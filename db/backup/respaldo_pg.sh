#!/usr/bin/env bash
set -euo pipefail

: "${PGHOST:=localhost}"
: "${PGPORT:=5432}"
: "${PGUSER:=postgres}"
: "${PGDATABASE:=hotel_bda}"
: "${DIR_RESPALDOS:=./respaldos}"
: "${DIAS_RETENCION:=7}"

export PGHOST PGPORT PGUSER PGDATABASE

SELLO="$(date +%Y%m%d_%H%M%S)"
ARCHIVO_DATOS="${DIR_RESPALDOS}/${PGDATABASE}_${SELLO}.dump"
ARCHIVO_GLOBALES="${DIR_RESPALDOS}/globales_${SELLO}.sql"
BITACORA="${DIR_RESPALDOS}/respaldo.log"

mkdir -p "${DIR_RESPALDOS}"

registrar() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "${BITACORA}"
}

registrar "INICIO respaldo de ${PGDATABASE} en ${PGHOST}:${PGPORT}"

pg_dumpall --globals-only --no-role-passwords \
            --database="${PGDATABASE}" --file="${ARCHIVO_GLOBALES}"
registrar "globales (roles y permisos) -> $(basename "${ARCHIVO_GLOBALES}")"

pg_dump --format=custom --compress=9 --verbose \
        --file="${ARCHIVO_DATOS}" "${PGDATABASE}" 2>>"${BITACORA}"

if ! pg_restore --list "${ARCHIVO_DATOS}" >/dev/null 2>&1; then
    registrar "ERROR el respaldo quedo corrupto, se elimina"
    rm -f "${ARCHIVO_DATOS}"
    exit 1
fi

TAMANIO="$(du -h "${ARCHIVO_DATOS}" | cut -f1)"
OBJETOS="$(pg_restore --list "${ARCHIVO_DATOS}" | grep -c '^[0-9]')"
registrar "datos -> $(basename "${ARCHIVO_DATOS}") (${TAMANIO}, ${OBJETOS} objetos) verificado"

BORRADOS=0
while IFS= read -r viejo; do
    rm -f "${viejo}"
    BORRADOS=$((BORRADOS + 1))
done < <(find "${DIR_RESPALDOS}" -maxdepth 1 -type f \
              \( -name '*.dump' -o -name 'globales_*.sql' \) \
              -mtime "+${DIAS_RETENCION}")

registrar "retencion: ${BORRADOS} respaldo(s) de mas de ${DIAS_RETENCION} dias eliminados"
registrar "FIN respaldo correcto"

echo "${ARCHIVO_DATOS}"
