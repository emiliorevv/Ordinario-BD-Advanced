"""Comprueba que los datos de MongoDB son coherentes con PostgreSQL.

    .venv/bin/python db/nosql/tests/04_coherencia_pg.py

Revisa que toda referencia *_id de Mongo exista en PostgreSQL y que se cumplan
las reglas que cruzan las dos bases (p. ej. regla 6: solo se reseñan
reservaciones 'finalizada'). Solo lee; no modifica ninguna base.
Usa PG_LECTURA_URI, MONGO_ADMIN_URI y MONGO_DB de .env.
"""

import os
import sys
from collections import defaultdict
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(Path(__file__).resolve().parents[3] / ".env")
fallas = 0


def revisar(condicion: bool, texto: str) -> None:
    global fallas
    print(f"  {'ok  ' if condicion else 'FALLA'} {texto}")
    fallas += not condicion


with psycopg.connect(os.environ["PG_LECTURA_URI"]) as conn:
    huespedes = {r[0] for r in conn.execute("SELECT id FROM huesped")}
    habitaciones = dict(conn.execute("SELECT id, tipo_id FROM habitacion").fetchall())
    reservaciones = {r[0]: r[1:] for r in conn.execute(
        "SELECT id, huesped_id, habitacion_id, estado::text FROM reservacion")}
    pagos = {r[0] for r in conn.execute("SELECT id FROM pago")}
    usuarios_bd = {r[0] for r in conn.execute("SELECT usuario_bd FROM empleado WHERE usuario_bd IS NOT NULL")}

hotel = MongoClient(os.environ["MONGO_ADMIN_URI"])[os.environ.get("MONGO_DB", "hotel")]
resenas = list(hotel.resenas.find())
perfiles = list(hotel.perfiles_huesped.find())
stats = list(hotel.stats_habitacion.find())
eventos = list(hotel.bitacora.find({"detalle": "datos_prueba"}))

print(f"Mongo '{hotel.name}': {len(perfiles)} perfiles, {len(resenas)} reseñas, "
      f"{len(stats)} stats, {len(eventos)} eventos")

print("perfiles_huesped")
revisar({p["huesped_id"] for p in perfiles} == huespedes, "hay exactamente un perfil por huésped de PG")

print("resenas")
revisar(all(r["reservacion_id"] in reservaciones for r in resenas), "toda reseña apunta a una reservación que existe")
revisar(all(reservaciones[r["reservacion_id"]][2] == "finalizada" for r in resenas),
        "solo se reseñan reservaciones 'finalizada' (regla 6)")
revisar(all(reservaciones[r["reservacion_id"]][:2] == (r["huesped_id"], r["habitacion_id"]) for r in resenas),
        "huésped y habitación de la reseña coinciden con la reservación")
revisar(all(habitaciones[r["habitacion_id"]] == r["tipo_habitacion_id"] for r in resenas),
        "tipo_habitacion_id coincide con el tipo de la habitación en PG")

print("stats_habitacion")
esperado = defaultdict(lambda: [0, 0])
for r in resenas:
    esperado[r["habitacion_id"]][0] += 1
    esperado[r["habitacion_id"]][1] += r["calificacion"]
revisar({s["habitacion_id"]: [s["total"], s["suma"]] for s in stats} == dict(esperado),
        "total y suma coinciden con las reseñas")

print("bitacora")
existe = {
    "huesped": huespedes, "perfil_huesped": huespedes, "reservacion": set(reservaciones),
    "pago": pagos, "resena": set(reservaciones),
}
revisar(all(e["entidad_id"] in existe.get(e["entidad"], {e["entidad_id"]}) for e in eventos),
        "todo entidad_id existe en PG")
revisar(all(e["usuario"] in usuarios_bd for e in eventos), "todo usuario es un empleado.usuario_bd real")
check_ins = {e["entidad_id"] for e in eventos if e["accion"] == "check_in"}
revisar(check_ins == {i for i, (_, _, est) in reservaciones.items() if est in ("en_curso", "finalizada")},
        "hay check-in justo para las reservaciones en curso o finalizadas")

print("\nTodo coherente con PostgreSQL" if fallas == 0 else f"\n{fallas} revisión(es) fallaron")
sys.exit(1 if fallas else 0)
