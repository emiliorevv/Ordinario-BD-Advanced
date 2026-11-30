"""Pantallas: llegadas (check-in) y huéspedes hospedados (check-out)."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ErrorNegocio
from app.servicios import estancias
from app.web import avisar, hoy, render, sesion_actual

router = APIRouter()


def _volver(destino: str) -> str:
    # Solo rutas internas, para no redirigir a sitios externos.
    return destino if destino.startswith("/") and not destino.startswith("//") else "/estancias"


@router.get("/estancias")
def pantalla(request: Request, dias: int = 7, s: dict = Depends(sesion_actual)):
    dias = max(0, min(dias, 60))
    f = hoy()
    return render(request, "estancias.html", hoy=f, dias=dias,
                  llegadas=estancias.llegadas(s["rol"], f, dias),
                  hospedados=estancias.hospedados(s["rol"]))


@router.post("/estancias/{reservacion_id}/check-in")
def check_in(request: Request, reservacion_id: int, volver: str = Form("/estancias"),
             s: dict = Depends(sesion_actual)):
    try:
        estancias.check_in(s, reservacion_id)
        avisar(request, f"Check-in de la reservación #{reservacion_id} registrado.")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(_volver(volver), status_code=303)


@router.post("/estancias/{reservacion_id}/check-out")
def check_out(request: Request, reservacion_id: int, volver: str = Form("/estancias"),
              s: dict = Depends(sesion_actual)):
    try:
        estancias.check_out(s, reservacion_id)
        avisar(request, f"Check-out de la reservación #{reservacion_id} registrado.")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(_volver(volver), status_code=303)
