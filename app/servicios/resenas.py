"""Reseñas: en MongoDB, con referencias a PostgreSQL.

Regla de negocio 6: solo reseña un huésped con una reservación 'finalizada'.
Mongo no puede consultar PostgreSQL, así que la app lo valida ANTES de escribir:
lee la reservación en PG y toma de ahí huesped_id, habitacion_id y tipo (nunca del
formulario). El índice único reservacion_unica impide dos reseñas de la misma estancia.

Transacción multi-documento (sección 3.2 del plan): la reseña y el acumulado de
stats_habitacion se escriben juntos con session.with_transaction(); si algo falla,
no queda ni la reseña ni el +1 en el promedio. with_transaction reintenta sola los
errores transitorios (TransientTransactionError / UnknownTransactionCommitResult).
"""
from datetime import datetime, timezone

from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from app import db_mongo, db_postgres, resultado
from app.errores import ErrorNegocio
from app.servicios import bitacora


def _mongo(fn):
    try:
        return fn()
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
def habitaciones(rol: str) -> list[dict]:
    return db_postgres.consultar(rol, """
        SELECT h.id, h.numero, t.id AS tipo_id, t.nombre AS tipo
          FROM habitacion h JOIN tipo_habitacion t ON t.id = h.tipo_id
         ORDER BY h.numero""")


def stats(rol: str, habitacion_ids: list[int] | None = None) -> dict[int, dict]:
    """{habitacion_id: {total, suma, promedio}} desde stats_habitacion."""
    filtro = {"habitacion_id": {"$in": habitacion_ids}} if habitacion_ids else {}
    docs = _mongo(lambda: list(db_mongo.db(rol).stats_habitacion.find(filtro, {"_id": 0})))
    return {d["habitacion_id"]: {**d, "promedio": d["suma"] / d["total"] if d["total"] else None}
            for d in docs}


def listar(rol: str, habitacion_id: int | None = None, limite: int = 50) -> list[dict]:
    """Reseñas más recientes (usa el índice habitacion_fecha), con nombres desde PG."""
    filtro = {"habitacion_id": habitacion_id} if habitacion_id else {}
    docs = _mongo(lambda: list(db_mongo.db(rol).resenas.find(filtro)
                               .sort("fecha", DESCENDING).limit(limite)))
    if not docs:
        return []
    nombres = {f["id"]: f for f in db_postgres.consultar(rol, """
        SELECT hu.id, hu.nombre || ' ' || hu.apellido AS nombre FROM huesped hu
         WHERE hu.id = ANY(%s)""", ([d["huesped_id"] for d in docs],))}
    numeros = {f["id"]: f["numero"] for f in db_postgres.consultar(
        rol, "SELECT id, numero FROM habitacion WHERE id = ANY(%s)",
        ([d["habitacion_id"] for d in docs],))}
    for d in docs:
        d["huesped"] = nombres.get(d["huesped_id"], {}).get("nombre", f'#{d["huesped_id"]}')
        d["habitacion"] = numeros.get(d["habitacion_id"], d["habitacion_id"])
    return docs


def pendientes(rol: str, limite: int = 50) -> list[dict]:
    """Estancias finalizadas que todavía no tienen reseña (candidatas a reseñar)."""
    finalizadas = db_postgres.consultar(rol, """
        SELECT r.id, r.check_in, r.check_out, h.numero AS habitacion,
               hu.nombre || ' ' || hu.apellido AS huesped
          FROM reservacion r
          JOIN habitacion h ON h.id = r.habitacion_id
          JOIN huesped hu   ON hu.id = r.huesped_id
         WHERE r.estado = 'finalizada'
         ORDER BY r.check_out DESC""")
    con_resena = set(_mongo(lambda: db_mongo.db(rol).resenas.distinct(
        "reservacion_id", {"reservacion_id": {"$in": [f["id"] for f in finalizadas]}})))
    return [f for f in finalizadas if f["id"] not in con_resena][:limite]


