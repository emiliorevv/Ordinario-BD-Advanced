"""Configuración de la app: lee .env y define los usuarios de BD de cada rol.

Cada rol se conecta a PostgreSQL y a MongoDB con SU PROPIO usuario, que se llama
igual y tiene la misma contraseña en las dos bases (app_recepcion, app_gerencia,
app_auditoria). Así los permisos los aplica la base y no solo la interfaz.
"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")


@dataclass(frozen=True)
class RolApp:
    nombre: str        # recepcionista | gerente | auditor  (= empleado.puesto)
    usuario_bd: str    # mismo usuario en PostgreSQL (05_usuarios_roles.sql) y en Atlas
    etiqueta: str      # texto para el login
    vars_clave: tuple[str, ...]   # variables de .env con su contraseña (solo modo demo)

    def clave_demo(self) -> str | None:
        return next((os.getenv(v) for v in self.vars_clave if os.getenv(v)), None)


ROLES: dict[str, RolApp] = {
    "recepcionista": RolApp("recepcionista", "app_recepcion", "Recepción",
                            ("CLAVE_RECEPCION", "PASS_APP_RECEPCION")),
    "gerente":       RolApp("gerente", "app_gerencia", "Gerencia",
                            ("CLAVE_GERENCIA", "PASS_APP_GERENCIA")),
    "auditor":       RolApp("auditor", "app_auditoria", "Auditoría",
                            ("CLAVE_AUDITORIA", "PASS_APP_AUDITORIA")),
}
ROL_POR_USUARIO = {r.usuario_bd: r.nombre for r in ROLES.values()}

# Usuario de servicio (solo existe en Mongo): escribe en la bitácora los eventos de
# login (el auditor no puede insertar) y lo usa el proceso que reintenta el outbox.
MONGO_USUARIO_SERVICIO = "app_user"
MONGO_PASS_SERVICIO = os.getenv("MONGO_PASS_APP_USER") or None

PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = int(os.getenv("PG_PORT", "5432"))
PG_DB = os.getenv("PG_DB", "postgres")
PG_SSLMODE = os.getenv("PG_SSLMODE", "require")   # la base vive en la nube
# Supabase (Session pooler, IPv4): el usuario va como "<usuario>.<ref-del-proyecto>".
PG_PROYECTO_REF = os.getenv("PG_PROYECTO_REF", "").strip()

MONGO_HOST = os.getenv("MONGO_HOST", "")
MONGO_DB = os.getenv("MONGO_DB", "hotel")
# "mongodb+srv" para Atlas; "mongodb" para un servidor propio (host:puerto).
MONGO_ESQUEMA = os.getenv("MONGO_ESQUEMA", "mongodb+srv")

# Las bases guardan en UTC; la app muestra fechas y calcula "hoy" en la hora del hotel.
ZONA_HORARIA = os.getenv("ZONA_HORARIA", "America/Mexico_City")

# MODO_DEMO=1: botones "Entrar como … (demo)" en el login, franja MODO DEMO y todos
# los botones visibles aunque el rol no pueda usarlos (escena 3 del video).
MODO_DEMO = os.getenv("MODO_DEMO", "0").strip().lower() in {"1", "true", "si", "sí"}

SESION_HORAS = 8


def usuario_pg_conexion(usuario: str) -> str:
    """Nombre con el que se inicia sesión en PG (con el sufijo del pooler si aplica)."""
    return f"{usuario}.{PG_PROYECTO_REF}" if PG_PROYECTO_REF else usuario
