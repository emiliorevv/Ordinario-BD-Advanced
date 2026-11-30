"""Escena 4 del video: dos recepcionistas reservan LA MISMA habitación al mismo tiempo.

    python -m app.demo_concurrencia                     # habitación 101, dentro de 60 días
    python -m app.demo_concurrencia --habitacion 102 --entrada 2027-02-10 --noches 2
    python -m app.demo_concurrencia --pausa 0           # sin pausa: los dos chocan al instante
    python -m app.demo_concurrencia --limpiar           # al final el gerente cancela la reserva ganadora

Qué se ve:
  1. Dos hilos (Luis y Elena, usuario de BD app_recepcion) llaman a reservar() a la vez.
  2. reservar() hace SELECT ... FROM habitacion WHERE id = ? FOR UPDATE: el primero que
     llega bloquea la fila de la habitación; el segundo se queda ESPERANDO.
  3. El ganador mantiene su transacción abierta `--pausa` segundos (para que se note la
     espera en el video) y hace COMMIT.
  4. El segundo despierta, ve la reservación ya confirmada y recibe "habitación ocupada"
     (SQLSTATE 23P01). Aunque la app fallara, el exclusion constraint no_traslape lo impide.
  5. Al final se consulta la base: hay UNA sola reservación para esas fechas.

Usa las contraseñas de .env (CLAVE_RECEPCION; y CLAVE_GERENCIA si se pide --limpiar).
"""
import argparse
import sys
import threading
import time
from datetime import date, timedelta
from decimal import Decimal

import psycopg

from app import config, db_postgres
from app.servicios import auth, bitacora, reservas
from app.web import hoy

T0 = time.perf_counter()
_print_lock = threading.Lock()
COLORES = {"Luis": "\033[36m", "Elena": "\033[35m", "BD": "\033[33m"}
FIN = "\033[0m"


def log(quien: str, texto: str) -> None:
    with _print_lock:
        print(f"{COLORES.get(quien, '')}[{time.perf_counter() - T0:6.2f}s] {quien:<6}{FIN} {texto}",
              flush=True)


