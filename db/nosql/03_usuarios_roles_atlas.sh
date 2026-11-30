#!/bin/bash
# 03 — Roles personalizados y usuarios de BD en MongoDB Atlas.
#
#   atlas auth login                      # una vez, abre el navegador
#   ./db/nosql/03_usuarios_roles_atlas.sh
#
# Atlas NO permite createRole/createUser desde mongosh (los revierte), así que
# este script usa la Atlas CLI. Es idempotente: crea lo que falta y actualiza
# los privilegios de lo que ya existe. Las contraseñas de los usuarios se generan
# al azar la primera vez y se guardan SOLO en .env (nunca se imprimen).
#
# Equivalente en MongoDB autogestionado (para la documentación):
#   db.getSiblingDB("admin").createRole({ role: "rol_auditor",
#     privileges: [{ resource: { db: "hotel", collection: "" }, actions: ["find", "listCollections"] }],
#     roles: [] })
#   db.getSiblingDB("admin").createUser({ user: "app_auditoria", pwd: "...", roles: ["rol_auditor"] })
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$DIR/../.." && pwd)"
ENV_FILE="$RAIZ/.env"
[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (cp .env.example .env)" >&2; exit 1; }
set -a; . "$ENV_FILE"; set +a

: "${MONGO_ATLAS_PROJECT_ID:?define MONGO_ATLAS_PROJECT_ID en .env (atlas projects list)}"
DB="${MONGO_DB:-hotel}"
P=(--projectId "$MONGO_ATLAS_PROJECT_ID")

atlas auth whoami >/dev/null 2>&1 || { echo "Inicia sesión primero: atlas auth login" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Roles (privilegios mínimos por colección; la bitácora es de solo inserción
# para todos: nadie puede editar ni borrar eventos, ni siquiera el gerente).
# ---------------------------------------------------------------------------
priv() { local acciones="$1" coleccion="$2" out=() a; IFS=, read -ra lista <<<"$acciones"
  for a in "${lista[@]}"; do out+=("$a@$DB${coleccion:+.$coleccion}"); done
  (IFS=,; echo "${out[*]}"); }

ROL_RECEPCIONISTA="$(priv LIST_COLLECTIONS ""),$(priv FIND,INSERT,UPDATE perfiles_huesped),$(priv FIND,INSERT resenas),$(priv FIND,INSERT,UPDATE stats_habitacion),$(priv INSERT bitacora)"
ROL_GERENTE="$(priv FIND bitacora),$(priv UPDATE,REMOVE resenas),$(priv REMOVE perfiles_huesped)"
ROL_AUDITOR="$(priv FIND,LIST_COLLECTIONS "")"
ROL_APP_SERVICIO="$(priv INSERT bitacora),$(priv FIND,INSERT,UPDATE perfiles_huesped)"

roles_existentes="$(atlas customDbRoles list "${P[@]}" -o json | python3 -c 'import json,sys; print(" ".join(r["roleName"] for r in json.load(sys.stdin) or []))')"

aplicar_rol() { # nombre privilegios [rol_heredado]
  local nombre="$1" privilegios="$2" heredado="${3:-}" extra=()
  [ -n "$heredado" ] && extra=(--inheritedRole "$heredado@admin")
  if [[ " $roles_existentes " == *" $nombre "* ]]; then
    atlas customDbRoles update "$nombre" --privilege "$privilegios" ${extra[@]+"${extra[@]}"} "${P[@]}" >/dev/null
    echo "rol actualizado  $nombre"
  else
    atlas customDbRoles create "$nombre" --privilege "$privilegios" ${extra[@]+"${extra[@]}"} "${P[@]}" >/dev/null
    echo "rol creado       $nombre"
  fi
}

aplicar_rol rol_recepcionista "$ROL_RECEPCIONISTA"
aplicar_rol rol_gerente       "$ROL_GERENTE" rol_recepcionista   # todo lo del recepcionista + extras
aplicar_rol rol_auditor       "$ROL_AUDITOR"
aplicar_rol rol_app_servicio  "$ROL_APP_SERVICIO"

# ---------------------------------------------------------------------------
# Usuarios: uno por rol de la app (la seguridad la aplica la base, no la UI)
# + app_user para procesos internos (reintentos del outbox, sección 3.4).
#
# Se llaman IGUAL que los usuarios de PostgreSQL (db/sql/05_usuarios_roles.sql)
# y usan la MISMA contraseña (PASS_APP_* en .env), así el login de la app pide
# una sola credencial y con ella se conecta a las dos bases.
# Correr el script de nuevo vuelve a aplicar la contraseña de .env: si cambia la
# de PostgreSQL, se actualiza PASS_APP_* y se corre otra vez.
# ---------------------------------------------------------------------------
usuarios_existentes="$(atlas dbusers list "${P[@]}" -o json | python3 -c 'import json,sys; print(" ".join(u["username"] for u in json.load(sys.stdin).get("results", [])))')"

asegurar_password() { # VARIABLE -> genera y guarda en .env si no existe
  local var="$1"
  if [ -z "${!var:-}" ]; then
    local nueva; nueva="$(openssl rand -hex 16)"
    printf '%s="%s"\n' "$var" "$nueva" >> "$ENV_FILE"
    printf -v "$var" '%s' "$nueva"
    echo "contraseña nueva guardada en .env -> $var"
  fi
}

aplicar_usuario() { # usuario rol VARIABLE_PASSWORD descripcion
  local usuario="$1" rol="$2" var="$3" desc="$4"
  asegurar_password "$var"
  if [[ " $usuarios_existentes " == *" $usuario "* ]]; then
    # Reaplica rol y contraseña (por si cambió la de PostgreSQL en .env).
    atlas dbusers update "$usuario" --role "$rol" --password "${!var}" "${P[@]}" >/dev/null
    echo "usuario actualizado  $usuario -> $rol"
  else
    atlas dbusers create --username "$usuario" --password "${!var}" --role "$rol" --desc "$desc" "${P[@]}" >/dev/null
    echo "usuario creado       $usuario -> $rol"
  fi
}

aplicar_usuario app_recepcion rol_recepcionista PASS_APP_RECEPCION  "App: rol recepcionista (mismo usuario en PG)"
aplicar_usuario app_gerencia  rol_gerente       PASS_APP_GERENCIA   "App: rol gerente (mismo usuario en PG)"
aplicar_usuario app_auditoria rol_auditor       PASS_APP_AUDITORIA  "App: rol auditor, solo lectura (mismo usuario en PG)"
aplicar_usuario app_user      rol_app_servicio  MONGO_PASS_APP_USER "Procesos internos (outbox), solo Mongo"

# Usuarios con los nombres anteriores (antes de alinearlos con PostgreSQL).
for viejo in hotel_recepcionista hotel_gerente hotel_auditor; do
  if [[ " $usuarios_existentes " == *" $viejo "* ]]; then
    atlas dbusers delete "$viejo" --force "${P[@]}" >/dev/null
    echo "usuario eliminado    $viejo (reemplazado por su equivalente app_*)"
  fi
done

echo
echo "Listo. En el cluster gratuito los cambios tardan hasta ~30 s en aplicarse."
echo "Prueba los permisos con: ./db/nosql/run.sh tests/03_roles.test.js"
