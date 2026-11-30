#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
    echo "uso: $0 <archivo.dump> [archivo_globales.sql]" >&2
    exit 1
fi

ARCHIVO_DATOS="$1"
ARCHIVO_GLOBALES="${2:-}"

: "${PGHOST:=localhost}"
: "${PGPORT:=5432}"
: "${PGUSER:=postgres}"
: "${PGDATABASE:=hotel_bda}"

export PGHOST PGPORT PGUSER

if [ ! -f "${ARCHIVO_DATOS}" ]; then
    echo "no existe ${ARCHIVO_DATOS}" >&2
    exit 1
fi

if [ -z "${ARCHIVO_GLOBALES}" ]; then
    SELLO="$(basename "${ARCHIVO_DATOS}" .dump | sed 's/.*_\([0-9]\{8\}_[0-9]\{6\}\)$/\1/')"
    CANDIDATO="$(dirname "${ARCHIVO_DATOS}")/globales_${SELLO}.sql"
    [ -f "${CANDIDATO}" ] && ARCHIVO_GLOBALES="${CANDIDATO}"
fi

echo "verificando el archivo..."
pg_restore --list "${ARCHIVO_DATOS}" >/dev/null

if [ -n "${ARCHIVO_GLOBALES}" ]; then
    echo "restaurando roles y permisos desde $(basename "${ARCHIVO_GLOBALES}")"
    psql --dbname=postgres --quiet --file="${ARCHIVO_GLOBALES}" 2>&1 \
        | grep -iv 'already exists' || true
else
    echo "AVISO sin archivo de globales: si las tablas pertenecen a hotel_owner,"
    echo "      la restauracion fallara porque ese rol no existira."
fi

if ! psql --dbname=postgres --quiet --tuples-only \
        --command="SELECT 1 FROM pg_database WHERE datname='${PGDATABASE}'" | grep -q 1; then
    echo "creando la base ${PGDATABASE}"
    psql --dbname=postgres --quiet --command="CREATE DATABASE ${PGDATABASE}"
fi

echo "restaurando datos en ${PGDATABASE}"
pg_restore --dbname="${PGDATABASE}" --clean --if-exists \
           --exit-on-error "${ARCHIVO_DATOS}"

echo "restauracion terminada"
psql --dbname="${PGDATABASE}" --command="
SELECT 'habitacion' AS tabla, count(*) FROM habitacion
UNION ALL SELECT 'huesped', count(*) FROM huesped
UNION ALL SELECT 'reservacion', count(*) FROM reservacion
UNION ALL SELECT 'pago', count(*) FROM pago;"

SIN_CLAVE="$(psql --dbname=postgres --tuples-only --no-align --command="
SELECT string_agg(r.rolname, ' ')
  FROM pg_roles r
  LEFT JOIN pg_authid a ON a.oid = r.oid
 WHERE r.rolcanlogin AND r.rolname LIKE 'app_%' AND a.rolpassword IS NULL")"

if [ -n "${SIN_CLAVE}" ]; then
    echo
    echo "ATENCION los respaldos se generan con --no-role-passwords, asi que estos"
    echo "         roles quedaron SIN contrasena y no podran conectarse:"
    echo "           ${SIN_CLAVE}"
    echo "         Reponerlas desde el .env antes de levantar la aplicacion:"
    for rol in ${SIN_CLAVE}; do
        echo "           ALTER ROLE ${rol} PASSWORD '<clave del .env>';"
    done
fi
