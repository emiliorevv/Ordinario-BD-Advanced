"""Tarifas: lista, cambio de precio y programar una tarifa futura.

Regla de negocio 5: solo el gerente modifica tarifas. Lo aplica PostgreSQL de dos formas:
  - EXECUTE de actualizar_tarifa() y programar_tarifa() solo para rol_gerente;
  - las funciones además exigen que el empleado tenga puesto 'gerente'.
Bloqueo optimista (sección 3.1, caso extra): actualizar_tarifa(id, precio, version, ...)
hace UPDATE ... WHERE id = ? AND version = ?; si otro gerente guardó antes, la versión
ya no coincide y la función responde "La tarifa X fue modificada por otro usuario".
Regla 4: cambiar una tarifa NO cambia las reservaciones ya hechas (guardan su precio).
"""
from datetime import date
from decimal import Decimal

from app import db_postgres
from app.servicios import bitacora


def listar(rol: str, hoy: date) -> list[dict]:
    """Todas las tarifas, marcando cuál está vigente hoy para cada tipo."""
    return db_postgres.consultar(rol, """
        SELECT t.id, t.tipo_id, th.nombre AS tipo, t.precio_noche, t.vigente_desde,
               t.version, t.creada_en,
               CASE WHEN t.vigente_desde > %(hoy)s THEN 'programada'
                    WHEN t.vigente_desde = (SELECT max(x.vigente_desde) FROM tarifa x
                                             WHERE x.tipo_id = t.tipo_id AND x.vigente_desde <= %(hoy)s)
                         THEN 'vigente'
                    ELSE 'histórica' END AS situacion
          FROM tarifa t JOIN tipo_habitacion th ON th.id = t.tipo_id
         ORDER BY th.id, t.vigente_desde DESC""", {"hoy": hoy})


def tipos(rol: str) -> list[dict]:
    return db_postgres.consultar(rol, "SELECT id, nombre FROM tipo_habitacion ORDER BY id")


def _obtener(rol: str, tarifa_id: int) -> dict | None:
    filas = db_postgres.consultar(rol, """
        SELECT id, tipo_id, precio_noche, vigente_desde, version FROM tarifa WHERE id = %s""",
        (tarifa_id,))
    return filas[0] if filas else None


def actualizar_precio(sesion: dict, tarifa_id: int, precio: Decimal, version: int) -> int:
    """Devuelve la versión nueva. ConflictoVersion si otro la cambió antes."""
    antes = _obtener(sesion["rol"], tarifa_id)
    nueva = db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        "SELECT actualizar_tarifa(%s::int, %s::numeric, %s::int, %s::int) AS v",
        (tarifa_id, precio, version, sesion["empleado_id"])).fetchone()["v"],
        etiqueta=f"actualizar_tarifa() → tarifa #{tarifa_id}: versión {version} → {{r}}")
    bitacora.registrar(sesion, "actualizar", "tarifa", tarifa_id,
                       antes=antes, despues=_obtener(sesion["rol"], tarifa_id))
    return nueva


def programar(sesion: dict, tipo_id: int, precio: Decimal, desde: date) -> int:
    tid = db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        "SELECT programar_tarifa(%s::int, %s::numeric, %s::date, %s::int) AS id",
        (tipo_id, precio, desde, sesion["empleado_id"])).fetchone()["id"],
        etiqueta=f"programar_tarifa() → tarifa #{{r}} desde {desde}")
    bitacora.registrar(sesion, "crear", "tarifa", tid, despues=_obtener(sesion["rol"], tid))
    return tid
