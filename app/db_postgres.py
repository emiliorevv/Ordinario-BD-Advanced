"""Conexión a PostgreSQL con psycopg 3: un pool por rol y transacciones con reintentos.

Cada rol (recepcionista, gerente, auditor) tiene su propio pool, abierto con el
usuario de BD de ese rol y la contraseña que el empleado escribió en el login.
La contraseña nunca se guarda en disco ni en la cookie: vive solo en memoria,
dentro del pool. Si el servidor se reinicia, hay que volver a iniciar sesión.
"""
import atexit
import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

import psycopg
from psycopg import errors
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import config, resultado
from app.errores import (ConflictoVersion, CredencialesInvalidas, ErrorApp, ErrorNegocio,
                         HabitacionOcupada, PermisoDenegado, ReintentosAgotados, SesionExpirada)

log = logging.getLogger(__name__)
T = TypeVar("T")

_pools: dict[str, tuple[ConnectionPool, str]] = {}   # rol -> (pool, contraseña)
_lock = threading.Lock()


def _conninfo(usuario: str, password: str, rol: str) -> str:
    return make_conninfo(
        host=config.PG_HOST, port=config.PG_PORT, dbname=config.PG_DB,
        user=config.usuario_pg_conexion(usuario), password=password, sslmode=config.PG_SSLMODE,
        application_name=f"hotel-app-{rol}", connect_timeout=8,
    )


def abrir_pool(rol: str, password: str) -> ConnectionPool:
    """Valida usuario/contraseña del rol contra PostgreSQL y deja listo su pool."""
    usuario = config.ROLES[rol].usuario_bd
    conninfo = _conninfo(usuario, password, rol)

    with _lock:
        actual = _pools.get(rol)
        if actual and actual[1] == password:
            return actual[0]

    try:
        psycopg.connect(conninfo).close()   # falla aquí si la contraseña es incorrecta
    except psycopg.OperationalError as e:
        texto = str(e).lower()
        if "authentication" in texto or "autentifica" in texto or "password" in texto:
            raise CredencialesInvalidas("PostgreSQL rechazó la contraseña de ese usuario.") from e
        raise ErrorApp(f"No se pudo conectar a PostgreSQL en {config.PG_HOST}:{config.PG_PORT}. "
                       f"Detalle: {e}") from e

    pool = ConnectionPool(
        conninfo, min_size=1, max_size=5, name=f"pg-{rol}", open=True,
        # autocommit=True: las transacciones se abren explícitamente con conn.transaction()
        kwargs={"row_factory": dict_row, "autocommit": True},
        check=ConnectionPool.check_connection,   # descarta conexiones muertas (red remota)
    )
    pool.wait(timeout=10)

    with _lock:
        viejo = _pools.get(rol)
        _pools[rol] = (pool, password)
    if viejo:
        viejo[0].close()
    log.info("Pool de PostgreSQL abierto para %s (%s)", rol, usuario)
    return pool


def pool(rol: str) -> ConnectionPool:
    with _lock:
        actual = _pools.get(rol)
    if not actual:
        raise SesionExpirada("La conexión de tu sesión ya no existe. Inicia sesión de nuevo.")
    return actual[0]


def hay_pool(rol: str) -> bool:
    with _lock:
        return rol in _pools


def cerrar_todos() -> None:
    with _lock:
        pools = [p for p, _ in _pools.values()]
        _pools.clear()
    for p in pools:
        p.close()


atexit.register(cerrar_todos)   # scripts sueltos (p. ej. demo_concurrencia.py) cierran limpio


# ---------------------------------------------------------------------------
# Traducción de errores de PostgreSQL a errores de la app
# ---------------------------------------------------------------------------
# Mensajes legibles para los constraints de db/sql/01_create_database.sql.
MENSAJES_CONSTRAINT = {
    "ck_pago_referencia_electronica": "Los pagos que no son en efectivo requieren referencia de autorización.",
    "uq_pago_referencia": "Esa referencia de pago ya se registró antes.",
    "ck_pago_monto_positivo": "El monto debe ser mayor que cero.",
    "uq_huesped_email": "Ya existe un huésped con ese correo.",
    "uq_huesped_documento": "Ya existe un huésped con ese documento de identidad.",
    "ck_huesped_email_formato": "El correo no tiene un formato válido.",
    "ck_huesped_mayor_edad": "El huésped debe ser mayor de edad.",
    "ck_huesped_nombre_no_vacio": "Nombre y apellido son obligatorios.",
    "ck_reservacion_fechas": "La fecha de salida debe ser posterior a la de entrada.",
    "ck_reservacion_estancia_maxima": "La estancia no puede pasar de 365 noches.",
    "ck_reservacion_num_huespedes": "El número de huéspedes debe estar entre 1 y 10.",
    "no_traslape": "La habitación ya está reservada en esas fechas.",
    "uq_tarifa_tipo_vigencia": "Ya hay una tarifa para ese tipo de habitación con esa fecha de inicio.",
    "ck_tarifa_precio_positivo": "El precio debe ser mayor que cero.",
    "fk_tarifa_tipo": "Ese tipo de habitación no existe.",
}