def reservacion_para_resenar(rol: str, reservacion_id: int) -> dict:
    """Valida la regla 6 contra PostgreSQL y que no tenga reseña. Devuelve los datos de PG."""
    filas = db_postgres.consultar(rol, """
        SELECT r.id, r.estado::text AS estado, r.huesped_id, r.habitacion_id, r.check_in,
               r.check_out, h.numero AS habitacion, h.tipo_id, t.nombre AS tipo,
               hu.nombre || ' ' || hu.apellido AS huesped
          FROM reservacion r
          JOIN habitacion h      ON h.id = r.habitacion_id
          JOIN tipo_habitacion t ON t.id = h.tipo_id
          JOIN huesped hu        ON hu.id = r.huesped_id
         WHERE r.id = %s""", (reservacion_id,))
    if not filas:
        raise ErrorNegocio(f"No existe la reservación #{reservacion_id}.")
    r = filas[0]
    if r["estado"] != "finalizada":
        raise ErrorNegocio(f"Solo se puede reseñar una estancia finalizada; la #{reservacion_id} "
                           f"está '{r['estado']}' (regla de negocio 6).")
    if _mongo(lambda: db_mongo.db(rol).resenas.find_one({"reservacion_id": reservacion_id}, {"_id": 1})):
        raise ErrorNegocio(f"La reservación #{reservacion_id} ya tiene reseña.")
    return r


# ---------------------------------------------------------------------------
# Escritura (transacción de Mongo)
# ---------------------------------------------------------------------------
def crear(sesion: dict, reservacion_id: int, calificacion: int, comentario: str | None,
          fotos: list[str]) -> str:
    if not 1 <= calificacion <= 5:
        raise ErrorNegocio("La calificación debe ser de 1 a 5 estrellas.")
    fotos = [f.strip() for f in fotos if f.strip()]
    if len(fotos) > 10:
        raise ErrorNegocio("Máximo 10 fotos por reseña.")
    if any(not f.startswith(("http://", "https://")) for f in fotos):
        raise ErrorNegocio("Cada foto debe ser una URL que empiece con http:// o https://.")
    comentario = (comentario or "").strip()[:2000] or None

    rol = sesion["rol"]
    r = reservacion_para_resenar(rol, reservacion_id)   # regla 6, datos tomados de PG
    ahora = datetime.now(timezone.utc)
    resena = {"reservacion_id": r["id"], "huesped_id": r["huesped_id"],
              "habitacion_id": r["habitacion_id"], "tipo_habitacion_id": r["tipo_id"],
              "calificacion": calificacion, "fecha": ahora}
    if comentario:
        resena["comentario"] = comentario
    if fotos:
        resena["fotos"] = fotos

    db = db_mongo.db(rol)

    def txn(session):
        res = db.resenas.insert_one(dict(resena), session=session)
        db.stats_habitacion.update_one(
            {"habitacion_id": r["habitacion_id"]},
            {"$inc": {"total": 1, "suma": calificacion},
             "$set": {"tipo_habitacion_id": r["tipo_id"], "actualizado": ahora}},
            upsert=True, session=session)
        return res.inserted_id

    try:
        with db.client.start_session() as s:
            resena_id = s.with_transaction(
                txn, read_concern=ReadConcern("majority"),
                write_concern=WriteConcern("majority"))
    except DuplicateKeyError as e:   # otra persona la reseñó en el mismo instante
        raise ErrorNegocio(f"La reservación #{reservacion_id} ya tiene reseña.") from e
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e

    resultado.anotar("MongoDB", True, f"transacción: resenas.insertOne ({calificacion}★) + "
                                      f"stats_habitacion.updateOne($inc) → commitTransaction")
    bitacora.registrar(sesion, "crear", "resena", resena_id, despues=resena, origen="mongo",
                       detalle=f"Reservación #{reservacion_id}, habitación {r['habitacion']}")
    return str(resena_id)
