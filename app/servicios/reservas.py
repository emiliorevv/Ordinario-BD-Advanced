"""Disponibilidad y reservaciones.

Las reglas importantes las garantiza PostgreSQL (db/sql/03_procedimientos.sql):
  - reservar(): bloquea la habitación (FOR UPDATE), toma la tarifa vigente,
    crea la reservación Y el pago inicial en la misma transacción.
  - Exclusion constraint no_traslape: nunca dos reservas activas traslapadas (23P01).
  - cancelar_reservacion(): solo el gerente tiene EXECUTE, y la función exige
    puesto 'gerente' si hay pagos (regla de negocio 5).
La app solo llama a esas funciones, traduce los errores y deja la bitácora.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import db_postgres
from app.errores import ErrorNegocio
from app.servicios import bitacora

METODOS_PAGO = ["efectivo", "tarjeta_credito", "tarjeta_debito", "transferencia"]
ESTADOS = ["pendiente", "confirmada", "en_curso", "finalizada", "cancelada", "no_show"]

SQL_RESERVACION = """
    SELECT r.id, r.huesped_id, r.habitacion_id, r.empleado_id,
           r.check_in, r.check_out, r.noches, r.precio_noche, r.total,
           r.num_huespedes, r.estado::text AS estado, r.creada_en, r.actualizada_en,
           r.check_in_real, r.check_out_real,
           h.numero AS habitacion, t.id AS tipo_id, t.nombre AS tipo,
           hu.nombre || ' ' || hu.apellido AS huesped, hu.email AS huesped_email,
           e.nombre || ' ' || e.apellido AS empleado,
           COALESCE(p.pagado, 0) AS pagado,
           r.total - COALESCE(p.pagado, 0) AS saldo
      FROM reservacion r
      JOIN habitacion h       ON h.id = r.habitacion_id
      JOIN tipo_habitacion t  ON t.id = h.tipo_id
      JOIN huesped hu         ON hu.id = r.huesped_id
      JOIN empleado e         ON e.id = r.empleado_id
      LEFT JOIN LATERAL (
            SELECT SUM(monto) AS pagado FROM pago
             WHERE reservacion_id = r.id AND estado = 'completado') p ON TRUE
