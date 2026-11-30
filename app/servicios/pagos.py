"""Pagos de reservaciones.

registrar_pago() (db/sql/03_procedimientos.sql) bloquea la reservación con FOR UPDATE
antes de sumar lo pagado, así dos pagos simultáneos no pueden rebasar el total.
Si la reservación estaba 'pendiente', el primer pago la confirma.
La tabla pago exige referencia para métodos que no son efectivo (CHECK) y que sea única.
"""
from datetime import date
from decimal import Decimal

from app import config, db_postgres
from app.servicios import bitacora, reservas

METODOS = reservas.METODOS_PAGO
ESTADOS = ["completado", "pendiente", "fallido", "reembolsado"]


def registrar(sesion: dict, reservacion_id: int, monto: Decimal, metodo: str,
              referencia: str | None) -> int:
    referencia = (referencia or "").strip() or None
    antes = reservas.obtener(sesion["rol"], reservacion_id)
    pago_id = db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        "SELECT registrar_pago(%s::int, %s::numeric, %s::text, %s::varchar) AS id",
        (reservacion_id, monto, metodo, referencia)).fetchone()["id"],
        etiqueta=f"registrar_pago() → pago #{{r}} de ${monto:,.2f} a la reservación #{reservacion_id}")
    despues = reservas.obtener(sesion["rol"], reservacion_id)
    bitacora.registrar(
        sesion, "pago", "pago", pago_id,
        despues={"pago_id": pago_id, "reservacion_id": reservacion_id, "monto": monto,
                 "metodo": metodo, "referencia": referencia,
                 "saldo_antes": antes["saldo"] if antes else None,
                 "saldo_despues": despues["saldo"] if despues else None,
                 "estado_reservacion": despues["estado"] if despues else None})
    return pago_id


def listar(rol: str, desde: date, hasta: date, metodo: str | None = None,
           estado: str | None = None, limite: int = 300) -> tuple[list[dict], dict]:
    """Pagos entre dos fechas (en la hora del hotel) y sus totales por estado."""
    params = {"desde": desde, "hasta": hasta, "tz": config.ZONA_HORARIA,
              "metodo": metodo or None, "estado": estado or None, "limite": limite}
    filtro = """
         WHERE (p.pagado_en AT TIME ZONE %(tz)s)::date BETWEEN %(desde)s AND %(hasta)s
           AND (%(metodo)s::text IS NULL OR p.metodo::text = %(metodo)s)
           AND (%(estado)s::text IS NULL OR p.estado::text = %(estado)s)"""
    filas = db_postgres.consultar(rol, """
        SELECT p.id, p.reservacion_id, p.monto, p.metodo::text AS metodo,
               p.estado::text AS estado, p.referencia, p.pagado_en,
               hu.nombre || ' ' || hu.apellido AS huesped, h.numero AS habitacion
          FROM pago p
          JOIN reservacion r ON r.id = p.reservacion_id
          JOIN huesped hu    ON hu.id = r.huesped_id
          JOIN habitacion h  ON h.id = r.habitacion_id""" + filtro + """
         ORDER BY p.pagado_en DESC LIMIT %(limite)s""", params)
    totales = {f["estado"]: f for f in db_postgres.consultar(rol, """
        SELECT p.estado::text AS estado, count(*) AS n, SUM(p.monto) AS monto
          FROM pago p""" + filtro + " GROUP BY 1", params)}
    return filas, totales
