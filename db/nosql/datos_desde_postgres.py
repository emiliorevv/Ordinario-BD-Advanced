"""Datos de prueba de MongoDB generados a partir de lo que hay en PostgreSQL.

    .venv/bin/python db/nosql/datos_desde_postgres.py

Lee de PostgreSQL (solo SELECT) los huéspedes, habitaciones, empleados,
reservaciones y pagos que dejó db/sql/06_datos_prueba.sql, y genera:

- perfiles_huesped: uno por huésped
- resenas:          solo de reservaciones 'finalizada' (regla 6); ~2 de cada 3 reseñan
- stats_habitacion: acumulados coherentes con las reseñas
- bitacora:         la historia de cada huésped, reservación y pago, con el
                    usuario_bd real del empleado que la atendió

Como todo sale de PostgreSQL, las referencias siempre existen aunque cambie el
SQL o la fecha en que se corrió (06_datos_prueba.sql usa CURRENT_DATE).
Se puede volver a correr: primero borra lo que este script generó antes.
Es determinista: con los mismos datos en PG genera los mismos documentos.

Variables de .env:
    PG_LECTURA_URI   conexión de solo lectura a PostgreSQL (p. ej. app_auditoria en Supabase)
    MONGO_ADMIN_URI  conexión de administración a Atlas
    MONGO_DB         base de Mongo (por defecto "hotel")
"""

from __future__ import annotations

import os
import random
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from pymongo import MongoClient
from pymongo.write_concern import WriteConcern

RAIZ = Path(__file__).resolve().parents[2]
MARCA = "datos_prueba"
SEMILLA = 20261129

# Calificación base por nombre de tipo: las habitaciones más caras salen mejor evaluadas.
BASE_CALIFICACION = {
    "Sencilla": 3.3, "Doble": 3.7, "Doble Deluxe": 4.0,
    "Suite Junior": 4.2, "Suite": 4.5, "Penthouse": 4.7,
}
COMENTARIOS = {
    5: ["Excelente servicio, volveríamos sin duda", "Habitación impecable y personal muy amable"],
    4: ["Muy buena estancia, el desayuno podría mejorar", "Cómoda y limpia, buena ubicación"],
    3: ["Correcta, aunque algo ruidosa por la noche", "Cumple, pero el aire acondicionado fallaba"],
    2: ["La limpieza dejó que desear", "Tardaron mucho en el check-in"],
    1: ["Mala experiencia, no la recomiendo"],
}
NOTAS = [
    "Prefiere check-in temprano", "Viaja por negocios", "Celebra aniversario",
    "Solicita factura a nombre de empresa", "Llega en vuelo nocturno", "Viaja con mascota pequeña",
]
ALERGIAS = ["nuez", "lactosa", "gluten", "mariscos", "plumas", "latex"]


