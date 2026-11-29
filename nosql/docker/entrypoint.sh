#!/bin/bash
# Genera el keyFile del replica set (si no existe) con los permisos que exige
# mongod (400, dueño mongodb) y delega al entrypoint oficial de la imagen.
set -euo pipefail

KEYFILE=/data/configdb/keyfile

if [ ! -f "$KEYFILE" ]; then
  echo "[entrypoint] Generando keyFile del replica set en $KEYFILE"
  openssl rand -base64 756 > "$KEYFILE"
fi
chmod 400 "$KEYFILE"
chown mongodb:mongodb "$KEYFILE"

exec docker-entrypoint.sh "$@"
