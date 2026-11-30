"""Check-in y check-out.

hacer_check_in() y hacer_check_out() (db/sql/03_procedimientos.sql) bloquean la
reservación con FOR UPDATE y validan el estado; el check-out además exige saldo 0.
Solo rol_recepcionista (y el gerente, que lo hereda) tiene EXECUTE: el auditor no.
"""
from datetime import date, timedelta

from app import db_postgres
from app.servicios import bitacora, reservas

_SQL = reservas.SQL_RESERVACION


def llegadas(rol: str, hoy: date, dias: int = 7) -> list[dict]:
    """Reservaciones por llegar (incluye las atrasadas) hasta hoy + dias."""
    return db_postgres.consultar(rol, _SQL + """
         WHERE r.estado IN ('confirmada', 'pendiente') AND r.check_in <= %s
         ORDER BY r.check_in, h.numero""", (hoy + timedelta(days=dias),))


def hospedados(rol: str) -> list[dict]:
    return db_postgres.consultar(rol, _SQL + """
         WHERE r.estado = 'en_curso'
         ORDER BY r.check_out, h.numero""")


def _cambiar(sesion: dict, reservacion_id: int, funcion: str, accion: str) -> None:
    antes = reservas.obtener(sesion["rol"], reservacion_id)
    db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        f"SELECT {funcion}(%s::int, %s::int)", (reservacion_id, sesion["empleado_id"])),
        etiqueta=f"{funcion}() → reservación #{reservacion_id}")
    despues = reservas.obtener(sesion["rol"], reservacion_id)
    bitacora.registrar(sesion, accion, "reservacion", reservacion_id,
                       antes=reservas.resumen(antes), despues=reservas.resumen(despues))


def check_in(sesion: dict, reservacion_id: int) -> None:
    _cambiar(sesion, reservacion_id, "hacer_check_in", "check_in")


def check_out(sesion: dict, reservacion_id: int) -> None:
    _cambiar(sesion, reservacion_id, "hacer_check_out", "check_out")