"""

# Campos que se guardan en la bitácora como "antes"/"despues".
_CAMPOS_BITACORA = ("id", "huesped_id", "habitacion_id", "empleado_id", "check_in",
                    "check_out", "precio_noche", "total", "num_huespedes", "estado", "pagado")


def resumen(r: dict | None) -> dict | None:
    return {k: r[k] for k in _CAMPOS_BITACORA} if r else None


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
def tipos_habitacion(rol: str) -> list[dict]:
    return db_postgres.consultar(rol, "SELECT id, nombre, capacidad_max FROM tipo_habitacion ORDER BY id")


def disponibilidad(rol: str, check_in: date, check_out: date, tipo_id: int | None) -> list[dict]:
    return db_postgres.consultar(
        rol, "SELECT * FROM habitaciones_disponibles(%s::date, %s::date, %s::int)",
        (check_in, check_out, tipo_id))


def habitacion(rol: str, habitacion_id: int) -> dict | None:
    filas = db_postgres.consultar(rol, """
        SELECT h.id, h.numero, h.piso, h.estado::text AS estado,
               t.id AS tipo_id, t.nombre AS tipo, t.capacidad_max
          FROM habitacion h JOIN tipo_habitacion t ON t.id = h.tipo_id
         WHERE h.id = %s""", (habitacion_id,))
    return filas[0] if filas else None


def cotizar(rol: str, habitacion_id: int, check_in: date, check_out: date) -> dict:
    """Precio vigente y total, igual que lo calculará reservar()."""
    if check_out <= check_in:
        raise ErrorNegocio("La fecha de salida debe ser posterior a la de entrada.")
    hab = habitacion(rol, habitacion_id)
    if not hab:
        raise ErrorNegocio(f"La habitación {habitacion_id} no existe.")
    precio = db_postgres.consultar(rol, "SELECT fn_precio_vigente(%s::int, %s::date) AS p",
                                   (hab["tipo_id"], check_in))[0]["p"]
    noches = (check_out - check_in).days
    return {**hab, "precio_noche": precio, "noches": noches, "total": precio * noches}


def huespedes(rol: str) -> list[dict]:
    return db_postgres.consultar(rol, """
        SELECT id, nombre || ' ' || apellido AS nombre, email
          FROM huesped ORDER BY apellido, nombre""")


def listar(rol: str, estado: str | None = None, buscar: str | None = None,
           desde: date | None = None, limite: int = 200) -> list[dict]:
    buscar = (buscar or "").strip() or None
    return db_postgres.consultar(rol, SQL_RESERVACION + """
         WHERE (%(estado)s::text IS NULL OR r.estado::text = %(estado)s)
           AND (%(desde)s::date IS NULL OR r.check_out >= %(desde)s)
           AND (%(q)s::text IS NULL
                OR r.id::text = %(q)s
                OR h.numero = %(q)s
                OR hu.nombre || ' ' || hu.apellido ILIKE '%%' || %(q)s || '%%'
                OR hu.email ILIKE '%%' || %(q)s || '%%')
         ORDER BY r.check_in DESC, r.id DESC
         LIMIT %(limite)s""",
        {"estado": estado or None, "desde": desde, "q": buscar, "limite": limite})


def obtener(rol: str, reservacion_id: int) -> dict | None:
    filas = db_postgres.consultar(rol, SQL_RESERVACION + " WHERE r.id = %s", (reservacion_id,))
    return filas[0] if filas else None


def pagos(rol: str, reservacion_id: int) -> list[dict]:
    return db_postgres.consultar(rol, """
        SELECT id, monto, metodo::text AS metodo, estado::text AS estado, referencia, pagado_en
          FROM pago WHERE reservacion_id = %s ORDER BY pagado_en""", (reservacion_id,))


# ---------------------------------------------------------------------------
# Escrituras (PostgreSQL primero; bitácora en Mongo después del COMMIT)
# ---------------------------------------------------------------------------
@dataclass
class NuevaReserva:
    huesped_id: int
    habitacion_id: int
    check_in: date
    check_out: date
    monto: Decimal
    metodo: str
    referencia: str | None = None
    num_huespedes: int = 1


def crear(sesion: dict, d: NuevaReserva) -> int:
    referencia = (d.referencia or "").strip() or None
    params = (d.huesped_id, d.habitacion_id, d.check_in, d.check_out, d.monto,
              d.metodo, sesion["empleado_id"], referencia, d.num_huespedes)

    def txn(conn):
        return conn.execute(
            """SELECT reservar(%s::int, %s::int, %s::date, %s::date, %s::numeric,
                               %s::text, %s::int, %s::varchar, %s::smallint) AS id""",
            params).fetchone()["id"]

    rid = db_postgres.transaccion(   # reintenta 40001/40P01; 23P01 no
        sesion["rol"], txn, etiqueta="reservar() → reservación #{r} + pago inicial, en una transacción")

    nueva = obtener(sesion["rol"], rid)
    bitacora.registrar(sesion, "crear", "reservacion", rid, despues=resumen(nueva),
                       detalle=f"Pago inicial {d.monto} ({d.metodo})")
    return rid


def cancelar(sesion: dict, reservacion_id: int) -> None:
    antes = obtener(sesion["rol"], reservacion_id)
    db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        "SELECT cancelar_reservacion(%s::int, %s::int)",
        (reservacion_id, sesion["empleado_id"])),
        etiqueta=f"cancelar_reservacion() → reservación #{reservacion_id} cancelada")
    despues = obtener(sesion["rol"], reservacion_id)
    reembolso = antes["pagado"] if antes else 0
    bitacora.registrar(sesion, "cancelar", "reservacion", reservacion_id,
                       antes=resumen(antes), despues=resumen(despues),
                       detalle=f"Pagos reembolsados: {reembolso}" if reembolso else None)
