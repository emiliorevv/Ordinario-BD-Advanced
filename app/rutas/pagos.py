"""Pantallas: lista de pagos y registrar un pago a una reservación."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ErrorNegocio
from app.servicios import pagos, reservas
from app.web import avisar, hoy, render, sesion_actual

router = APIRouter()


def _fecha(valor: str | None, defecto: date) -> date:
    try:
        return date.fromisoformat(valor) if valor else defecto
    except ValueError:
        raise ErrorNegocio(f"Fecha inválida: {valor}") from None


@router.get("/pagos")
def lista(request: Request, desde: str | None = None, hasta: str | None = None,
          metodo: str | None = None, estado: str | None = None,
          s: dict = Depends(sesion_actual)):
    f_hasta = _fecha(hasta, hoy())
    f_desde = _fecha(desde, f_hasta - timedelta(days=30))
    metodo = metodo if metodo in pagos.METODOS else None
    estado = estado if estado in pagos.ESTADOS else None
    filas, totales = pagos.listar(s["rol"], f_desde, f_hasta, metodo, estado)
    return render(request, "pagos.html", filas=filas, totales=totales, desde=f_desde,
                  hasta=f_hasta, metodo=metodo, estado=estado,
                  metodos=pagos.METODOS, estados=pagos.ESTADOS)


@router.get("/pagos/nuevo")
def nuevo_form(request: Request, reservacion_id: str = "", s: dict = Depends(sesion_actual)):
    r = None
    if reservacion_id.strip():
        try:
            r = reservas.obtener(s["rol"], int(reservacion_id))
        except ValueError:
            r = None
        if not r:
            avisar(request, f"No existe la reservación #{reservacion_id}.", "error")
            return RedirectResponse("/pagos/nuevo", status_code=303)
    return _render_nuevo(request, s, r, {"monto": r["saldo"] if r else "", "metodo": "efectivo"})


def _render_nuevo(request: Request, s: dict, r: dict | None, d: dict,
                  error: str | None = None, status_code: int = 200):
    return render(request, "pago_nuevo.html", status_code, r=r, d=d, error=error,
                  metodos=pagos.METODOS)


@router.post("/pagos/nuevo")
def nuevo(request: Request, reservacion_id: int = Form(...), monto: str = Form(...),
          metodo: str = Form(...), referencia: str = Form(""),
          s: dict = Depends(sesion_actual)):
    d = {"monto": monto, "metodo": metodo, "referencia": referencia}
    try:
        try:
            monto_dec = Decimal(monto)
        except InvalidOperation:
            raise ErrorNegocio("El monto no es un número válido.") from None
        pago_id = pagos.registrar(s, reservacion_id, monto_dec, metodo, referencia)
    except ErrorNegocio as e:
        return _render_nuevo(request, s, reservas.obtener(s["rol"], reservacion_id), d,
                             error=str(e), status_code=409)
    avisar(request, f"Pago #{pago_id} por ${monto_dec:,.2f} registrado.")
    return RedirectResponse(f"/reservaciones/{reservacion_id}", status_code=303)
