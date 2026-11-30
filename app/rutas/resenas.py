"""Pantallas: reseñas por habitación, estancias por reseñar y nueva reseña."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ErrorNegocio
from app.servicios import resenas as svc
from app.web import avisar, render, sesion_actual

router = APIRouter()


@router.get("/resenas")
def lista(request: Request, habitacion_id: str = "", s: dict = Depends(sesion_actual)):
    hab = int(habitacion_id) if habitacion_id.isdigit() else None
    habitaciones = svc.habitaciones(s["rol"])
    st = svc.stats(s["rol"])
    resumen = sorted(({**h, **st[h["id"]]} for h in habitaciones if h["id"] in st),
                     key=lambda x: (-(x["promedio"] or 0), x["numero"]))
    return render(request, "resenas.html", habitaciones=habitaciones, habitacion_id=hab,
                  resenas=svc.listar(s["rol"], hab), resumen=resumen,
                  pendientes=svc.pendientes(s["rol"], 15))


@router.get("/resenas/nueva")
def nueva_form(request: Request, reservacion_id: int, s: dict = Depends(sesion_actual)):
    try:
        r = svc.reservacion_para_resenar(s["rol"], reservacion_id)
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
        return RedirectResponse("/resenas", status_code=303)
    return render(request, "resena_nueva.html", r=r, d={"calificacion": 5})


@router.post("/resenas/nueva")
def nueva(request: Request, reservacion_id: int = Form(...), calificacion: int = Form(...),
          comentario: str = Form(""), fotos: str = Form(""), s: dict = Depends(sesion_actual)):
    try:
        svc.crear(s, reservacion_id, calificacion, comentario, fotos.splitlines())
    except ErrorNegocio as e:
        try:
            r = svc.reservacion_para_resenar(s["rol"], reservacion_id)
        except ErrorNegocio:
            avisar(request, str(e), "error")
            return RedirectResponse("/resenas", status_code=303)
        return render(request, "resena_nueva.html", 409, r=r, error=str(e),
                      d={"calificacion": calificacion, "comentario": comentario, "fotos": fotos})
    avisar(request, f"Reseña de la reservación #{reservacion_id} guardada (reseña + promedio "
                    "de la habitación en una sola transacción de MongoDB).")
    return RedirectResponse("/resenas", status_code=303)
