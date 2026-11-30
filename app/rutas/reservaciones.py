"""Pantallas: disponibilidad por fechas, lista/detalle de reservaciones, crear y cancelar."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ErrorApp, ErrorNegocio
from app.servicios import bitacora, resenas, reservas
from app.web import avisar, render, sesion_actual

router = APIRouter()


def _fecha(valor: str | None, defecto: date | None = None) -> date | None:
    if not valor:
        return defecto
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ErrorNegocio(f"Fecha inválida: {valor}") from None


def _entero(valor: str | None) -> int | None:
    try:
        return int(valor) if valor not in (None, "") else None
    except ValueError:
        raise ErrorNegocio(f"Número inválido: {valor}") from None


# ---------------------------------------------------------------------------
# Disponibilidad
# ---------------------------------------------------------------------------
@router.get("/disponibilidad")
def disponibilidad(request: Request, check_in: str | None = None, check_out: str | None = None,
                   tipo_id: str | None = None, s: dict = Depends(sesion_actual)):
    hoy = date.today()
    f_in = _fecha(check_in, hoy)
    f_out = _fecha(check_out, f_in + timedelta(days=1))
    tipo = _entero(tipo_id)
    resultados, error = None, None
    if check_in:   # solo se busca cuando el usuario envía el formulario
        if f_out <= f_in:
            error = "La fecha de salida debe ser posterior a la de entrada."
        else:
            try:
                resultados = reservas.disponibilidad(s["rol"], f_in, f_out, tipo)
                try:   # estrellas desde Mongo; si no responde, la búsqueda sigue sin ellas
                    st = resenas.stats(s["rol"], [h["habitacion_id"] for h in resultados])
                except ErrorApp:
                    st = {}
                for h in resultados:
                    h["promedio"] = st.get(h["habitacion_id"], {}).get("promedio")
                    h["resenas"] = st.get(h["habitacion_id"], {}).get("total", 0)
            except ErrorNegocio as e:
                error = str(e)
    return render(request, "disponibilidad.html", check_in=f_in, check_out=f_out,
                  tipo_id=tipo, tipos=reservas.tipos_habitacion(s["rol"]),
                  resultados=resultados, error=error, noches=(f_out - f_in).days)


# ---------------------------------------------------------------------------
# Lista y detalle
# ---------------------------------------------------------------------------
@router.get("/reservaciones")
def lista(request: Request, estado: str | None = None, q: str | None = None,
          desde: str | None = None, s: dict = Depends(sesion_actual)):
    if estado and estado not in reservas.ESTADOS:
        estado = None
    filas = reservas.listar(s["rol"], estado, q, _fecha(desde))
    return render(request, "reservaciones.html", filas=filas, estados=reservas.ESTADOS,
                  estado=estado, q=q or "", desde=desde or "")


@router.get("/reservaciones/nueva")
def nueva_form(request: Request, habitacion_id: str, check_in: str, check_out: str,
               s: dict = Depends(sesion_actual)):
    datos = {"habitacion_id": _entero(habitacion_id),
             "check_in": _fecha(check_in), "check_out": _fecha(check_out)}
    return _render_nueva(request, s, datos)


def _render_nueva(request: Request, s: dict, datos: dict, error: str | None = None,
                  status_code: int = 200):
    cot = reservas.cotizar(s["rol"], datos["habitacion_id"], datos["check_in"], datos["check_out"])
    datos.setdefault("monto", cot["total"])
    datos.setdefault("metodo", "efectivo")
    datos.setdefault("num_huespedes", 1)
    return render(request, "reservacion_nueva.html", status_code, cot=cot, d=datos,
                  huespedes=reservas.huespedes(s["rol"]), metodos=reservas.METODOS_PAGO,
                  error=error)


@router.post("/reservaciones/nueva")
def nueva(request: Request, habitacion_id: int = Form(...), check_in: str = Form(...),
          check_out: str = Form(...), huesped_id: str = Form(""), monto: str = Form(...),
          metodo: str = Form(...), referencia: str = Form(""), num_huespedes: int = Form(1),
          s: dict = Depends(sesion_actual)):
    datos = {"habitacion_id": habitacion_id, "check_in": _fecha(check_in),
             "check_out": _fecha(check_out), "huesped_id": _entero(huesped_id),
             "monto": monto, "metodo": metodo, "referencia": referencia,
             "num_huespedes": num_huespedes}
    try:
        if not datos["huesped_id"]:
            raise ErrorNegocio("Selecciona un huésped.")
        try:
            monto_dec = Decimal(monto)
        except InvalidOperation:
            raise ErrorNegocio("El monto no es un número válido.") from None
        rid = reservas.crear(s, reservas.NuevaReserva(
            huesped_id=datos["huesped_id"], habitacion_id=habitacion_id,
            check_in=datos["check_in"], check_out=datos["check_out"], monto=monto_dec,
            metodo=metodo, referencia=referencia, num_huespedes=num_huespedes))
    except ErrorNegocio as e:   # ocupada, tarifa, monto, capacidad...: se vuelve al formulario
        return _render_nueva(request, s, datos, error=str(e), status_code=409)
    avisar(request, f"Reservación #{rid} confirmada con su pago inicial.")
    return RedirectResponse(f"/reservaciones/{rid}", status_code=303)


@router.get("/reservaciones/{reservacion_id}")
def detalle(request: Request, reservacion_id: int, s: dict = Depends(sesion_actual)):
    r = reservas.obtener(s["rol"], reservacion_id)
    if not r:
        return render(request, "error.html", 404, titulo="Reservación no encontrada",
                      detalle=f"No existe la reservación #{reservacion_id}.")
    historial, historial_error = bitacora.historial(s["rol"], ["reservacion"], reservacion_id)
    return render(request, "reservacion_detalle.html", r=r,
                  pagos=reservas.pagos(s["rol"], reservacion_id),
                  historial=historial, historial_error=historial_error)


@router.post("/reservaciones/{reservacion_id}/cancelar")
def cancelar(request: Request, reservacion_id: int, s: dict = Depends(sesion_actual)):
    try:
        reservas.cancelar(s, reservacion_id)
        avisar(request, f"Reservación #{reservacion_id} cancelada.")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(f"/reservaciones/{reservacion_id}", status_code=303)
