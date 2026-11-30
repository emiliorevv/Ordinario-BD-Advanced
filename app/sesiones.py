"""Sesiones en memoria del servidor.

El navegador solo recibe una cookie con un id aleatorio (HttpOnly, SameSite=Lax).
Los datos de la sesión (rol, empleado, avisos) viven en este diccionario y las
conexiones viven en los pools/clientes por rol de db_postgres y db_mongo.
Nada de esto sale del servidor; al reiniciarlo, todos vuelven a iniciar sesión.
"""
import secrets
import threading
import time

from fastapi import Request

from app import config

COOKIE = "hotel_sesion"
_DURACION = config.SESION_HORAS * 3600

_sesiones: dict[str, dict] = {}   # id -> {"datos": {...}, "vence": epoch}
_lock = threading.Lock()


def _limpiar_vencidas(ahora: float) -> None:
    for sid in [s for s, v in _sesiones.items() if v["vence"] < ahora]:
        del _sesiones[sid]


def cargar(request: Request) -> None:
    """Middleware: deja en request.state.sesion el dict de la sesión (o uno nuevo)."""
    sid = request.cookies.get(COOKIE)
    ahora = time.time()
    with _lock:
        _limpiar_vencidas(ahora)
        entrada = _sesiones.get(sid) if sid else None
        if not entrada:
            sid = secrets.token_urlsafe(32)
            entrada = {"datos": {}, "vence": ahora + _DURACION}
            _sesiones[sid] = entrada
    request.state.sid = sid
    request.state.sesion = entrada["datos"]


def guardar_cookie(request: Request, response) -> None:
    if request.cookies.get(COOKIE) != request.state.sid:
        response.set_cookie(COOKIE, request.state.sid, max_age=_DURACION,
                            httponly=True, samesite="lax")


def datos(request: Request) -> dict:
    return request.state.sesion


def reiniciar(request: Request) -> None:
    """Logout / cambio de rol: se borra la sesión y se emite un id nuevo."""
    with _lock:
        _sesiones.pop(request.state.sid, None)
        request.state.sid = secrets.token_urlsafe(32)
        request.state.sesion = {}
        _sesiones[request.state.sid] = {"datos": request.state.sesion,
                                        "vence": time.time() + _DURACION}
