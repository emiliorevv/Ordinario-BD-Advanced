"""Huéspedes: datos en PostgreSQL + perfil (preferencias, alergias, notas) en MongoDB.

Escribe en las DOS bases (escena 2 del video) siguiendo la sección 3.4 del plan:
  1. INSERT/UPDATE en PostgreSQL y COMMIT (fuente de verdad).
  2. Después, el perfil en Mongo. Si Mongo falla al crear el perfil, se guarda en
     pendientes_mongo (outbox) y el huésped queda dado de alta igual.

Concurrencia en Mongo (escena 5): bloqueo optimista con el campo `version`.
  update_one({huesped_id, version: v}, {$set: ..., $inc: {version: 1}})
  Si no modificó nada, alguien guardó antes -> ConflictoVersion.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from app import db_mongo, db_postgres, resultado
from app.errores import ConflictoVersion, ErrorApp, ErrorNegocio
from app.servicios import bitacora

TIPOS_CAMA = ["individual", "matrimonial", "queen", "king"]
PISOS = ["bajo", "medio", "alto"]
ALMOHADAS = ["suave", "firme", "hipoalergenica"]
PREF_CONOCIDAS = ("tipo_cama", "piso", "almohada", "idioma", "fumador", "temperatura_c")

_CAMPOS_PG = ("nombre", "apellido", "email", "telefono", "documento_identidad",
              "fecha_nacimiento", "nacionalidad")


@dataclass
class DatosHuesped:
    nombre: str
    apellido: str
    email: str
    telefono: str
    documento_identidad: str
    fecha_nacimiento: date | None = None
    nacionalidad: str | None = None

    def limpio(self) -> dict:
        d = {k: (getattr(self, k).strip() if isinstance(getattr(self, k), str) else getattr(self, k))
             for k in _CAMPOS_PG}
        d["email"] = (d["email"] or "").lower()
        d["nacionalidad"] = d["nacionalidad"] or None
        return d


@dataclass
class Perfil:
    preferencias: dict = field(default_factory=dict)
    alergias: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
def buscar(rol: str, q: str | None, limite: int = 100) -> list[dict]:
    q = (q or "").strip() or None
    return db_postgres.consultar(rol, """
        SELECT h.id, h.nombre || ' ' || h.apellido AS nombre, h.email, h.telefono,
               h.nacionalidad, h.registrado_en,
               (SELECT count(*) FROM reservacion r WHERE r.huesped_id = h.id) AS reservaciones
          FROM huesped h
         WHERE %(q)s::text IS NULL
            OR (h.nombre || ' ' || h.apellido) ILIKE '%%' || %(q)s || '%%'
            OR h.email ILIKE '%%' || %(q)s || '%%'
            OR h.documento_identidad = %(q)s
            OR h.id::text = %(q)s
         ORDER BY h.apellido, h.nombre
         LIMIT %(limite)s""", {"q": q, "limite": limite})


def obtener(rol: str, huesped_id: int) -> dict | None:
    filas = db_postgres.consultar(rol, """
        SELECT id, nombre, apellido, email, telefono, documento_identidad,
               fecha_nacimiento, nacionalidad, registrado_en
          FROM huesped WHERE id = %s""", (huesped_id,))
    return filas[0] if filas else None


def reservaciones(rol: str, huesped_id: int) -> list[dict]:
    return db_postgres.consultar(rol, """
        SELECT r.id, r.check_in, r.check_out, r.estado::text AS estado, r.total, h.numero AS habitacion
          FROM reservacion r JOIN habitacion h ON h.id = r.habitacion_id
         WHERE r.huesped_id = %s ORDER BY r.check_in DESC""", (huesped_id,))


def perfil(rol: str, huesped_id: int) -> dict | None:
    try:
        return db_mongo.db(rol).perfiles_huesped.find_one({"huesped_id": huesped_id}, {"_id": 0})
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e


# ---------------------------------------------------------------------------
# Escrituras
# ---------------------------------------------------------------------------
def _doc_perfil(huesped_id: int, p: Perfil) -> dict:
    return {"huesped_id": huesped_id, "preferencias": p.preferencias, "alergias": p.alergias,
            "notas": [], "version": 0, "actualizado": datetime.now(timezone.utc)}


def crear(sesion: dict, datos: DatosHuesped, p: Perfil) -> tuple[int, bool]:
    """Devuelve (id, perfil_en_mongo). perfil_en_mongo=False si quedó en el outbox."""
    d = datos.limpio()
    nuevo = db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        """INSERT INTO huesped (nombre, apellido, email, telefono, documento_identidad,
                                fecha_nacimiento, nacionalidad)
           VALUES (%(nombre)s, %(apellido)s, %(email)s, %(telefono)s, %(documento_identidad)s,
                   %(fecha_nacimiento)s, %(nacionalidad)s)
           RETURNING id, """ + ", ".join(_CAMPOS_PG), d).fetchone(),
        etiqueta="INSERT INTO huesped → huésped #{r[id]}")
    hid = nuevo["id"]
    bitacora.registrar(sesion, "crear", "huesped", hid, despues=nuevo)

    doc = _doc_perfil(hid, p)
    try:
        db_mongo.db(sesion["rol"]).perfiles_huesped.insert_one(dict(doc))
    except PyMongoError as e:
        err = db_mongo.traducir_error(e)
        if isinstance(err, ErrorNegocio):   # validación: el error es de los datos, no de Mongo
            raise ErrorNegocio(f"El huésped #{hid} se guardó, pero su perfil no: {err}") from e
        if bitacora.encolar(sesion["rol"], "perfiles_huesped", "insert", doc, e):
            return hid, False
        raise ErrorApp(f"El huésped #{hid} se guardó, pero su perfil no: {err}") from e
    resultado.anotar("MongoDB", True, f"perfiles_huesped.insertOne → perfil del huésped #{hid} (versión 0)")
    bitacora.registrar(sesion, "crear", "perfil_huesped", hid, despues=doc, origen="mongo")
    return hid, True


def actualizar(sesion: dict, huesped_id: int, datos: DatosHuesped) -> None:
    antes = obtener(sesion["rol"], huesped_id)
    if not antes:
        raise ErrorNegocio(f"No existe el huésped #{huesped_id}.")
    d = {**datos.limpio(), "id": huesped_id}
    despues = db_postgres.transaccion(sesion["rol"], lambda conn: conn.execute(
        """UPDATE huesped SET nombre = %(nombre)s, apellido = %(apellido)s, email = %(email)s,
                  telefono = %(telefono)s, documento_identidad = %(documento_identidad)s,
                  fecha_nacimiento = %(fecha_nacimiento)s, nacionalidad = %(nacionalidad)s
            WHERE id = %(id)s RETURNING id, """ + ", ".join(_CAMPOS_PG), d).fetchone(),
        etiqueta=f"UPDATE huesped → huésped #{huesped_id}")
    antes = {k: antes[k] for k in ("id", *_CAMPOS_PG)}
    if antes != despues:
        bitacora.registrar(sesion, "actualizar", "huesped", huesped_id, antes=antes, despues=despues)


def guardar_perfil(sesion: dict, huesped_id: int, version: int | None, p: Perfil) -> int:
    """Crea o actualiza el perfil con bloqueo optimista. Devuelve la versión nueva.

    version=None significa "el perfil no existía cuando abrí el formulario".
    """
    col = db_mongo.db(sesion["rol"]).perfiles_huesped
    ahora = datetime.now(timezone.utc)
    try:
        antes = col.find_one({"huesped_id": huesped_id}, {"_id": 0})
        if version is None:
            if antes:
                raise ConflictoVersion("Otro usuario creó el perfil de este huésped mientras lo "
                                       "editabas. Recarga para ver sus cambios.")
            doc = _doc_perfil(huesped_id, p)
            col.insert_one(dict(doc))   # el índice único huesped_unico evita duplicados
            resultado.anotar("MongoDB", True, f"perfiles_huesped.insertOne → perfil del huésped #{huesped_id} (versión 0)")
            bitacora.registrar(sesion, "crear", "perfil_huesped", huesped_id,
                               despues=doc, origen="mongo")
            return 0
        despues = col.find_one_and_update(
            {"huesped_id": huesped_id, "version": version},
            {"$set": {"preferencias": p.preferencias, "alergias": p.alergias, "actualizado": ahora},
             "$inc": {"version": 1}},
            projection={"_id": 0}, return_document=ReturnDocument.AFTER)
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e
    if despues is None:
        resultado.anotar("MongoDB", False, f"perfiles_huesped.findOneAndUpdate({{huesped_id: {huesped_id}, "
                                           f"version: {version}}}) → 0 documentos: la versión ya cambió")
        raise ConflictoVersion("Otro usuario modificó este perfil mientras lo editabas. "
                               "Recarga para ver sus cambios y vuelve a intentarlo.")
    resultado.anotar("MongoDB", True, f"perfiles_huesped.findOneAndUpdate → versión {version} → {despues['version']}")
    bitacora.registrar(sesion, "actualizar", "perfil_huesped", huesped_id,
                       antes={k: antes[k] for k in ("preferencias", "alergias", "version")},
                       despues={k: despues[k] for k in ("preferencias", "alergias", "version")},
                       origen="mongo")
    return despues["version"]


def agregar_nota(sesion: dict, huesped_id: int, texto: str) -> None:
    """$push es atómico sobre un documento: dos notas simultáneas no se pisan."""
    texto = (texto or "").strip()
    if not texto:
        raise ErrorNegocio("La nota está vacía.")
    nota = {"texto": texto[:500], "autor": sesion["usuario_bd"], "fecha": datetime.now(timezone.utc)}
    try:
        res = db_mongo.db(sesion["rol"]).perfiles_huesped.update_one(
            {"huesped_id": huesped_id},
            {"$push": {"notas": nota}, "$inc": {"version": 1},
             "$set": {"actualizado": nota["fecha"]}})
    except PyMongoError as e:
        raise db_mongo.traducir_error(e) from e
    if res.matched_count == 0:
        raise ErrorNegocio("Este huésped todavía no tiene perfil; guarda sus preferencias primero.")
    resultado.anotar("MongoDB", True, f"perfiles_huesped.updateOne($push notas) → huésped #{huesped_id}")
    bitacora.registrar(sesion, "actualizar", "perfil_huesped", huesped_id,
                       despues={"nota_agregada": nota}, origen="mongo")


# ---------------------------------------------------------------------------
# Formularios -> Perfil
# ---------------------------------------------------------------------------
def perfil_desde_form(f: dict) -> Perfil:
    pref: dict = {}
    for clave, opciones in (("tipo_cama", TIPOS_CAMA), ("piso", PISOS), ("almohada", ALMOHADAS)):
        v = (f.get(clave) or "").strip()
        if v:
            if v not in opciones:
                raise ErrorNegocio(f"Valor inválido para {clave}: {v}")
            pref[clave] = v
    if (idioma := (f.get("idioma") or "").strip()):
        pref["idioma"] = idioma[:30]
    if f.get("fumador") in ("si", "no"):
        pref["fumador"] = f["fumador"] == "si"
    if (temp := (f.get("temperatura_c") or "").strip()):
        try:
            t = float(temp)
        except ValueError:
            raise ErrorNegocio("La temperatura debe ser un número.") from None
        if not 16 <= t <= 30:
            raise ErrorNegocio("La temperatura debe estar entre 16 y 30 °C.")
        pref["temperatura_c"] = int(t) if t.is_integer() else t
    # Preferencias libres (esquema flexible): una por línea, "clave: valor".
    for linea in (f.get("otras") or "").splitlines():
        if ":" in linea:
            k, v = (x.strip() for x in linea.split(":", 1))
            k = k.lower().replace(" ", "_")
            if k and v and k not in PREF_CONOCIDAS and not k.startswith("$") and "." not in k:
                pref[k] = v[:200]
    alergias: list[str] = []
    for a in (f.get("alergias") or "").replace("\n", ",").split(","):
        a = a.strip()[:60]
        if a and a.lower() not in (x.lower() for x in alergias):
            alergias.append(a)
    return Perfil(pref, alergias)


def otras_como_texto(preferencias: dict | None) -> str:
    return "\n".join(f"{k}: {v}" for k, v in (preferencias or {}).items() if k not in PREF_CONOCIDAS)
