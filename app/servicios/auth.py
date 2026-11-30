"""Login (planeacion_frontend.md, sección 3).

1. El empleado escribe el usuario de BD (app_recepcion, app_gerencia, app_auditoria)
   y su contraseña. Es la misma en PostgreSQL y en MongoDB.
2. La app se conecta a LAS DOS bases con esas credenciales; si alguna las rechaza,
   no hay sesión. La app no guarda contraseñas en código ni en tablas.
3. Busca los empleados activos con usuario_bd = current_user. Si hay varios
   (hay 3 recepcionistas), el empleado elige cuál es.
4. Se registra 'login' en la bitácora; si falla, app_user registra 'login_fallido'.

Modo demo (MODO_DEMO=1): la contraseña se toma de .env (CLAVE_*) en el servidor y
nunca llega al navegador; aun así se conecta con el usuario del rol, no como admin.
"""
import logging

from app import config, db_mongo, db_postgres
from app.errores import CredencialesInvalidas, ErrorApp
from app.servicios import bitacora

log = logging.getLogger(__name__)


def conectar(usuario_bd: str, password: str) -> tuple[str, list[dict]]:
    """Valida contra PostgreSQL y MongoDB. Devuelve (rol, empleados activos de ese usuario)."""
    rol = config.ROL_POR_USUARIO.get(usuario_bd.strip())
    if not rol:
        raise CredencialesInvalidas("Usuario de base de datos no válido.")
    try:
        db_postgres.abrir_pool(rol, password)
        db_mongo.abrir_cliente(rol, password)
        empleados = db_postgres.consultar(rol, """
            SELECT id, nombre || ' ' || apellido AS nombre, email, puesto::text AS puesto
              FROM empleado
             WHERE usuario_bd = current_user AND activo
             ORDER BY nombre, apellido""")
        empleados = [e for e in empleados if e["puesto"] == rol]
        if not empleados:
            raise CredencialesInvalidas(f"No hay empleados activos con el usuario {usuario_bd}.")
    except CredencialesInvalidas as e:
        bitacora.registrar_sistema(usuario_bd, rol, "login_fallido", detalle=str(e))
        raise
    return rol, empleados


def conectar_demo(rol: str) -> tuple[str, list[dict]]:
    if not config.MODO_DEMO:
        raise ErrorApp("El modo demo está desactivado (MODO_DEMO=0).")
    r = config.ROLES[rol]
    clave = r.clave_demo()
    if not clave:
        raise ErrorApp(f"Falta la contraseña de {r.usuario_bd} en .env ({' o '.join(r.vars_clave)}).")
    return conectar(r.usuario_bd, clave)


def abrir_sesion(rol: str, empleado: dict, demo: bool = False) -> dict:
    usuario_bd = config.ROLES[rol].usuario_bd
    bitacora.registrar_sistema(usuario_bd, rol, "login", entidad_id=empleado["id"],
                               detalle=f'empleado {empleado["id"]} ({empleado["email"]})'
                                       + (" · modo demo" if demo else ""))
    return {"rol": rol, "usuario_bd": usuario_bd, "empleado_id": empleado["id"],
            "nombre": empleado["nombre"], "email": empleado["email"], "demo": demo}


def estado_conexiones(rol: str) -> dict:
    """Con qué servidor y usuario está conectada la sesión en cada base."""
    estado: dict = {}
    try:
        estado["postgres"] = db_postgres.info_conexion(rol)
    except ErrorApp as e:
        estado["postgres_error"] = str(e)
    try:
        estado["mongo"] = db_mongo.info_conexion(rol)
    except Exception as e:   # noqa: BLE001 — solo informativo
        estado["mongo_error"] = str(e)
    return estado
