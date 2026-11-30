"""Pantalla de reportes (gerente y auditor)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request

from app.errores import ErrorApp, ErrorNegocio
from app.servicios import reportes as svc
from app.web import hoy, render, requiere_rol

router = APIRouter()
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _mes(d: date) -> str:
    return f"{MESES[d.month - 1]} {d.year % 100:02d}"


def _fin_de_mes(d: date) -> date:
    siguiente = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return siguiente - timedelta(days=1)


@router.get("/reportes")
def reportes(request: Request, desde: str = "", hasta: str = "",
             s: dict = Depends(requiere_rol("gerente", "auditor"))):
    h = hoy()
    try:
        f_desde = date.fromisoformat(desde) if desde else (h.replace(day=1) - timedelta(days=150)).replace(day=1)
        f_hasta = date.fromisoformat(hasta) if hasta else _fin_de_mes(h + timedelta(days=62))
    except ValueError:
        raise ErrorNegocio("Fecha inválida.") from None
    if f_hasta < f_desde:
        raise ErrorNegocio("La fecha final debe ser posterior a la inicial.")

    datos = svc.postgres(s["rol"], f_desde, f_hasta)
    ocupacion = [{**o, "etiqueta": _mes(o["mes"]),
                  "pct": float(o["noches_ocupadas"]) / o["noches_disponibles"] * 100
                  if o["noches_disponibles"] else 0} for o in datos["ocupacion"]]
    ing = datos["ingresos"]
    max_ing = max((float(m["monto"]) for m in ing["por_mes"]), default=0) or 1
    ingresos_mes = [{**m, "etiqueta": _mes(m["mes"]), "alto": float(m["monto"]) / max_ing * 100}
                    for m in ing["por_mes"]]
    try:
        calif, calif_error = svc.calificacion_por_tipo(s["rol"]), None
    except ErrorApp as e:   # si Mongo no responde, el resto del reporte sigue
        calif, calif_error = [], str(e)
    return render(request, "reportes.html", desde=f_desde, hasta=f_hasta, ocupacion=ocupacion,
                  ingresos=ing, ingresos_mes=ingresos_mes, calif=calif, calif_error=calif_error,
                  mes_actual=_mes(h))