def traducir_error(e: psycopg.Error) -> ErrorApp:
    msg = e.diag.message_primary or str(e)
    amigable = MENSAJES_CONSTRAINT.get(e.diag.constraint_name or "")
    if amigable:
        msg = amigable
    if isinstance(e, errors.ExclusionViolation):            # 23P01
        return HabitacionOcupada(msg if e.diag.message_primary else
                                 "La habitación ya está reservada en esas fechas.")
    if isinstance(e, (errors.InsufficientPrivilege,         # 42501 sin GRANT
                      errors.ReadOnlySqlTransaction)):       # 25006 rol de solo lectura (auditor)
        return PermisoDenegado("PostgreSQL", msg)
    if isinstance(e, errors.RaiseException):                # P0001 (reglas de negocio)
        if "modificada por otro usuario" in msg:
            return ConflictoVersion(msg + (f" {e.diag.message_hint}" if e.diag.message_hint else ""))
        return ErrorNegocio(msg)
    if isinstance(e, psycopg.IntegrityError):               # CHECK, UNIQUE, FK
        return ErrorNegocio(msg)
    if isinstance(e, psycopg.OperationalError):
        return ErrorApp(f"Se perdió la conexión con PostgreSQL: {msg}")
    return ErrorApp(f"Error de PostgreSQL: {msg}")


TRANSITORIOS = (errors.SerializationFailure, errors.DeadlockDetected)  # 40001, 40P01


def _anotar_error(e: psycopg.Error, extra: str = "") -> None:
    msg = e.diag.message_primary or str(e).splitlines()[0]
    resultado.anotar("PostgreSQL", False, f"{e.sqlstate or ''} {msg}{extra}".strip())


def transaccion(rol: str, fn: Callable[[psycopg.Connection], T], *,
                intentos: int = 3, aislamiento: str | None = None,
                etiqueta: str | None = None) -> T:
    """Ejecuta fn(conn) dentro de UNA transacción. Commit si termina, rollback si falla.

    - Errores transitorios (40001 serialización, 40P01 deadlock): se reintenta.
    - Errores de negocio (23P01 ocupada, P0001, permisos): NO se reintenta.
    - aislamiento: p. ej. "REPEATABLE READ" para reportes consistentes.
    - etiqueta: texto para el panel "Resultado en las bases"; "{r}" se reemplaza por
      lo que devolvió fn (p. ej. "reservar() → reservación #{r}").
    """
    ultimo: Exception | None = None
    for intento in range(1, intentos + 1):
        try:
            with pool(rol).connection() as conn, conn.transaction():
                if aislamiento:
                    conn.execute(f"SET TRANSACTION ISOLATION LEVEL {aislamiento}")
                r = fn(conn)
            if etiqueta:
                reintentos = f", tras {intento - 1} reintento(s)" if intento > 1 else ""
                resultado.anotar("PostgreSQL", True, etiqueta.format(r=r) + f" (COMMIT{reintentos})")
            return r
        except TRANSITORIOS as e:
            ultimo = e
            _anotar_error(e, f" → reintento {intento}/{intentos}")
            log.warning("Transacción en conflicto (%s), intento %d/%d",
                        e.sqlstate, intento, intentos)
            time.sleep(0.05 * intento + random.random() * 0.05)   # backoff con jitter
        except psycopg.Error as e:
            _anotar_error(e, " (ROLLBACK)")
            raise traducir_error(e) from e
    raise ReintentosAgotados(f"No se pudo completar la operación tras {intentos} intentos.") from ultimo


def consultar(rol: str, sql: str, params: Any = None) -> list[dict]:
    """Consulta de solo lectura (sin transacción explícita)."""
    try:
        with pool(rol).connection() as conn:
            return conn.execute(sql, params).fetchall()
    except psycopg.Error as e:
        _anotar_error(e)
        raise traducir_error(e) from e


def info_conexion(rol: str) -> dict:
    """Datos para mostrar en pantalla con qué servidor/usuario estamos conectados."""
    try:
        with pool(rol).connection() as conn:
            fila = conn.execute("""
                SELECT current_user AS usuario,
                       current_database() AS base,
                       current_setting('server_version') AS version
            """).fetchone()
            pg = conn.pgconn
            # SSL de la conexión app -> servidor (con Supabase, app -> pooler). pg_stat_ssl
            # no sirve aquí: mediría el tramo pooler -> base, que es interno de Supabase.
            fila["ssl"] = bool(pg.ssl_in_use)
            fila["ip_servidor"] = (pg.hostaddr or b"").decode() or None
    except psycopg.Error as e:
        raise traducir_error(e) from e
    return {**fila, "host": config.PG_HOST, "puerto": config.PG_PORT}
