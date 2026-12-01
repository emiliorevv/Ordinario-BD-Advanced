"""Descarga un respaldo de Google Drive, lo verifica y lo restaura.

    .venv/bin/python backup/restaurar.py --listar
    .venv/bin/python backup/restaurar.py                      # el más reciente, en bases de prueba
    .venv/bin/python backup/restaurar.py 20261130_191800      # uno en particular

Qué hace:
  1. Descarga la carpeta del respaldo desde Drive a backup/out/descargas/<sello>/.
  2. Compara el SHA-256 de cada archivo con manifiesto.json: si no coincide, se detiene.
  3. MongoDB: restaura en la base MONGO_DESTINO (por defecto "hotel_restaurada"), así
     la base real "hotel" no se toca. Para restaurar encima de "hotel", pasar
     --mongo-destino hotel (pide confirmación).
  4. PostgreSQL: verifica el archivo con pg_restore --list. Solo restaura si se pasa
     --pg-destino con la URI de una base vacía o de prueba (pide confirmación), porque
     pg_restore --clean reemplaza las tablas.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
from respaldo import DESTINO, RAIZ, SALIDA, correr, sha256  # noqa: E402


def entorno_pg(uri: str) -> dict:
    u = urlsplit(uri)
    env = dict(os.environ)
    env.update({
        "PGHOST": u.hostname or "localhost",
        "PGPORT": str(u.port or 5432),
        "PGUSER": unquote(u.username or "postgres"),
        "PGPASSWORD": unquote(u.password or ""),
        "PGDATABASE": (u.path or "/postgres").lstrip("/") or "postgres",
        "PGSSLMODE": parse_qs(u.query).get("sslmode", ["prefer"])[0],
    })
    for bin_pg in (os.getenv("PG_BIN"), "/opt/homebrew/opt/libpq/bin", "/usr/local/opt/libpq/bin"):
        if bin_pg and Path(bin_pg, "pg_restore").exists():
            env["PATH"] = f"{bin_pg}:{env['PATH']}"
            break
    return env


def confirmar(texto: str) -> None:
    if os.getenv("CONFIRMAR") == "si":
        return
    if input(f"{texto} ¿Continuar? (si/no) ").strip() != "si":
        sys.exit("Cancelado.")


def respaldos_en_drive() -> list[str]:
    carpetas = json.loads(correr(["rclone", "lsjson", "--dirs-only", DESTINO]))
    return sorted(c["Name"] for c in carpetas)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sello", nargs="?", help="carpeta del respaldo (AAAAMMDD_HHMMSS); por defecto la más reciente")
    p.add_argument("--listar", action="store_true", help="solo lista los respaldos que hay en Drive")
    p.add_argument("--mongo-destino", default=os.getenv("MONGO_DESTINO", "hotel_restaurada"))
    p.add_argument("--pg-destino", help="URI de la base PostgreSQL donde restaurar (si se omite, solo se verifica)")
    a = p.parse_args()

    disponibles = respaldos_en_drive()
    if a.listar:
        print(f"Respaldos en {DESTINO}:")
        for s in disponibles:
            print(" ", s)
        return 0
    if not disponibles:
        sys.exit(f"No hay respaldos en {DESTINO}")
    sello = a.sello or disponibles[-1]
    if sello not in disponibles:
        sys.exit(f"No existe {sello} en Drive. Usa --listar.")

    carpeta = SALIDA / "descargas" / sello
    print(f"Descargando {DESTINO}/{sello} -> {carpeta}")
    correr(["rclone", "copy", f"{DESTINO}/{sello}", str(carpeta)])

    manifiesto = json.loads((carpeta / "manifiesto.json").read_text())
    for nombre, datos in manifiesto["archivos"].items():
        if sha256(carpeta / nombre) != datos["sha256"]:
            sys.exit(f"ERROR {nombre}: el SHA-256 no coincide con el manifiesto; respaldo dañado")
        print(f"  ok  {nombre} ({datos['bytes'] / 1024:.0f} KB, SHA-256 coincide)")

    mongo = next(carpeta.glob("mongo_*.archive.gz"))
    origen = os.getenv("MONGO_DB", "hotel")
    if a.mongo_destino == origen:
        confirmar(f"Esto REEMPLAZA las colecciones de la base real '{origen}'.")
    print(f"MongoDB: {mongo.name} -> base '{a.mongo_destino}'")
    correr(["mongorestore", f"--uri={os.environ['MONGO_ADMIN_URI']}", "--gzip", f"--archive={mongo}",
            f"--nsInclude={origen}.*", f"--nsFrom={origen}.*", f"--nsTo={a.mongo_destino}.*",
            "--drop", "--quiet"])
    conteo = correr(["mongosh", os.environ["MONGO_ADMIN_URI"], "--quiet", "--eval",
                     f"const d=db.getSiblingDB('{a.mongo_destino}');"
                     "d.getCollectionNames().sort().forEach(c=>print('  '+c.padEnd(18)+d.getCollection(c).countDocuments()))"])
    print(conteo.rstrip())

    dump_pg = next(p for p in carpeta.glob("*.dump"))
    env = entorno_pg(a.pg_destino or os.getenv("PSQL_STRING_URI", ""))
    objetos = [l for l in correr(["pg_restore", "--list", str(dump_pg)], env).splitlines() if l[:1].isdigit()]
    tablas = sum(" TABLE DATA " in l for l in objetos)
    print(f"PostgreSQL: {dump_pg.name} íntegro ({len(objetos)} objetos, {tablas} tablas con datos)")
    if a.pg_destino:
        confirmar(f"Esto REEMPLAZA las tablas de {env['PGUSER']}@{env['PGHOST']}/{env['PGDATABASE']}.")
        # El dump es solo del esquema public: las extensiones se crean aparte.
        for ext in manifiesto.get("extensiones_pg", ["btree_gist", "pg_trgm"]):
            correr(["psql", "-qc", f'CREATE EXTENSION IF NOT EXISTS "{ext}" WITH SCHEMA public'], env)
        # Se omite la entrada "SCHEMA public": ya existe y no se puede borrar
        # porque las extensiones dependen de él.
        lista = carpeta / "pg_restore.lista"
        lista.write_text("\n".join(l for l in correr(["pg_restore", "--list", str(dump_pg)], env).splitlines()
                                   if " SCHEMA - public " not in l))
        correr(["pg_restore", "--dbname", env["PGDATABASE"], "--clean", "--if-exists", "--exit-on-error",
                "--no-owner", "--no-privileges", f"--use-list={lista}", str(dump_pg)], env)
        conteo_pg = correr(["psql", "-Atc",
                            "SELECT 'tipo_habitacion', count(*) FROM tipo_habitacion UNION ALL "
                            "SELECT 'habitacion', count(*) FROM habitacion UNION ALL "
                            "SELECT 'huesped', count(*) FROM huesped UNION ALL "
                            "SELECT 'reservacion', count(*) FROM reservacion UNION ALL "
                            "SELECT 'pago', count(*) FROM pago"], env)
        for fila in conteo_pg.split():
            tabla, n = fila.split("|")
            print(f"  {tabla:<18}{n}")
        print("PostgreSQL restaurado.")
    else:
        print("  (no se restauró: pasa --pg-destino <uri> para restaurar en una base de prueba)")
    print(f"Listo: respaldo {sello} verificado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
