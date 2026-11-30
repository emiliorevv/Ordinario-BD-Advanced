"""App web del hotel (FastAPI + plantillas Jinja2).

    uvicorn app.main:app --reload        # desde la raíz del repo
"""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import db_mongo, db_postgres, resultado, sesiones
from app.errores import ErrorApp, PermisoDenegado
from app.rutas import (bitacora, estancias, huespedes, login, pagos, pendientes, reportes, resenas,
                       reservaciones, tarifas)
from app.servicios import auth
from app.web import AQUI, MENU, NoAutenticado, avisar, render, sesion_actual

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    yield
    db_postgres.cerrar_todos()
    db_mongo.cerrar_todos()


app = FastAPI(title="Hotel BDA", lifespan=ciclo_de_vida)
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")


@app.middleware("http")
async def sesion_en_memoria(request: Request, call_next):
    if request.url.path.startswith("/static"):
        return await call_next(request)
    sesiones.cargar(request)
    token = resultado.iniciar()
    try:
        respuesta = await call_next(request)
        # Si la acción redirige (POST → 303), el panel se muestra en la página siguiente.
        ops = resultado.actuales()
        if ops and 300 <= respuesta.status_code < 400:
            sesiones.datos(request).setdefault("resultado", []).extend(ops)
    finally:
        resultado.terminar(token)
    sesiones.guardar_cookie(request, respuesta)
    return respuesta


@app.exception_handler(NoAutenticado)
async def _no_autenticado(request: Request, exc: NoAutenticado):
    if exc.aviso:
        avisar(request, exc.aviso, "error")
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(PermisoDenegado)
async def _permiso_denegado(request: Request, exc: PermisoDenegado):
    # Escena 3 del video: el rechazo viene de la BASE, no de la interfaz.
    return render(request, "error.html", 403, titulo="Permiso denegado por la base de datos",
                  base=exc.base, detalle=exc.detalle)


@app.exception_handler(ErrorApp)
async def _error_app(request: Request, exc: ErrorApp):
    return render(request, "error.html", 400, titulo="No se pudo completar la operación",
                  detalle=str(exc))


@app.get("/inicio")
def inicio(request: Request, s: dict = Depends(sesion_actual)):
    return render(request, "inicio.html", conexiones=auth.estado_conexiones(s["rol"]))


app.include_router(login.router)
app.include_router(reservaciones.router)
app.include_router(estancias.router)
app.include_router(pagos.router)
app.include_router(huespedes.router)
app.include_router(resenas.router)
app.include_router(tarifas.router)
app.include_router(bitacora.router)
app.include_router(reportes.router)
app.include_router(pendientes.router)


@app.get("/{pantalla}")   # al final: solo atrapa lo que no implementó ningún router
def proximamente(request: Request, pantalla: str, s: dict = Depends(sesion_actual)):
    titulo = next((t for t, r, _ in MENU if r == f"/{pantalla}"), None)
    if not titulo:
        return render(request, "error.html", 404, titulo="Página no encontrada",
                      detalle=f"/{pantalla}")
    return render(request, "proximamente.html", titulo=titulo)
