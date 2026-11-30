"""Panel "Resultado en las bases" (planeacion_frontend.md, modo demostración).

Durante una petición, cada escritura anota qué pasó en cada base, por ejemplo:
    PostgreSQL ✔ reservar() → reservación #123 (COMMIT)
    MongoDB    ✔ bitacora.insertOne → crear reservacion #123
    PostgreSQL ✖ 42501 permission denied for function cancelar_reservacion
Así en el video se ve en pantalla lo mismo que luego se enseña en pgAdmin y Compass.

La lista vive en un ContextVar que el middleware crea por petición. FastAPI corre las
rutas síncronas en un hilo con una COPIA del contexto, pero la copia apunta a la misma
lista, así que lo que se anota ahí lo ve el middleware al terminar.
"""
from contextvars import ContextVar

_operaciones: ContextVar[list | None] = ContextVar("operaciones", default=None)


def iniciar():
    return _operaciones.set([])


def terminar(token) -> None:
    _operaciones.reset(token)


def anotar(base: str, ok: bool, texto: str) -> None:
    ops = _operaciones.get()
    if ops is not None:
        ops.append({"base": base, "ok": ok, "texto": texto})


def actuales() -> list[dict]:
    return list(_operaciones.get() or [])
