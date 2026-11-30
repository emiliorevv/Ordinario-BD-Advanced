"""Pantallas: búsqueda, alta y edición de huéspedes + perfil en MongoDB."""
from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.errores import ConflictoVersion, ErrorNegocio
from app.servicios import bitacora, huespedes as svc
from app.web import avisar, render, sesion_actual

router = APIRouter()


def _datos(nombre, apellido, email, telefono, documento_identidad, fecha_nacimiento,
           nacionalidad) -> svc.DatosHuesped:
    try:
        nacimiento = date.fromisoformat(fecha_nacimiento) if fecha_nacimiento else None
    except ValueError:
        raise ErrorNegocio("Fecha de nacimiento inválida.") from None
    return svc.DatosHuesped(nombre, apellido, email, telefono, documento_identidad,
                            nacimiento, nacionalidad)


def _opciones() -> dict:
    return {"tipos_cama": svc.TIPOS_CAMA, "pisos": svc.PISOS, "almohadas": svc.ALMOHADAS}


@router.get("/huespedes")
def lista(request: Request, q: str | None = None, s: dict = Depends(sesion_actual)):
    return render(request, "huespedes.html", filas=svc.buscar(s["rol"], q), q=q or "")


@router.get("/huespedes/nuevo")
def nuevo_form(request: Request, s: dict = Depends(sesion_actual)):
    return render(request, "huesped_nuevo.html", h={}, f={}, **_opciones())


@router.post("/huespedes/nuevo")
def nuevo(request: Request, s: dict = Depends(sesion_actual),
          nombre: str = Form(...), apellido: str = Form(...), email: str = Form(...),
          telefono: str = Form(...), documento_identidad: str = Form(...),
          fecha_nacimiento: str = Form(""), nacionalidad: str = Form(""),
          tipo_cama: str = Form(""), piso: str = Form(""), almohada: str = Form(""),
          idioma: str = Form(""), fumador: str = Form(""), temperatura_c: str = Form(""),
          alergias: str = Form(""), otras: str = Form("")):
    h = {"nombre": nombre, "apellido": apellido, "email": email, "telefono": telefono,
         "documento_identidad": documento_identidad, "fecha_nacimiento": fecha_nacimiento,
         "nacionalidad": nacionalidad}
    f = {"tipo_cama": tipo_cama, "piso": piso, "almohada": almohada, "idioma": idioma,
         "fumador": fumador, "temperatura_c": temperatura_c, "alergias": alergias, "otras": otras}
    try:
        perfil = svc.perfil_desde_form(f)   # se valida ANTES de tocar PostgreSQL
        hid, en_mongo = svc.crear(s, _datos(**h), perfil)
    except ErrorNegocio as e:
        return render(request, "huesped_nuevo.html", 409, h=h, f=f, error=str(e), **_opciones())
    if en_mongo:
        avisar(request, f"Huésped #{hid} registrado en PostgreSQL y su perfil en MongoDB.")
    else:
        avisar(request, f"Huésped #{hid} registrado. MongoDB no respondió: el perfil quedó en "
                        "pendientes_mongo y se guardará al reintentar.", "error")
    return RedirectResponse(f"/huespedes/{hid}", status_code=303)


@router.get("/huespedes/{huesped_id}")
def detalle(request: Request, huesped_id: int, s: dict = Depends(sesion_actual)):
    h = svc.obtener(s["rol"], huesped_id)
    if not h:
        return render(request, "error.html", 404, titulo="Huésped no encontrado",
                      detalle=f"No existe el huésped #{huesped_id}.")
    p = svc.perfil(s["rol"], huesped_id)
    historial, historial_error = bitacora.historial(s["rol"], ["huesped", "perfil_huesped"], huesped_id)
    return render(request, "huesped_detalle.html", h=h, p=p,
                  historial=historial, historial_error=historial_error,
                  otras=svc.otras_como_texto(p["preferencias"] if p else None),
                  reservaciones=svc.reservaciones(s["rol"], huesped_id), **_opciones())


@router.post("/huespedes/{huesped_id}")
def editar(request: Request, huesped_id: int, s: dict = Depends(sesion_actual),
           nombre: str = Form(...), apellido: str = Form(...), email: str = Form(...),
           telefono: str = Form(...), documento_identidad: str = Form(...),
           fecha_nacimiento: str = Form(""), nacionalidad: str = Form("")):
    try:
        svc.actualizar(s, huesped_id, _datos(nombre, apellido, email, telefono,
                                             documento_identidad, fecha_nacimiento, nacionalidad))
        avisar(request, "Datos del huésped actualizados en PostgreSQL.")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(f"/huespedes/{huesped_id}", status_code=303)


@router.post("/huespedes/{huesped_id}/perfil")
def editar_perfil(request: Request, huesped_id: int, s: dict = Depends(sesion_actual),
                  version: str = Form(""), tipo_cama: str = Form(""), piso: str = Form(""),
                  almohada: str = Form(""), idioma: str = Form(""), fumador: str = Form(""),
                  temperatura_c: str = Form(""), alergias: str = Form(""), otras: str = Form("")):
    f = {"tipo_cama": tipo_cama, "piso": piso, "almohada": almohada, "idioma": idioma,
         "fumador": fumador, "temperatura_c": temperatura_c, "alergias": alergias, "otras": otras}
    try:
        v = int(version) if version.strip() else None
        nueva = svc.guardar_perfil(s, huesped_id, v, svc.perfil_desde_form(f))
        avisar(request, f"Perfil guardado en MongoDB (versión {nueva}).")
    except ConflictoVersion as e:
        avisar(request, f"⚠ Conflicto de versión: {e}", "error")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(f"/huespedes/{huesped_id}#perfil", status_code=303)


@router.post("/huespedes/{huesped_id}/notas")
def nota(request: Request, huesped_id: int, texto: str = Form(...),
         s: dict = Depends(sesion_actual)):
    try:
        svc.agregar_nota(s, huesped_id, texto)
        avisar(request, "Nota agregada al perfil.")
    except ErrorNegocio as e:
        avisar(request, str(e), "error")
    return RedirectResponse(f"/huespedes/{huesped_id}#notas", status_code=303)
