"""Errores de la app. Las pantallas solo conocen estos, no los de psycopg/pymongo."""


class ErrorApp(Exception):
    """Error que se le muestra tal cual al usuario."""


class CredencialesInvalidas(ErrorApp):
    pass


class SesionExpirada(ErrorApp):
    """La sesión existe en la cookie pero el servidor ya no tiene su conexión."""


class PermisoDenegado(ErrorApp):
    """La BASE (no la app) rechazó la operación por falta de privilegios."""

    def __init__(self, base: str, detalle: str):
        self.base = base
        self.detalle = detalle
        super().__init__(f"{base} rechazó la operación: {detalle}")


class ErrorNegocio(ErrorApp):
    """Regla de negocio violada (RAISE EXCEPTION ... ERRCODE 'P0001' en PostgreSQL)."""


class HabitacionOcupada(ErrorNegocio):
    """Exclusion constraint no_traslape o validación de reservar() (SQLSTATE 23P01)."""


class ConflictoVersion(ErrorNegocio):
    """Bloqueo optimista: alguien modificó el registro antes que tú."""


class ReintentosAgotados(ErrorApp):
    pass
