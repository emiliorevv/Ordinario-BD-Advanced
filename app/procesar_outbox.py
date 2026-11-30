"""Reintenta lo pendiente en pendientes_mongo sin abrir la app (para cron).

    python -m app.procesar_outbox            # hasta 50 pendientes
    python -m app.procesar_outbox --limite 200

Se conecta a PostgreSQL como app_gerencia (CLAVE_GERENCIA en .env), que es el único
rol con SELECT/UPDATE sobre pendientes_mongo, y escribe en MongoDB como app_user.
Ejemplo de cron (cada 10 minutos):
    */10 * * * * cd /ruta/al/repo && .venv/bin/python -m app.procesar_outbox >> backup/out/outbox.log 2>&1
"""
import argparse
import sys

from app import config
from app.servicios import auth, outbox


def main() -> int:
    ap = argparse.ArgumentParser(description="Reintenta pendientes_mongo (outbox).")
    ap.add_argument("--limite", type=int, default=50)
    a = ap.parse_args()
    clave = config.ROLES["gerente"].clave_demo()
    if not clave:
        sys.exit("Falta CLAVE_GERENCIA en .env")
    rol, _ = auth.conectar("app_gerencia", clave)
    resultados = outbox.procesar(rol, limite=a.limite)
    for r in resultados:
        print(f"#{r['id']}: {'✔' if r['ok'] else '✖'} {r['estado']} · {r['detalle']}")
    print(f"{len(resultados)} procesados, {sum(not r['ok'] for r in resultados)} con error.")
    return 0 if all(r["ok"] for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
