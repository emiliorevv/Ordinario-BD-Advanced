"""Piezas compartidas por todas las rutas: plantillas, sesión, avisos y menú."""
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app import config, db_mongo, db_postgres, resultado, sesiones
from app.errores import ErrorApp

AQUI = Path(__file__).resolve().parent
plantillas = Jinja2Templates(directory=AQUI / "templates")

# Pantallas del sistema y qué roles las ven en el menú. Ocultar un enlace es solo
# comodidad: quien realmente impide la operación es la base de datos.
TODOS = {"recepcionista", "gerente", "auditor"}
MENU = [
    ("Disponibilidad",       "/disponibilidad", TODOS),
    ("Reservaciones",        "/reservaciones",  TODOS),
    ("Check-in / Check-out", "/estancias",      {"recepcionista", "gerente"}),
    ("Pagos",                "/pagos",          TODOS),
    ("Huéspedes",            "/huespedes",      TODOS),
    ("Reseñas",              "/resenas",        TODOS),
    ("Tarifas",              "/tarifas",        TODOS),   # todos ven; solo el gerente cambia
    ("Bitácora",             "/bitacora",       {"gerente", "auditor"}),
    ("Reportes",             "/reportes",       {"gerente", "auditor"}),
    ("Pendientes",           "/pendientes",     {"gerente"}),
]
# Rutas ya implementadas; las demás salen como "próximamente".
LISTAS = {"/disponibilidad", "/reservaciones", "/estancias", "/pagos", "/huespedes", "/resenas",
          "/tarifas", "/bitacora", "/reportes", "/pendientes"}


class NoAutenticado(Exception):
    def __init__(self, aviso: str | None = None):
        self.aviso = aviso


def sesion_actual(request: Request) -> dict:
    s = sesiones.datos(request).get("usuario")
    if not s:
        raise NoAutenticado()
    if not (db_postgres.hay_pool(s["rol"]) and db_mongo.hay_cliente(s["rol"])):
        sesiones.reiniciar(request)
        raise NoAutenticado("Se perdió la conexión de tu sesión. Entra de nuevo.")
    return s


def requiere_rol(*roles: str):
    def dependencia(s: dict = Depends(sesion_actual)) -> dict:
        if s["rol"] not in roles:
            raise ErrorApp(f"Esta pantalla es solo para: {', '.join(roles)}.")
        return s
    return dependencia


def avisar(request: Request, texto: str, tipo: str = "ok") -> None:
    sesiones.datos(request)["aviso"] = {"texto": texto, "tipo": tipo}


def render(request: Request, plantilla: str, status_code: int = 200, **contexto) -> HTMLResponse:
    datos = sesiones.datos(request)
    s = datos.get("usuario")
    # En una sesión demo se ve todo el menú: si el rol no puede, lo rechaza la base
    # (escena 3). Con login normal solo se ven las pantallas del rol.
    menu = [(t, r, r in LISTAS) for t, r, roles in MENU
            if s and (s.get("demo") or s["rol"] in roles)]
    # Panel "Resultado en las bases": solo en sesiones demo (planeacion_frontend.md).
    ops = datos.pop("resultado", []) + resultado.actuales()
    return plantillas.TemplateResponse(request, plantilla, {
        "usuario": s, "menu": menu, "aviso": datos.pop("aviso", None),
        "resultado_bases": ops if s and s.get("demo") else [],
        "modo_demo": config.MODO_DEMO, "roles": config.ROLES,
        "ruta_actual": request.url.path, **contexto,
    }, status_code=status_code)


ZONA = ZoneInfo(config.ZONA_HORARIA)


def hoy() -> date:
    """La fecha de hoy en la zona horaria del hotel (no la del servidor de BD)."""
    return datetime.now(ZONA).date()


def _dinero(valor) -> str:
    return "—" if valor is None else f"${valor:,.2f}"


def _fecha_hora(valor: datetime | None) -> str:
    if not valor:
        return "—"
    return valor.astimezone(ZONA).strftime("%Y-%m-%d %H:%M")


def _estrellas(valor) -> str:
    if valor is None:
        return "—"
    llenas = round(float(valor))
    return "★" * llenas + "☆" * (5 - llenas)


plantillas.env.filters["dinero"] = _dinero
plantillas.env.filters["estrellas"] = _estrellas
plantillas.env.filters["fecha_hora"] = _fecha_hora
