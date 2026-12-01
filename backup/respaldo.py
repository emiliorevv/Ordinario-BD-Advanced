"""Respaldo remoto de las dos bases del hotel en Google Drive.

    .venv/bin/python backup/respaldo.py

En una sola corrida:
  1. Respalda PostgreSQL (Supabase) con db/backup/respaldo_pg.sh (pg_dump -Fc, verificado).
  2. Respalda MongoDB (Atlas) con db/nosql/respaldo_mongo.sh (mongodump --gzip --archive).
  3. Escribe manifiesto.json con el tamaño y el SHA-256 de cada archivo.
  4. Sube la carpeta a Google Drive con rclone y comprueba que llegó completa.
  5. Borra los respaldos de más de DIAS_RETENCION días, en Drive y en local.
  6. Deja todo en backup/out/respaldo.log.

Termina con código 1 si cualquier paso falla, para que cron lo detecte.
Variables de .env:
  PSQL_STRING_URI   conexión de administración de PostgreSQL (postgres.<ref> por el pooler)
  MONGO_ADMIN_URI   conexión de administración de Atlas
  RCLONE_DESTINO    destino en rclone (por defecto "gdrive_hotel:Respaldos Hotel BDA")
  DIAS_RETENCION    días que se conservan los respaldos (por defecto 7)
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[1]
SALIDA = RAIZ / "backup" / "out"
BITACORA = SALIDA / "respaldo.log"
FORMATO_SELLO = "%Y%m%d_%H%M%S"

load_dotenv(RAIZ / ".env")
DESTINO = os.getenv("RCLONE_DESTINO", "gdrive_hotel:Respaldos Hotel BDA")
DIAS = int(os.getenv("DIAS_RETENCION", "7"))
EXTENSIONES_PG: list[str] = []


def registrar(texto: str) -> None:
    linea = f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}"
    print(linea, flush=True)
    SALIDA.mkdir(parents=True, exist_ok=True)
    with BITACORA.open("a") as f:
        f.write(linea + "\n")


def correr(cmd: list[str], env: dict | None = None) -> str:
    """Corre un comando; si falla, lanza con su salida de error."""
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} terminó con {r.returncode}: {r.stderr.strip()[-800:]}")
    return r.stdout


def entorno_pg() -> dict:
    """Convierte PSQL_STRING_URI en variables PG* para que la contraseña no
    aparezca en la línea de comandos (ps)."""
    uri = os.getenv("PSQL_STRING_URI")
    if not uri:
        raise RuntimeError("falta PSQL_STRING_URI en .env (conexión de administración de Supabase)")
    u = urlsplit(uri)
    env = dict(os.environ)
    env.update({
        "PGHOST": u.hostname or "localhost",
        "PGPORT": str(u.port or 5432),
        "PGUSER": unquote(u.username or "postgres"),
        "PGPASSWORD": unquote(u.password or ""),
        "PGDATABASE": (u.path or "/postgres").lstrip("/") or "postgres",
        "PGSSLMODE": parse_qs(u.query).get("sslmode", ["require"])[0],
    })
    # pg_dump debe ser igual o más nuevo que el servidor (Supabase usa 17).
    for bin_pg in (os.getenv("PG_BIN"), "/opt/homebrew/opt/libpq/bin", "/usr/local/opt/libpq/bin"):
        if bin_pg and Path(bin_pg, "pg_dump").exists():
            env["PATH"] = f"{bin_pg}:{env['PATH']}"
            break
    return env


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def respaldar(carpeta: Path) -> list[Path]:
    env = entorno_pg()
    env["DIR_RESPALDOS"] = str(carpeta)
    env["DIAS_RETENCION"] = "100000"   # la retención la lleva este script
    # Solo el esquema del hotel: auth, storage, etc. son internos de Supabase.
    env.setdefault("PG_ESQUEMAS", os.getenv("PG_ESQUEMAS", "public"))
    version = correr(["pg_dump", "--version"], env).strip()
    registrar(f"PostgreSQL: {env['PGUSER']}@{env['PGHOST']} ({version})")
    dump_pg = Path(correr([str(RAIZ / "db/backup/respaldo_pg.sh")], env).strip().splitlines()[-1])
    registrar(f"PostgreSQL OK -> {dump_pg.name}")
    # pg_dump --schema no incluye las extensiones (btree_gist para el EXCLUDE de
    # reservacion, pg_trgm para la búsqueda de huéspedes). Se anotan en el
    # manifiesto para que restaurar.py las cree antes de pg_restore.
    global EXTENSIONES_PG
    EXTENSIONES_PG = correr(["psql", "-Atc",
                             "SELECT e.extname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
                             f"WHERE n.nspname = ANY(string_to_array('{env['PG_ESQUEMAS']}', ' ')) ORDER BY 1"],
                            env).split()
    registrar(f"PostgreSQL extensiones: {', '.join(EXTENSIONES_PG) or 'ninguna'}")

    dump_mongo = carpeta / f"mongo_{os.getenv('MONGO_DB', 'hotel')}_{carpeta.name}.archive.gz"
    correr([str(RAIZ / "db/nosql/respaldo_mongo.sh"), str(dump_mongo)])
    registrar(f"MongoDB OK -> {dump_mongo.name}")

    # El log de respaldo_pg.sh queda dentro de la carpeta; no hace falta subirlo.
    (carpeta / "respaldo.log").unlink(missing_ok=True)
    return sorted(p for p in carpeta.iterdir() if p.is_file())


def escribir_manifiesto(carpeta: Path, archivos: list[Path]) -> None:
    manifiesto = {
        "sello": carpeta.name,
        "creado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "extensiones_pg": EXTENSIONES_PG,
        "archivos": {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in archivos},
    }
    (carpeta / "manifiesto.json").write_text(json.dumps(manifiesto, indent=2))


def subir(carpeta: Path) -> None:
    remoto = f"{DESTINO}/{carpeta.name}"
    correr(["rclone", "copy", str(carpeta), remoto])
    # --one-way: todo lo local debe estar en Drive con el mismo tamaño y hash.
    correr(["rclone", "check", "--one-way", str(carpeta), remoto])
    registrar(f"Drive OK -> {remoto}")


def limpiar_viejos() -> None:
    limite = datetime.now() - timedelta(days=DIAS)

    def es_viejo(nombre: str) -> bool:
        try:
            return datetime.strptime(nombre, FORMATO_SELLO) < limite
        except ValueError:
            return False   # carpetas que no son respaldos: no se tocan

    carpetas = json.loads(correr(["rclone", "lsjson", "--dirs-only", DESTINO]))
    remotos = [c["Name"] for c in carpetas if es_viejo(c["Name"])]
    for nombre in remotos:
        correr(["rclone", "purge", f"{DESTINO}/{nombre}"])
    locales = [p for p in SALIDA.iterdir() if p.is_dir() and es_viejo(p.name)]
    for p in locales:
        shutil.rmtree(p)
    registrar(f"Retención {DIAS} días: {len(remotos)} en Drive y {len(locales)} locales eliminados")


def main() -> int:
    carpeta = SALIDA / datetime.now().strftime(FORMATO_SELLO)
    carpeta.mkdir(parents=True)
    registrar(f"INICIO respaldo {carpeta.name}")
    try:
        archivos = respaldar(carpeta)
        escribir_manifiesto(carpeta, archivos)
        subir(carpeta)
        limpiar_viejos()
    except Exception as e:
        registrar(f"ERROR {e}")
        return 1
    total = sum(p.stat().st_size for p in carpeta.iterdir())
    registrar(f"FIN respaldo correcto ({len(archivos)} archivos, {total / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
