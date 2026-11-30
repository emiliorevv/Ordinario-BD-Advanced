"""Bitácora de auditoría (regla de negocio 7): toda escritura deja un evento en MongoDB.

Consistencia entre las dos bases (sección 3.4 del plan):
  1. Primero se hace COMMIT en PostgreSQL (fuente de verdad).
  2. Después se llama a registrar(...) para escribir el evento en Mongo.
  3. Si Mongo falla, el evento se guarda en la tabla pendientes_mongo de PostgreSQL
     (patrón outbox) y un proceso lo reintenta después.
"""
import json
import logging
from datetime import datetime, timezone
from typing import Any

from psycopg.types.json import Jsonb
from pymongo.errors import PyMongoError

from app import config, db_mongo, db_postgres, resultado
from app.errores import ErrorApp, PermisoDenegado

log = logging.getLogger(__name__)

ACCIONES = {"crear", "actualizar", "eliminar", "cancelar", "check_in", "check_out",
            "pago", "login", "login_fallido"}
ENTIDADES = {"reservacion", "pago", "huesped", "habitacion", "tarifa", "empleado",
             "perfil_huesped", "resena", "sesion"}
# Roles de PG que pueden escribir en pendientes_mongo (db/sql/05_usuarios_roles.sql).
ROLES_CON_OUTBOX = {"recepcionista", "gerente"}


def _evento(usuario: str, rol: str, accion: str, entidad: str, entidad_id: Any,
            antes: dict | None, despues: dict | None, origen: str, detalle: str | None) -> dict:
    assert accion in ACCIONES, accion
    assert entidad in ENTIDADES, entidad
    doc = {
        "usuario": usuario, "rol": rol, "accion": accion, "entidad": entidad,
        "entidad_id": entidad_id, "antes": antes, "despues": despues,
        "origen": origen, "timestamp": datetime.now(timezone.utc),
    }
    if detalle:
        doc["detalle"] = detalle[:1000]
    return db_mongo.a_bson(doc)


def encolar(rol_pg: str, coleccion: str, operacion: str, doc: dict, error: Exception) -> bool:
    """Guarda en pendientes_mongo una escritura de Mongo que falló (patrón outbox).

    El payload es JSON: las fechas van en ISO 8601 y el proceso que reintenta las
    convierte de vuelta ('timestamp', 'actualizado', 'fecha') antes de escribirlas.
    """
    if rol_pg not in ROLES_CON_OUTBOX or not db_postgres.hay_pool(rol_pg):
        return False
    payload = json.loads(json.dumps(doc, default=lambda v: v.isoformat()
                                    if isinstance(v, datetime) else str(v)))
    try:
        db_postgres.transaccion(rol_pg, lambda conn: conn.execute(
            """INSERT INTO pendientes_mongo (coleccion_destino, operacion, payload, ultimo_error)
               VALUES (%s, %s, %s, %s)""",
            (coleccion, operacion, Jsonb(payload), str(error)[:1000])),
            etiqueta=f"INSERT INTO pendientes_mongo ({coleccion}.{operacion}) → queda para reintentar")
        return True
    except ErrorApp as e:
        log.error("Tampoco se pudo guardar en el outbox: %s", e)
        return False


def registrar(sesion: dict, accion: str, entidad: str, entidad_id: Any = None, *,
              antes: dict | None = None, despues: dict | None = None,
              origen: str = "postgres", detalle: str | None = None) -> None:
    """Registra una operación hecha por el empleado de la sesión.

    Nunca lanza excepción: la operación principal ya se confirmó en la base, así que
    un fallo de la bitácora no debe deshacerla ni mostrarse como error al usuario.
    """
    rol = sesion["rol"]
    doc = _evento(sesion["usuario_bd"], rol, accion, entidad, entidad_id,
                  antes, despues, origen, detalle)
    # El auditor no tiene permiso de insertar en la bitácora; sus eventos los escribe app_user.
    rol_mongo = rol if rol in ROLES_CON_OUTBOX else config.MONGO_USUARIO_SERVICIO
    try:
        res = db_mongo.db(rol_mongo).bitacora.insert_one(doc)
        resultado.anotar("MongoDB", True, f"bitacora.insertOne → {accion} {entidad}"
                                          f"{f' #{entidad_id}' if entidad_id is not None else ''}"
                                          f" (_id {res.inserted_id})")
    except (PyMongoError, ErrorApp) as e:
        resultado.anotar("MongoDB", False, f"bitacora.insertOne falló: {str(e)[:120]}")
        log.warning("No se pudo escribir en la bitácora de Mongo: %s", e)
        if not encolar(rol, "bitacora", "insert", doc, e):
            log.error("Evento de bitácora perdido: %s", doc)


