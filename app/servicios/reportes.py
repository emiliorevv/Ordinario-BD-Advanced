"""Reportes: ocupación por mes, ingresos y calificación promedio por tipo de habitación.

- Ocupación e ingresos salen de PostgreSQL en UNA transacción REPEATABLE READ
  (sección 3.1 del plan): todas las consultas ven la misma foto de los datos, así
  los totales cuadran aunque entren pagos mientras se genera el reporte.
- La calificación por tipo sale de MongoDB con un $group sobre `resenas`
  (índice tipo_calificacion); los nombres de los tipos vienen de PostgreSQL.
"""
from datetime import date

from pymongo.errors import PyMongoError

from app import config, db_mongo, db_postgres

# Estados que ocupan la habitación (pendiente aún no está pagada; cancelada/no_show no ocupan).
ESTADOS_OCUPAN = ("confirmada", "en_curso", "finalizada")


def _ocupacion(conn, desde: date, hasta: date) -> list[dict]:
    """Noches ocupadas / noches disponibles por mes (cuenta solo las noches dentro del mes)."""
    return conn.execute("""
        WITH meses AS (
            SELECT m::date AS mes, (m + interval '1 month')::date AS fin
              FROM generate_series(date_trunc('month', %(desde)s::date),
                                   date_trunc('month', %(hasta)s::date), interval '1 month') m
        ), cuartos AS (SELECT count(*) AS n FROM habitacion)
        SELECT m.mes,
               -- Ojo: LEAST/GREATEST ignoran NULL; sin el CASE, un mes sin reservaciones
               -- (fila del LEFT JOIN con r.* en NULL) contaría todos sus días.
               COALESCE(SUM(CASE WHEN r.id IS NOT NULL THEN
                   LEAST(r.check_out, m.fin) - GREATEST(r.check_in, m.mes) END), 0)
                   AS noches_ocupadas,
               (SELECT n FROM cuartos) * (m.fin - m.mes) AS noches_disponibles,
               count(DISTINCT r.id) AS reservaciones
          FROM meses m
          LEFT JOIN reservacion r
                 ON r.check_in < m.fin AND r.check_out > m.mes
                AND r.estado::text = ANY(%(estados)s)
         GROUP BY m.mes, m.fin
         ORDER BY m.mes""", {"desde": desde, "hasta": hasta, "estados": list(ESTADOS_OCUPAN)}).fetchall()


def _ingresos(conn, desde: date, hasta: date) -> dict:
    """Pagos completados por mes (hora del hotel), por método y por tipo de habitación."""
    p = {"desde": desde, "hasta": hasta, "tz": config.ZONA_HORARIA}
    rango = """p.estado = 'completado'
               AND (p.pagado_en AT TIME ZONE %(tz)s)::date BETWEEN %(desde)s AND %(hasta)s"""
    por_mes = conn.execute(f"""
        SELECT date_trunc('month', p.pagado_en AT TIME ZONE %(tz)s)::date AS mes,
               SUM(p.monto) AS monto, count(*) AS pagos
          FROM pago p WHERE {rango} GROUP BY 1 ORDER BY 1""", p).fetchall()
    por_metodo = conn.execute(f"""
        SELECT p.metodo::text AS metodo, SUM(p.monto) AS monto, count(*) AS pagos
          FROM pago p WHERE {rango} GROUP BY 1 ORDER BY 2 DESC""", p).fetchall()
    por_tipo = conn.execute(f"""
        SELECT t.nombre AS tipo, SUM(p.monto) AS monto, count(*) AS pagos
          FROM pago p
          JOIN reservacion r     ON r.id = p.reservacion_id
          JOIN habitacion h      ON h.id = r.habitacion_id
          JOIN tipo_habitacion t ON t.id = h.tipo_id
         WHERE {rango} GROUP BY t.id, t.nombre ORDER BY 2 DESC""", p).fetchall()
    total = conn.execute(f"SELECT COALESCE(SUM(p.monto), 0) AS t FROM pago p WHERE {rango}",
                         p).fetchone()["t"]
    reembolsado = conn.execute("""
        SELECT COALESCE(SUM(p.monto), 0) AS t FROM pago p
         WHERE p.estado = 'reembolsado'
           AND (p.pagado_en AT TIME ZONE %(tz)s)::date BETWEEN %(desde)s AND %(hasta)s""",
                               p).fetchone()["t"]
    return {"por_mes": por_mes, "por_metodo": por_metodo, "por_tipo": por_tipo,
            "total": total, "reembolsado": reembolsado}


def postgres(rol: str, desde: date, hasta: date) -> dict:
    def txn(conn):
        return {"ocupacion": _ocupacion(conn, desde, hasta),
                "ingresos": _ingresos(conn, desde, hasta)}
    return db_postgres.transaccion(rol, txn, aislamiento="REPEATABLE READ",
                                   etiqueta="reporte de ocupación e ingresos (REPEATABLE READ)")


def calificacion_por_tipo(rol: str) -> list[dict]:
    try:
        grupos = list(db_mongo.db(rol).resenas.aggregate([
            {"$group": {"_id": "$tipo_habitacion_id", "promedio": {"$avg": "$calificacion"},
                        "resenas": {"$sum": 1}}},
            {"$sort": {"promedio": -1}},
        ]))
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e
    nombres = {f["id"]: f["nombre"] for f in db_postgres.consultar(
        rol, "SELECT id, nombre FROM tipo_habitacion")}
    return [{"tipo": nombres.get(g["_id"], f'tipo #{g["_id"]}'), "promedio": g["promedio"],
             "resenas": g["resenas"]} for g in grupos]
