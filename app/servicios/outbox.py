"""Reintento del outbox (pendientes_mongo), sección 3.4 del plan.

Cuando una escritura en MongoDB falla DESPUÉS del COMMIT en PostgreSQL, la app la
guarda en pendientes_mongo. Aquí se reintenta:

  1. En PostgreSQL (rol gerente: SELECT/UPDATE sobre pendientes_mongo) se toma el
     pendiente con SELECT ... FOR UPDATE SKIP LOCKED: si dos gerentes (o el cron y un
     gerente) reintentan a la vez, cada fila la procesa solo uno.
  2. Se escribe en MongoDB con el usuario de servicio app_user.
  3. Se marca 'enviado' (procesado_en = now()) o se suma el intento y se guarda el error;
     después de MAX_INTENTOS queda 'fallido' para revisarlo a mano.

Idempotencia: si Mongo guardó pero el COMMIT de PG falló, el siguiente intento no debe
duplicar. Los eventos de bitácora llevan un _id determinístico derivado del id del
pendiente, y perfiles_huesped tiene índice único por huesped_id: un duplicado (11000)
significa "ya estaba escrito" y se marca como enviado.
"""
import hashlib
import logging
from datetime import datetime

from bson import ObjectId
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import config, db_mongo, db_postgres, resultado

log = logging.getLogger(__name__)

MAX_INTENTOS = 5
CAMPOS_FECHA = {"timestamp", "actualizado", "fecha"}   # el payload JSON las guarda en ISO 8601


def _restaurar_fechas(valor, clave: str | None = None):
    if isinstance(valor, dict):
        return {k: _restaurar_fechas(v, k) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_restaurar_fechas(v, clave) for v in valor]
    if clave in CAMPOS_FECHA and isinstance(valor, str):
        try:
            return datetime.fromisoformat(valor)
        except ValueError:
            return valor
    return valor


def _id_determinista(pendiente_id: int) -> ObjectId:
    return ObjectId(hashlib.sha256(f"outbox-{pendiente_id}".encode()).digest()[:12])


def _escribir_en_mongo(p: dict) -> str:
    """Aplica el pendiente en Mongo con app_user. Devuelve una descripción del resultado."""
    db = db_mongo.db(config.MONGO_USUARIO_SERVICIO)
    doc = _restaurar_fechas(p["payload"])
    col, op = p["coleccion_destino"], p["operacion"]
    if op != "insert":
        raise ValueError(f"Operación '{op}' no soportada por el reintento automático.")
    if col == "bitacora":
        doc["_id"] = _id_determinista(p["id"])
    try:
        res = db[col].insert_one(doc)
        return f"{col}.insertOne → _id {res.inserted_id}"
    except DuplicateKeyError:
        return f"{col}: ya existía (se había escrito antes); se marca como enviado"


def listar(rol: str, incluir_enviados: bool = False) -> list[dict]:
    return db_postgres.consultar(rol, """
        SELECT id, coleccion_destino, operacion, payload, estado::text AS estado, intentos,
               ultimo_error, creado_en, procesado_en
          FROM pendientes_mongo
         WHERE %s OR estado <> 'enviado'
         ORDER BY creado_en DESC LIMIT 200""", (incluir_enviados,))


def resumen(rol: str) -> dict:
    return {f["estado"]: f["n"] for f in db_postgres.consultar(
        rol, "SELECT estado::text AS estado, count(*) AS n FROM pendientes_mongo GROUP BY 1")}


def procesar_uno(conn, pendiente_id: int | None = None, vistos: list[int] | None = None) -> dict | None:
    """Toma UN pendiente con FOR UPDATE SKIP LOCKED y lo aplica. Corre dentro de la
    transacción de `conn` (el que llama hace COMMIT). None si no hay nada que hacer."""
    p = conn.execute("""
        SELECT id, coleccion_destino, operacion, payload, intentos
          FROM pendientes_mongo
         WHERE estado <> 'enviado' AND (%(id)s::bigint IS NULL OR id = %(id)s)
           AND (%(id)s::bigint IS NOT NULL OR estado = 'pendiente')
           AND NOT (id = ANY(%(vistos)s::bigint[]))
         ORDER BY creado_en
         LIMIT 1
         FOR UPDATE SKIP LOCKED""", {"id": pendiente_id, "vistos": vistos or []}).fetchone()
    if not p:
        return None
    try:
        detalle = _escribir_en_mongo(p)
    except (PyMongoError, ValueError) as e:
        intentos = p["intentos"] + 1
        estado = "fallido" if intentos >= MAX_INTENTOS else "pendiente"
        conn.execute("""UPDATE pendientes_mongo SET intentos = %s, ultimo_error = %s,
                               estado = %s WHERE id = %s""",
                     (intentos, str(e)[:1000], estado, p["id"]))
        return {"id": p["id"], "ok": False, "estado": estado, "detalle": str(e)[:300]}
    conn.execute("""UPDATE pendientes_mongo SET estado = 'enviado', procesado_en = now(),
                           intentos = intentos + 1, ultimo_error = NULL WHERE id = %s""",
                 (p["id"],))
    return {"id": p["id"], "ok": True, "estado": "enviado", "detalle": detalle}


def procesar(rol: str, pendiente_id: int | None = None, limite: int = 50) -> list[dict]:
    """Reintenta uno (pendiente_id) o hasta `limite` pendientes, cada uno en su transacción."""
    resultados: list[dict] = []
    vistos: list[int] = []   # cada fila se intenta una sola vez por corrida
    for _ in range(1 if pendiente_id else limite):
        r = db_postgres.transaccion(rol, lambda conn: procesar_uno(conn, pendiente_id, vistos))
        if r is None:
            break
        vistos.append(r["id"])
        resultado.anotar("MongoDB", r["ok"], f"pendiente #{r['id']} → {r['detalle'][:140]}")
        resultado.anotar("PostgreSQL", True, f"UPDATE pendientes_mongo #{r['id']} → '{r['estado']}' (COMMIT)")
        log.info("outbox #%s → %s", r["id"], r["detalle"])
        resultados.append(r)
    return resultados
