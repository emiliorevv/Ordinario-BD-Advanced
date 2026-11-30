"""Pantalla de tarifas. Todos la ven; solo el gerente puede cambiarlas (lo aplica la base)."""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ConflictoVersion, ErrorNegocio
from app.servicios import tarifas as svc
from app.web import avisar, hoy, render, sesion_actual

router = APIRouter()


def _precio(valor: str) -> Decimal:
    try:
        return Decimal(valor)
    except InvalidOperation:
        raise ErrorNegocio("El precio no es un número válido.") from None


@router.get("/tarifas")
def lista(request: Request, s: dict = Depends(sesion_actual)):
    f = hoy()
    return render(request, "tarifas.html", tarifas=svc.listar(s["rol"], f),
                  tipos=svc.tipos(s["rol"]), hoy=f)


@router.post("/tarifas/{tarifa_id}")
def editar(request: Request, tarifa_id: int, precio: str = Form(...), version: int = Form(...),
           s: dict = Depends(sesion_actual)):
    try:
        nueva = svc.actualizar_precio(s, tarifa_id, _precio(precio), version)
        avisar(request, f"Tarifa #{tarifa_id} actualizada (versión {version} → {nueva}). "
                        "Las reservaciones ya hechas conservan su precio.")
    except ConflictoVersion as e:
        avisar(request, f"⚠ Conflicto de versión: {e}", "error")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse("/tarifas", status_code=303)


@router.post("/tarifas")
def programar(request: Request, tipo_id: int = Form(...), precio: str = Form(...),
              desde: str = Form(...), s: dict = Depends(sesion_actual)):
    try:
        f_desde = date.fromisoformat(desde)
        if f_desde <= hoy():
            raise ErrorNegocio("Una tarifa nueva debe empezar después de hoy; "
                               "para cambiar el precio actual edita la tarifa vigente.")
        tid = svc.programar(s, tipo_id, _precio(precio), f_desde)
        avisar(request, f"Tarifa #{tid} programada desde el {f_desde}.")
    except ValueError:
        avisar(request, "Fecha inválida.", "error")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse("/tarifas", status_code=303)
