"""Login, elección de empleado, perfil demo y logout."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app import config, sesiones
from app.errores import ErrorApp
from app.servicios import auth
from app.web import render

router = APIRouter()


def _form(request: Request, status_code: int = 200, **ctx):
    return render(request, "login.html", status_code, **ctx)


def _continuar(request: Request, rol: str, empleados: list[dict], demo: bool):
    """Un solo empleado (o modo demo): entra directo. Varios: se elige en otra pantalla."""
    datos = sesiones.datos(request)
    if demo or len(empleados) == 1:
        datos["usuario"] = auth.abrir_sesion(rol, empleados[0], demo)
        return RedirectResponse("/inicio", status_code=303)
    datos["pendiente"] = {"rol": rol, "empleados": empleados}
    return RedirectResponse("/login/empleado", status_code=303)


@router.get("/")
def raiz(request: Request):
    destino = "/inicio" if sesiones.datos(request).get("usuario") else "/login"
    return RedirectResponse(destino, status_code=303)


@router.get("/login")
def login_form(request: Request):
    return _form(request)


@router.post("/login")
def login(request: Request, usuario_bd: str = Form(...), password: str = Form(...)):
    sesiones.reiniciar(request)   # id de sesión nuevo en cada login
    try:
        rol, empleados = auth.conectar(usuario_bd, password)
    except ErrorApp as e:
        return _form(request, 401, error=str(e), usuario_bd=usuario_bd)
    return _continuar(request, rol, empleados, demo=False)


@router.post("/login/demo/{rol}")
def login_demo(request: Request, rol: str):
    """Perfil demo: también sirve para cambiar de rol desde la franja MODO DEMO."""
    if rol not in config.ROLES:
        return RedirectResponse("/login", status_code=303)
    sesiones.reiniciar(request)
    try:
        rol, empleados = auth.conectar_demo(rol)
    except ErrorApp as e:
        return _form(request, 401, error=str(e))
    return _continuar(request, rol, empleados, demo=True)


@router.get("/login/empleado")
def elegir_empleado_form(request: Request):
    pendiente = sesiones.datos(request).get("pendiente")
    if not pendiente:
        return RedirectResponse("/login", status_code=303)
    return render(request, "login_empleado.html", pendiente=pendiente,
                  usuario_bd=config.ROLES[pendiente["rol"]].usuario_bd)


@router.post("/login/empleado")
def elegir_empleado(request: Request, empleado_id: int = Form(...)):
    datos = sesiones.datos(request)
    pendiente = datos.pop("pendiente", None)
    if not pendiente:
        return RedirectResponse("/login", status_code=303)
    # Solo se acepta un empleado de la lista que devolvió la base para ese usuario.
    empleado = next((e for e in pendiente["empleados"] if e["id"] == empleado_id), None)
    if not empleado:
        return _form(request, 400, error="Empleado no válido.")
    datos["usuario"] = auth.abrir_sesion(pendiente["rol"], empleado)
    return RedirectResponse("/inicio", status_code=303)


@router.post("/logout")
def logout(request: Request):
    sesiones.reiniciar(request)
    return RedirectResponse("/login", status_code=303)