def a_datetime(valor: date | datetime | None, hora: int = 12) -> datetime | None:
    """BSON no tiene tipo 'date' sin hora: convierte DATE de PG a datetime UTC."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.astimezone(timezone.utc) if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    return datetime.combine(valor, time(hora), tzinfo=timezone.utc)


def leer_postgres(uri: str) -> dict:
    consultas = {
        "tipos": "SELECT id, nombre FROM tipo_habitacion ORDER BY id",
        "habitaciones": "SELECT id, tipo_id FROM habitacion ORDER BY id",
        "huespedes": "SELECT id, registrado_en FROM huesped ORDER BY id",
        "empleados": "SELECT id, usuario_bd, puesto::text AS puesto FROM empleado ORDER BY id",
        "reservaciones": """
            SELECT id, huesped_id, habitacion_id, empleado_id, check_in, check_out,
                   estado::text AS estado, check_in_real, check_out_real
              FROM reservacion ORDER BY id""",
        "pagos": """
            SELECT id, reservacion_id, monto, metodo::text AS metodo,
                   estado::text AS estado, pagado_en
              FROM pago ORDER BY id""",
    }
    with psycopg.connect(uri, row_factory=dict_row) as conn:
        # Una sola foto consistente de todas las tablas.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        datos = {k: conn.execute(q).fetchall() for k, q in consultas.items()}
        datos["usuario_pg"] = conn.execute("SELECT current_user AS u").fetchone()["u"]
        datos["host_pg"] = conn.info.host
    return datos


def generar(pg: dict) -> dict[str, list[dict]]:
    tipo_nombre = {t["id"]: t["nombre"] for t in pg["tipos"]}
    tipo_de_hab = {h["id"]: h["tipo_id"] for h in pg["habitaciones"]}
    empleado = {e["id"]: e for e in pg["empleados"]}
    rol_de = {"recepcionista": "recepcionista", "gerente": "gerente", "auditor": "auditor"}
    recepcion = next((e for e in pg["empleados"] if e["puesto"] == "recepcionista"), None)
    usuario_recepcion = (recepcion or {}).get("usuario_bd") or "sistema"

    # ---------- perfiles_huesped ----------
    perfiles = []
    for h in pg["huespedes"]:
        r = random.Random(SEMILLA + h["id"])  # cada perfil depende solo de su id
        preferencias = {
            "tipo_cama": r.choice(["individual", "matrimonial", "queen", "king"]),
            "piso": r.choice(["bajo", "medio", "alto"]),
            "almohada": r.choice(["suave", "firme", "hipoalergenica"]),
            "idioma": r.choice(["es", "es", "es", "en", "en", "fr", "de"]),
            "fumador": r.random() < 0.1,
        }
        # Estructura variable: estas claves solo existen en algunos perfiles.
        if r.random() < 0.4:
            preferencias["temperatura_c"] = r.randint(19, 24)
        if r.random() < 0.25:
            preferencias["vista"] = r.choice(["mar", "ciudad", "jardin"])
        if r.random() < 0.15:
            preferencias["dieta"] = r.choice(["vegetariana", "vegana", "kosher"])
        alta = a_datetime(h["registrado_en"])
        notas = (
            [{"texto": r.choice(NOTAS), "autor": usuario_recepcion, "fecha": alta + timedelta(minutes=5)}]
            if r.random() < 0.5 else []
        )
        perfiles.append({
            "huesped_id": h["id"],
            "preferencias": preferencias,
            "alergias": sorted({a for a in ALERGIAS if r.random() < 0.12}),
            "notas": notas,
            "version": len(notas),
            "actualizado": alta + timedelta(minutes=5),
        })

    # ---------- resenas (solo finalizadas) ----------
    resenas = []
    for res in pg["reservaciones"]:
        if res["estado"] != "finalizada":
            continue
        r = random.Random(SEMILLA * 7 + res["id"])
        if r.random() >= 0.67:  # no todos los huéspedes reseñan
            continue
        tipo = tipo_de_hab[res["habitacion_id"]]
        base = BASE_CALIFICACION.get(tipo_nombre[tipo], 3.8)
        calificacion = max(1, min(5, round(base + (r.random() - 0.5) * 2.4)))
        salida = a_datetime(res["check_out_real"]) or a_datetime(res["check_out"])
        resena = {
            "reservacion_id": res["id"],
            "huesped_id": res["huesped_id"],
            "habitacion_id": res["habitacion_id"],
            "tipo_habitacion_id": tipo,
            "calificacion": calificacion,
            "fecha": salida + timedelta(days=1),
        }
        if r.random() < 0.85:
            resena["comentario"] = r.choice(COMENTARIOS[calificacion])
        if r.random() < 0.2:
            resena["fotos"] = [f"https://fotos.hotel-bda.example/resena-{res['id']}-1.jpg"]
        resenas.append(resena)

    # ---------- stats_habitacion ----------
    stats: dict[int, dict] = {}
    for x in resenas:
        s = stats.setdefault(x["habitacion_id"], {
            "habitacion_id": x["habitacion_id"], "tipo_habitacion_id": x["tipo_habitacion_id"],
            "total": 0, "suma": 0, "actualizado": x["fecha"],
        })
        s["total"] += 1
        s["suma"] += x["calificacion"]
        s["actualizado"] = max(s["actualizado"], x["fecha"])

    # ---------- bitacora ----------
    eventos = []

    def evento(emp: dict | None, accion, entidad, entidad_id, antes, despues, origen, ts):
        eventos.append({
            "usuario": (emp or {}).get("usuario_bd") or usuario_recepcion,
            "rol": rol_de.get(emp["puesto"], "sistema") if emp else "recepcionista",
            "accion": accion, "entidad": entidad, "entidad_id": entidad_id,
            "antes": antes, "despues": despues, "origen": origen,
            "detalle": MARCA, "timestamp": ts,
        })

    for h in pg["huespedes"]:
        alta = a_datetime(h["registrado_en"])
        evento(recepcion, "crear", "huesped", h["id"], None, {"id": h["id"]}, "postgres", alta)
        evento(recepcion, "crear", "perfil_huesped", h["id"], None,
               {"huesped_id": h["id"], "version": 0}, "mongo", alta + timedelta(minutes=1))

    pagos_por_res = defaultdict(list)
    for p in pg["pagos"]:
        pagos_por_res[p["reservacion_id"]].append(p)

    for res in pg["reservaciones"]:
        emp = empleado.get(res["empleado_id"])
        pagos = pagos_por_res[res["id"]]
        # La reservación se crea junto con su pago inicial (reservar() es una sola transacción).
        creada = a_datetime(pagos[0]["pagado_en"]) if pagos else a_datetime(res["check_in"]) - timedelta(days=7)
        inicial = "confirmada" if pagos else "pendiente"
        evento(emp, "crear", "reservacion", res["id"], None,
               {"estado": inicial, "habitacion_id": res["habitacion_id"],
                "check_in": res["check_in"].isoformat(), "check_out": res["check_out"].isoformat()},
               "postgres", creada)
        for p in pagos:
            evento(emp, "pago", "pago", p["id"], None,
                   {"reservacion_id": res["id"], "monto": float(p["monto"]), "metodo": p["metodo"], "estado": p["estado"]},
                   "postgres", a_datetime(p["pagado_en"]) + timedelta(seconds=1))
        if res["check_in_real"]:
            evento(emp, "check_in", "reservacion", res["id"], {"estado": "confirmada"}, {"estado": "en_curso"},
                   "postgres", a_datetime(res["check_in_real"]))
        if res["check_out_real"]:
            evento(emp, "check_out", "reservacion", res["id"], {"estado": "en_curso"}, {"estado": "finalizada"},
                   "postgres", a_datetime(res["check_out_real"]))
        if res["estado"] == "cancelada":
            gerente = next((e for e in pg["empleados"] if e["puesto"] == "gerente"), emp)
            evento(gerente, "cancelar", "reservacion", res["id"], {"estado": "confirmada"}, {"estado": "cancelada"},
                   "postgres", creada + timedelta(days=1))

    emp_de_reservacion = {r["id"]: empleado.get(r["empleado_id"]) for r in pg["reservaciones"]}
    for x in resenas:
        evento(emp_de_reservacion.get(x["reservacion_id"]), "crear", "resena", x["reservacion_id"], None,
               {"calificacion": x["calificacion"]}, "mongo", x["fecha"])

    eventos.sort(key=lambda e: e["timestamp"])
    return {
        "perfiles_huesped": perfiles,
        "resenas": resenas,
        "stats_habitacion": list(stats.values()),
        "bitacora": eventos,
    }


def escribir_mongo(uri: str, nombre_db: str, pg: dict, docs: dict[str, list[dict]]) -> None:
    cliente = MongoClient(uri, appname="hotel-bda-datos")
    hotel = cliente.get_database(nombre_db, write_concern=WriteConcern("majority"))

    # Borra solo lo que corresponde a filas de PostgreSQL (o a una corrida anterior).
    ids_huesped = [h["id"] for h in pg["huespedes"]]
    ids_res = [r["id"] for r in pg["reservaciones"]]
    ids_hab = [h["id"] for h in pg["habitaciones"]]
    hotel.perfiles_huesped.delete_many({"huesped_id": {"$in": ids_huesped}})
    hotel.resenas.delete_many({"reservacion_id": {"$in": ids_res}})
    hotel.stats_habitacion.delete_many({"habitacion_id": {"$in": ids_hab}})
    hotel.bitacora.delete_many({"detalle": MARCA})

    for coleccion, lista in docs.items():
        if lista:
            hotel[coleccion].insert_many(lista, ordered=False)
    cliente.close()


def main() -> int:
    load_dotenv(RAIZ / ".env")
    pg_uri = os.environ.get("PG_LECTURA_URI")
    mongo_uri = os.environ.get("MONGO_ADMIN_URI")
    if not pg_uri or not mongo_uri:
        print("Faltan PG_LECTURA_URI y/o MONGO_ADMIN_URI en .env", file=sys.stderr)
        return 1
    nombre_db = os.environ.get("MONGO_DB", "hotel")

    pg = leer_postgres(pg_uri)
    print(f"PostgreSQL {pg['host_pg']} como {pg['usuario_pg']}: "
          f"{len(pg['tipos'])} tipos, {len(pg['habitaciones'])} habitaciones, {len(pg['huespedes'])} huéspedes, "
          f"{len(pg['empleados'])} empleados, {len(pg['reservaciones'])} reservaciones, {len(pg['pagos'])} pagos")
    if not pg["reservaciones"]:
        print("PostgreSQL no tiene reservaciones: corre primero db/sql/06_datos_prueba.sql", file=sys.stderr)
        return 1

    docs = generar(pg)
    escribir_mongo(mongo_uri, nombre_db, pg, docs)

    finalizadas = sum(r["estado"] == "finalizada" for r in pg["reservaciones"])
    print(f"MongoDB '{nombre_db}':")
    print(f"  perfiles_huesped  {len(docs['perfiles_huesped'])}")
    print(f"  resenas           {len(docs['resenas'])}  (de {finalizadas} reservaciones finalizadas)")
    print(f"  stats_habitacion  {len(docs['stats_habitacion'])}")
    print(f"  bitacora          {len(docs['bitacora'])}")

    tipo_nombre = {t["id"]: t["nombre"] for t in pg["tipos"]}
    por_tipo = defaultdict(list)
    for x in docs["resenas"]:
        por_tipo[x["tipo_habitacion_id"]].append(x["calificacion"])
    print("Calificación promedio por tipo de habitación:")
    for tipo, califs in sorted(por_tipo.items()):
        print(f"  {tipo_nombre[tipo]:<13} {sum(califs) / len(califs):.2f}  ({len(califs)} reseñas)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