def reservar_y_esperar(nombre: str, sesion: dict, d: reservas.NuevaReserva, pausa: float,
                       arranque: threading.Barrier, resultados: dict) -> None:
    """Una transacción explícita para poder mantenerla abierta `pausa` segundos."""
    arranque.wait()   # los dos arrancan exactamente al mismo tiempo
    log(nombre, f"BEGIN; SELECT reservar(huesped={d.huesped_id}, habitación={d.habitacion_id}, "
                f"{d.check_in} → {d.check_out}) ...")
    t = time.perf_counter()
    try:
        with db_postgres.pool("recepcionista").connection() as conn:
            with conn.transaction():
                rid = conn.execute(
                    """SELECT reservar(%s::int, %s::int, %s::date, %s::date, %s::numeric,
                                       %s::text, %s::int, %s::varchar, %s::smallint) AS id""",
                    (d.huesped_id, d.habitacion_id, d.check_in, d.check_out, d.monto,
                     d.metodo, sesion["empleado_id"], None, 1)).fetchone()["id"]
                espero = time.perf_counter() - t
                log(nombre, f"obtuvo el bloqueo{f' tras esperar {espero:.2f}s' if espero > 0.5 else ''}"
                            f" → reservación #{rid} creada (aún sin COMMIT)")
                if pausa:
                    log(nombre, f"mantiene la transacción abierta {pausa:.0f}s (la fila de la habitación sigue bloqueada)...")
                    time.sleep(pausa)
            log(nombre, f"COMMIT ✔  reservación #{rid} confirmada")
            resultados[nombre] = ("ok", rid)
    except psycopg.Error as e:
        err = db_postgres.traducir_error(e)
        espero = time.perf_counter() - t
        log(nombre, f"esperó {espero:.2f}s por el bloqueo y luego: ✖ ROLLBACK "
                    f"[{e.sqlstate}] {type(err).__name__}: {err}")
        resultados[nombre] = ("error", f"{e.sqlstate} {err}")
        return
    # Después del COMMIT en PG, el evento en la bitácora de Mongo (sección 3.4).
    bitacora.registrar(sesion, "crear", "reservacion", rid,
                       despues=reservas.resumen(reservas.obtener("recepcionista", rid)),
                       detalle="demo_concurrencia.py")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--habitacion", default="101", help="número de habitación (default 101)")
    ap.add_argument("--entrada", type=date.fromisoformat, help="fecha de entrada (default: hoy + 60 días)")
    ap.add_argument("--noches", type=int, default=2)
    ap.add_argument("--pausa", type=float, default=4, help="segundos que el ganador retiene el bloqueo (default 4)")
    ap.add_argument("--limpiar", action="store_true", help="al final, el gerente cancela la reservación ganadora")
    a = ap.parse_args()

    entrada = a.entrada or hoy() + timedelta(days=60)
    salida = entrada + timedelta(days=a.noches)

    log("BD", f"Conectando como app_recepcion a {config.PG_HOST} ...")
    rol, empleados = auth.conectar_demo("recepcionista")
    if len(empleados) < 2:
        print("Se necesitan dos empleados con usuario app_recepcion.", file=sys.stderr)
        return 1
    hab = db_postgres.consultar(rol, "SELECT id, numero FROM habitacion WHERE numero = %s", (a.habitacion,))
    if not hab:
        print(f"No existe la habitación {a.habitacion}.", file=sys.stderr)
        return 1
    hab_id = hab[0]["id"]
    libres = {h["habitacion_id"] for h in reservas.disponibilidad(rol, entrada, salida, None)}
    if hab_id not in libres:
        print(f"La habitación {a.habitacion} ya está ocupada del {entrada} al {salida}. "
              "Elige otra fecha con --entrada o usa --limpiar en la corrida anterior.", file=sys.stderr)
        return 1
    cot = reservas.cotizar(rol, hab_id, entrada, salida)
    monto = Decimal(cot["precio_noche"])   # pago inicial: una noche

    print(f"\nHabitación {a.habitacion} · {entrada} → {salida} · {a.noches} noche(s) · "
          f"total {cot['total']} · pago inicial {monto}\n")
    resultados: dict = {}
    barrera = threading.Barrier(2)
    hilos = []
    for (nombre, emp), huesped in zip((("Luis", empleados[0]), ("Elena", empleados[1])), (1, 2)):
        sesion = {"rol": rol, "usuario_bd": "app_recepcion", "empleado_id": emp["id"]}
        d = reservas.NuevaReserva(huesped_id=huesped, habitacion_id=hab_id, check_in=entrada,
                                  check_out=salida, monto=monto, metodo="efectivo")
        hilos.append(threading.Thread(target=reservar_y_esperar,
                                      args=(nombre, sesion, d, a.pausa, barrera, resultados)))
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    filas = db_postgres.consultar(rol, """
        SELECT r.id, r.huesped_id, r.estado::text AS estado, e.nombre AS empleado
          FROM reservacion r JOIN empleado e ON e.id = r.empleado_id
         WHERE r.habitacion_id = %s AND r.check_in < %s AND r.check_out > %s
           AND r.estado IN ('pendiente', 'confirmada', 'en_curso')""", (hab_id, salida, entrada))
    print()
    log("BD", f"Reservaciones activas de la habitación {a.habitacion} en esas fechas: {len(filas)}")
    for f in filas:
        log("BD", f"  #{f['id']} huésped {f['huesped_id']} · {f['estado']} · la hizo {f['empleado']}")
    ganadores = [r for r in resultados.values() if r[0] == "ok"]
    print(f"\nResultado: {len(ganadores)} ganó, {len(resultados) - len(ganadores)} recibió 'habitación ocupada'.")

    if a.limpiar and ganadores:
        g_rol, g_emps = auth.conectar_demo("gerente")
        g_sesion = {"rol": g_rol, "usuario_bd": "app_gerencia", "empleado_id": g_emps[0]["id"]}
        reservas.cancelar(g_sesion, ganadores[0][1])
        log("BD", f"--limpiar: el gerente canceló la reservación #{ganadores[0][1]} (queda 'cancelada').")
    return 0 if len(filas) == 1 else 1


if __name__ == "__main__":
    sys.exit(main())