def registrar_sistema(usuario: str, rol: str, accion: str, entidad: str = "sesion",
                      entidad_id: Any = None, detalle: str | None = None) -> None:
    """Eventos sin sesión válida (login, login_fallido): los escribe el usuario app_user."""
    # origen "postgres": la contraseña se validó contra PostgreSQL.
    doc = _evento(usuario, rol, accion, entidad, entidad_id, None, None, "postgres", detalle)
    try:
        db_mongo.db(config.MONGO_USUARIO_SERVICIO).bitacora.insert_one(doc)
    except (PyMongoError, ErrorApp) as e:
        log.warning("No se pudo registrar el evento %s en la bitácora: %s", accion, e)


# ---------------------------------------------------------------------------
# Consultas (visor de bitácora). En Mongo solo pueden leerla gerente y auditor:
# si la recepcionista lo intenta, Atlas lo rechaza y la app muestra el 🔒.
# ---------------------------------------------------------------------------
def _id_entidad(valor: str):
    """El id puede ser un entero de PostgreSQL o un ObjectId/str de Mongo."""
    valor = valor.strip()
    if valor.isdigit():
        return int(valor)
    try:
        from bson import ObjectId
        return ObjectId(valor)
    except Exception:   # noqa: BLE001
        return valor


def buscar(rol: str, *, entidad: str | None = None, accion: str | None = None,
           usuario: str | None = None, entidad_id: str | None = None,
           desde: datetime | None = None, hasta: datetime | None = None,
           limite: int = 100) -> list[dict]:
    """Eventos más recientes primero. Los filtros coinciden con los índices
    entidad_historial {entidad, entidad_id, timestamp} y usuario_fecha {usuario, timestamp}."""
    filtro: dict = {}
    if entidad:
        filtro["entidad"] = entidad
    if entidad_id:
        filtro["entidad_id"] = _id_entidad(entidad_id)
    if accion:
        filtro["accion"] = accion
    if usuario:
        filtro["usuario"] = usuario
    if desde or hasta:
        filtro["timestamp"] = {k: v for k, v in (("$gte", desde), ("$lt", hasta)) if v}
    try:
        return list(db_mongo.db(rol).bitacora.find(filtro).sort("timestamp", -1).limit(limite))
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e


def historial(rol: str, entidades: list[str], entidad_id) -> tuple[list[dict] | None, str | None]:
    """Eventos de un registro. Devuelve (eventos, None) o (None, motivo) si el rol no puede leer."""
    try:
        docs = list(db_mongo.db(rol).bitacora.find(
            {"entidad": {"$in": entidades}, "entidad_id": entidad_id}).sort("timestamp", -1).limit(50))
    except PyMongoError as e:
        err = db_mongo.traducir_error(e, anotar=False)   # el 🔒 ya sale en la página
        if isinstance(err, PermisoDenegado):
            return None, f"Tu rol no puede leer la bitácora: lo rechaza MongoDB ({err.detalle})."
        return None, str(err)
    return docs, None


def usuarios(rol: str) -> list[str]:
    try:
        return sorted(db_mongo.db(rol).bitacora.distinct("usuario"))
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e


def cambios(evento: dict) -> list[tuple[str, Any, Any]]:
    """Campos que cambiaron entre 'antes' y 'despues' (para mostrarlos en pantalla)."""
    antes, despues = evento.get("antes") or {}, evento.get("despues") or {}
    claves = list(dict.fromkeys([*antes.keys(), *despues.keys()]))
    return [(k, antes.get(k), despues.get(k)) for k in claves if antes.get(k) != despues.get(k)]
