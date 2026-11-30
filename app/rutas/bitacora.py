"""Visor de la bitácora (MongoDB). Gerente y auditor; para los demás lo rechaza Atlas."""
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Request

from app.errores import ErrorNegocio
from app.servicios import bitacora as svc
from app.web import ZONA, hoy, render, sesion_actual

router = APIRouter()

ENLACES = {"reservacion": "/reservaciones/{}", "huesped": "/huespedes/{}",
           "perfil_huesped": "/huespedes/{}", "pago": None, "tarifa": "/tarifas"}


def _fecha(valor: str | None) -> date | None:
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        raise ErrorNegocio(f"Fecha inválida: {valor}") from None


@router.get("/bitacora")
def visor(request: Request, entidad: str = "", accion: str = "", usuario: str = "",
          entidad_id: str = "", desde: str = "", hasta: str = "",
          s: dict = Depends(sesion_actual)):
    f_hasta = _fecha(hasta) or hoy()
    f_desde = _fecha(desde) or f_hasta - timedelta(days=30)
    # Las fechas del filtro son del hotel; en Mongo el timestamp está en UTC.
    inicio = datetime.combine(f_desde, time.min, tzinfo=ZONA)
    fin = datetime.combine(f_hasta + timedelta(days=1), time.min, tzinfo=ZONA)
    eventos = svc.buscar(s["rol"], entidad=entidad if entidad in svc.ENTIDADES else None,
                         accion=accion if accion in svc.ACCIONES else None,
                         usuario=usuario or None, entidad_id=entidad_id or None,
                         desde=inicio, hasta=fin, limite=200)
    for e in eventos:
        e["cambios"] = svc.cambios(e)
        plantilla = ENLACES.get(e["entidad"])
        e["enlace"] = plantilla.format(e["entidad_id"]) if plantilla and e.get("entidad_id") is not None else None
    return render(request, "bitacora.html", eventos=eventos, usuarios=svc.usuarios(s["rol"]),
                  entidades=sorted(svc.ENTIDADES), acciones=sorted(svc.ACCIONES),
                  f={"entidad": entidad, "accion": accion, "usuario": usuario,
                     "entidad_id": entidad_id, "desde": f_desde, "hasta": f_hasta})
