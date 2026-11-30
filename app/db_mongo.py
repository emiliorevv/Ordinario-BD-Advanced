"""Conexión a MongoDB Atlas con pymongo: un cliente por usuario de BD.

Los usuarios de rol (app_recepcion, app_gerencia, app_auditoria) tienen la MISMA
contraseña que en PostgreSQL: el cliente se abre en el login con la contraseña que
escribió el empleado y vive solo en memoria. Si Atlas la rechaza, no hay sesión.
app_user (servicio) es el único que toma su contraseña de .env.
"""
import logging
import threading
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import quote_plus

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import OperationFailure, PyMongoError

from app import config, resultado
from app.errores import CredencialesInvalidas, ErrorApp, ErrorNegocio, PermisoDenegado, SesionExpirada

log = logging.getLogger(__name__)

_clientes: dict[str, tuple[MongoClient, str]] = {}   # rol -> (cliente, contraseña)
_lock = threading.Lock()

# Atlas responde AtlasError (8000) a una acción no permitida; Mongo propio, Unauthorized (13).
CODIGOS_SIN_PERMISO = {13, 8000}
CODIGO_AUTH_FALLIDA = 18


class MongoNoConfigurado(ErrorApp):
    pass


def _nuevo_cliente(usuario: str, password: str, etiqueta: str) -> MongoClient:
    if not config.MONGO_HOST:
        raise MongoNoConfigurado("Falta MONGO_HOST en .env; no hay conexión a MongoDB.")
    uri = (f"{config.MONGO_ESQUEMA}://{quote_plus(usuario)}:{quote_plus(password)}"
           f"@{config.MONGO_HOST}/{config.MONGO_DB}?authSource=admin")
    return MongoClient(
        uri,
        appname=f"hotel-app-{etiqueta}",
        w="majority", readConcernLevel="majority",   # durabilidad (sección 3.2 del plan)
        retryWrites=True, tz_aware=True,
        maxPoolSize=5,                               # Atlas gratuito: 500 conexiones
        serverSelectionTimeoutMS=8000,
    )


def abrir_cliente(rol: str, password: str) -> MongoClient:
    """Valida usuario/contraseña del rol contra Atlas y deja listo su cliente."""
    with _lock:
        actual = _clientes.get(rol)
        if actual and actual[1] == password:
            return actual[0]
    c = _nuevo_cliente(config.ROLES[rol].usuario_bd, password, rol)
    try:
        c[config.MONGO_DB].command("connectionStatus")   # fuerza la autenticación
    except OperationFailure as e:
        c.close()
        if e.code == CODIGO_AUTH_FALLIDA:
            raise CredencialesInvalidas("MongoDB rechazó la contraseña de ese usuario.") from e
        raise traducir_error(e) from e
    except PyMongoError as e:
        c.close()
        if "SSL handshake failed" in str(e) or "TLSV1_ALERT" in str(e):
            # Atlas corta el TLS cuando la IP no está en su lista de acceso.
            raise ErrorApp("MongoDB Atlas rechazó la conexión desde esta red. Agrega tu IP en "
                           "Atlas > Network Access (o pídeselo a la Persona 2).") from e
        raise ErrorApp(f"No se pudo conectar a MongoDB ({config.MONGO_HOST}): {str(e)[:200]}") from e
    with _lock:
        viejo = _clientes.get(rol)
        _clientes[rol] = (c, password)
    if viejo:
        viejo[0].close()
    return c


def cliente(rol: str) -> MongoClient:
    """rol: recepcionista | gerente | auditor (abiertos en el login) | app_user (.env)."""
    with _lock:
        if rol in _clientes:
            return _clientes[rol][0]
    if rol != config.MONGO_USUARIO_SERVICIO:
        raise SesionExpirada("La conexión a MongoDB de tu sesión ya no existe. Inicia sesión de nuevo.")
    if not config.MONGO_PASS_SERVICIO:
        raise MongoNoConfigurado("Falta MONGO_PASS_APP_USER en .env.")
    c = _nuevo_cliente(config.MONGO_USUARIO_SERVICIO, config.MONGO_PASS_SERVICIO, "servicio")
    with _lock:
        _clientes.setdefault(rol, (c, config.MONGO_PASS_SERVICIO))
        return _clientes[rol][0]


def db(rol: str) -> Database:
    return cliente(rol)[config.MONGO_DB]


def hay_cliente(rol: str) -> bool:
    with _lock:
        return rol in _clientes


def cerrar_todos() -> None:
    with _lock:
        clientes = [c for c, _ in _clientes.values()]
        _clientes.clear()
    for c in clientes:
        c.close()


def traducir_error(e: PyMongoError, anotar: bool = True) -> ErrorApp:
    """anotar=False para lecturas cuyo rechazo ya se muestra en la página (p. ej. el 🔒 del historial)."""
    codigo = getattr(e, "code", None)
    texto = ((getattr(e, "details", None) or {}).get("errmsg") or str(e)).splitlines()[0][:200]
    if anotar:
        resultado.anotar("MongoDB", False, f"{codigo or ''} {texto}".strip())
    if isinstance(e, OperationFailure):
        msg = (e.details or {}).get("errmsg", str(e))
        if e.code in CODIGOS_SIN_PERMISO:
            return PermisoDenegado("MongoDB", msg)
        if e.code == 121:     # el documento no cumple el $jsonSchema de la colección
            return ErrorNegocio(f"Datos inválidos según el esquema de MongoDB: {msg}")
        if e.code == 11000:   # índice único
            return ErrorNegocio(f"Ya existe un documento con ese valor único: {msg}")
    return ErrorApp(f"Error de MongoDB: {e}")


def a_bson(valor: Any) -> Any:
    """Convierte lo que devuelve psycopg (Decimal, date) a tipos que acepta BSON."""
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    if isinstance(valor, date):
        return datetime.combine(valor, time.min, tzinfo=timezone.utc)
    if isinstance(valor, dict):
        return {str(k): a_bson(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple, set)):
        return [a_bson(v) for v in valor]
    return valor


def info_conexion(rol: str) -> dict:
    """Para la pantalla de inicio / escena 7 del video (conexión remota)."""
    c = cliente(rol)
    hola = c.admin.command("hello")
    estado = c[config.MONGO_DB].command("connectionStatus")
    usuarios = estado.get("authInfo", {}).get("authenticatedUsers", [])
    return {
        "host": config.MONGO_HOST,
        "usuario": usuarios[0]["user"] if usuarios else "?",
        "replica_set": hola.get("setName"),
        "primario": hola.get("primary"),
        "base": config.MONGO_DB,
    }
