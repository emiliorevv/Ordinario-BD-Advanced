#!/usr/bin/env bash
set -euo pipefail

DIR_SQL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARCHIVO_ENV="${DIR_SQL}/../.env"

if [ -f "${ARCHIVO_ENV}" ]; then
    set -a
    # shellcheck source=/dev/null
    . "${ARCHIVO_ENV}"
    set +a
fi

: "${PGHOST:=localhost}"
: "${PGPORT:=5432}"
: "${PGUSER:=postgres}"
: "${PGDATABASE:=hotel_bda}"

CONTENEDOR=""
SOLO_ESQUEMA=0
SIN_PREGUNTAR=0
HABITACIONES=20
HUESPEDES=50
RESERVAS=5

uso() {
    cat <<AYUDA
uso: $0 [opciones]

  --docker NOMBRE   ejecutar psql dentro de ese contenedor en lugar del cliente local
  --solo-esquema    aplicar 01 a 05 y omitir los datos de prueba
  --volumen         cargar datos masivos (60 habitaciones, 8000 huespedes, 700 reservas
                    por habitacion) para reproducir evidencia_indices.md
  --si              no pedir confirmacion
  -h, --help        esta ayuda

Variables de conexion: PGHOST, PGPORT, PGUSER, PGDATABASE, PGPASSWORD
AYUDA
}

while [ $# -gt 0 ]; do
    case "$1" in
        --docker)       CONTENEDOR="$2"; shift 2 ;;
        --solo-esquema) SOLO_ESQUEMA=1; shift ;;
        --volumen)      HABITACIONES=60; HUESPEDES=8000; RESERVAS=700; shift ;;
        --si)           SIN_PREGUNTAR=1; shift ;;
        -h|--help)      uso; exit 0 ;;
        *)              echo "opcion desconocida: $1" >&2; uso >&2; exit 1 ;;
    esac
done

if [ -n "${CONTENEDOR}" ]; then
    if ! docker inspect "${CONTENEDOR}" >/dev/null 2>&1; then
        echo "el contenedor '${CONTENEDOR}' no existe" >&2
        exit 1
    fi
    DESTINO="contenedor ${CONTENEDOR}, base ${PGDATABASE} (socket local del contenedor)"
    correr() {
        docker exec -i -u postgres "${CONTENEDOR}" \
            psql -d "${PGDATABASE}" -q -v ON_ERROR_STOP=1 "$@" -f -
    }
else
    if ! command -v psql >/dev/null 2>&1; then
        cat >&2 <<'FALTA'
no se encontro psql.

  macOS:  brew install libpq && brew link --force libpq
  Ubuntu: sudo apt install postgresql-client

O usar el cliente del contenedor:  ./db/aplicar.sh --docker NOMBRE
FALTA
        exit 1
    fi
    if [ -n "${PSQL_STRING_URI:-}" ]; then
        DESTINO="PSQL_STRING_URI $(printf '%s' "${PSQL_STRING_URI}" \
                 | sed -E 's#(://[^:/@]+):[^@]*@#\1:***@#')"
        correr() {
            psql "${PSQL_STRING_URI}" -q -v ON_ERROR_STOP=1 "$@" -f -
        }
    else
        export PGHOST PGPORT PGUSER PGDATABASE
        DESTINO="${PGUSER}@${PGHOST}:${PGPORT}, base ${PGDATABASE}"
        correr() {
            psql -q -v ON_ERROR_STOP=1 "$@" -f -
        }
    fi
fi

echo "destino: ${DESTINO}"
echo
echo "ATENCION esto RECONSTRUYE el esquema desde cero:"
echo "  01_create_database.sql hace DROP TABLE de las 8 tablas"
echo "  06_datos_prueba.sql    hace TRUNCATE y vuelve a sembrar"
echo "Cualquier dato que exista en ${PGDATABASE} se pierde."
echo

if [ "${SIN_PREGUNTAR}" -eq 0 ]; then
    if [ -t 0 ]; then
        read -r -p "continuar? [s/N] " respuesta
        case "${respuesta}" in
            s|S|si|SI|Si) ;;
            *) echo "cancelado"; exit 1 ;;
        esac
    else
        echo "sin terminal interactiva: volver a ejecutar con --si para confirmar" >&2
        exit 1
    fi
fi

fallar() {
    echo "FALLO"
    echo
    echo "se detuvo en $1:" >&2
    echo "$2" | grep -vi 'notice\|skipping' >&2
    echo
    echo "no se aplicaron los pasos siguientes; la base quedo a medias." >&2
    exit 1
}

PASOS=(
    "sql/01_create_database.sql"
    "sql/02_concurrencia.sql"
    "sql/03_procedimientos.sql"
    "sql/04_indices.sql"
    "sql/05_usuarios_roles.sql"
    "config/parametros_por_rol.sql"
)

[ "${SOLO_ESQUEMA}" -eq 0 ] && PASOS+=("sql/06_datos_prueba.sql")

INICIO_TOTAL=$(date +%s)

for paso in "${PASOS[@]}"; do
    archivo="${DIR_SQL}/${paso}"
    if [ ! -f "${archivo}" ]; then
        echo "falta ${archivo}" >&2
        exit 1
    fi

    printf '  %-34s ' "$(basename "${paso}")"
    inicio=$(date +%s)

    if [ "${paso}" = "sql/05_usuarios_roles.sql" ]; then
        salida=$(correr -v clave_recepcion="${CLAVE_RECEPCION:-}" \
                        -v clave_gerencia="${CLAVE_GERENCIA:-}" \
                        -v clave_auditoria="${CLAVE_AUDITORIA:-}" \
                        < "${archivo}" 2>&1) || fallar "${paso}" "${salida}"
        FALTAN_CLAVES=$(printf '%s\n' "${salida}" | grep -i 'sin clave en el .env' || true)
    elif [ "${paso}" = "sql/06_datos_prueba.sql" ]; then
        salida=$(correr -v habitaciones="${HABITACIONES}" \
                        -v huespedes="${HUESPEDES}" \
                        -v reservas_por_habitacion="${RESERVAS}" \
                        < "${archivo}" 2>&1) || fallar "${paso}" "${salida}"
    else
        salida=$(correr < "${archivo}" 2>&1) || fallar "${paso}" "${salida}"
    fi

    echo "ok ($(( $(date +%s) - inicio ))s)"
done

echo
echo "listo en $(( $(date +%s) - INICIO_TOTAL ))s"

if [ -n "${FALTAN_CLAVES:-}" ]; then
    echo
    echo "AVISO ${FALTAN_CLAVES#*WARNING:  }"
    echo "      Se les asigno una clave aleatoria irrecuperable: esos roles NO"
    echo "      pueden conectarse. Definir CLAVE_RECEPCION, CLAVE_GERENCIA y"
    echo "      CLAVE_AUDITORIA en el .env, o ponerlas con ALTER ROLE."
fi

if [ "${SOLO_ESQUEMA}" -eq 0 ]; then
    echo
    correr <<'CONSULTA'
SELECT 'habitacion' AS tabla, count(*) FROM habitacion
UNION ALL SELECT 'huesped',     count(*) FROM huesped
UNION ALL SELECT 'reservacion', count(*) FROM reservacion
UNION ALL SELECT 'pago',        count(*) FROM pago;
CONSULTA
fi
