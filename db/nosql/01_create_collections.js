// 01 — Colecciones del sistema de reservaciones con validación $jsonSchema.
//
//   ./db/nosql/run.sh 01_create_collections.js
//
// Es idempotente: si la colección ya existe, actualiza su validador con collMod.
// Los *_id numéricos son REFERENCIAS a llaves primarias de PostgreSQL (fuente de
// verdad). MongoDB no puede validar que existan; eso lo garantiza la app, que
// escribe aquí solo después del COMMIT en PostgreSQL (sección 3.4, patrón outbox).

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");

// ---------- Tipos reutilizables ----------
// "number" acepta int, long y double. mongosh manda los literales como double y
// pymongo como int, así que se valida que sea un número entero con multipleOf.
const entero = (minimo, descripcion) => ({
  bsonType: "number",
  multipleOf: 1,
  minimum: minimo,
  description: descripcion,
});
const refPostgres = (tabla) => entero(1, `Referencia a ${tabla}.id en PostgreSQL`);
const fecha = (descripcion) => ({ bsonType: "date", description: descripcion });

// ---------- resenas ----------
const resenas = {
  bsonType: "object",
  title: "resenas",
  required: ["reservacion_id", "huesped_id", "habitacion_id", "tipo_habitacion_id", "calificacion", "fecha"],
  additionalProperties: false,
  properties: {
    _id: { bsonType: "objectId" },
    reservacion_id: refPostgres("reservacion"),
    huesped_id: refPostgres("huesped"),
    habitacion_id: refPostgres("habitacion"),
    tipo_habitacion_id: refPostgres("tipo_habitacion"),
    calificacion: { ...entero(1, "Calificación de 1 a 5 estrellas"), maximum: 5 },
    comentario: { bsonType: "string", maxLength: 2000, description: "Texto libre de la reseña" },
    fotos: {
      bsonType: "array",
      maxItems: 10,
      items: { bsonType: "string", pattern: "^https?://", description: "URL de la foto" },
      description: "URLs de fotos subidas por el huésped (máx. 10)",
    },
    fecha: fecha("Fecha en que se escribió la reseña"),
  },
};

// ---------- perfiles_huesped ----------
const perfilesHuesped = {
  bsonType: "object",
  title: "perfiles_huesped",
  required: ["huesped_id", "preferencias", "alergias", "notas", "version", "actualizado"],
  additionalProperties: false,
  properties: {
    _id: { bsonType: "objectId" },
    huesped_id: refPostgres("huesped"),
    preferencias: {
      bsonType: "object",
      description: "Estructura flexible: se validan las claves conocidas y se permiten nuevas",
      additionalProperties: true,
      properties: {
        tipo_cama: { enum: ["individual", "matrimonial", "queen", "king"] },
        piso: { enum: ["bajo", "medio", "alto"] },
        almohada: { enum: ["suave", "firme", "hipoalergenica"] },
        idioma: { bsonType: "string", maxLength: 30 },
        fumador: { bsonType: "bool" },
        temperatura_c: { bsonType: "number", minimum: 16, maximum: 30 },
      },
    },
    alergias: {
      bsonType: "array",
      uniqueItems: true,
      items: { bsonType: "string", minLength: 1, maxLength: 60 },
    },
    notas: {
      bsonType: "array",
      items: {
        bsonType: "object",
        required: ["texto", "autor", "fecha"],
        additionalProperties: false,
        properties: {
          texto: { bsonType: "string", minLength: 1, maxLength: 500 },
          autor: { bsonType: "string", description: "Usuario de BD que escribió la nota" },
          fecha: { bsonType: "date" },
        },
      },
    },
    version: entero(0, "Contador para bloqueo optimista; se incrementa en cada actualización"),
    actualizado: fecha("Última modificación"),
  },
};

// ---------- bitacora ----------
const bitacora = {
  bsonType: "object",
  title: "bitacora",
  required: ["usuario", "rol", "accion", "entidad", "origen", "timestamp"],
  additionalProperties: false,
  properties: {
    _id: { bsonType: "objectId" },
    usuario: { bsonType: "string", minLength: 1, description: "Usuario de BD que hizo la operación" },
    rol: { enum: ["recepcionista", "gerente", "auditor", "sistema"] },
    accion: {
      enum: ["crear", "actualizar", "eliminar", "cancelar", "check_in", "check_out", "pago", "login", "login_fallido"],
    },
    entidad: {
      enum: ["reservacion", "pago", "huesped", "habitacion", "tarifa", "empleado", "perfil_huesped", "resena", "sesion"],
    },
    entidad_id: {
      bsonType: ["int", "long", "double", "string", "objectId", "null"],
      description: "PK en PostgreSQL o _id en Mongo de la entidad afectada",
    },
    antes: { bsonType: ["object", "null"], description: "Estado previo (null en altas)" },
    despues: { bsonType: ["object", "null"], description: "Estado nuevo (null en bajas)" },
    origen: { enum: ["postgres", "mongo"], description: "Base donde ocurrió la escritura" },
    detalle: { bsonType: "string", maxLength: 1000 },
    timestamp: fecha("Momento de la operación (UTC)"),
  },
};

// ---------- stats_habitacion ----------
// Acumulados que se actualizan en la MISMA transacción que inserta la reseña
// (sección 3.2): promedio = suma / total, sin recorrer todas las reseñas.
const statsHabitacion = {
  bsonType: "object",
  title: "stats_habitacion",
  required: ["habitacion_id", "total", "suma"],
  additionalProperties: false,
  properties: {
    _id: { bsonType: "objectId" },
    habitacion_id: refPostgres("habitacion"),
    tipo_habitacion_id: refPostgres("tipo_habitacion"),
    total: entero(0, "Número de reseñas"),
    suma: entero(0, "Suma de calificaciones"),
    actualizado: fecha("Última reseña agregada"),
  },
};

// ---------- Crear o actualizar ----------
const colecciones = {
  resenas: resenas,
  perfiles_huesped: perfilesHuesped,
  bitacora: bitacora,
  stats_habitacion: statsHabitacion,
};

const existentes = hotel.getCollectionNames();

for (const [nombre, schema] of Object.entries(colecciones)) {
  const opciones = {
    validator: { $jsonSchema: schema },
    validationLevel: "strict",
    validationAction: "error",
  };
  if (existentes.includes(nombre)) {
    hotel.runCommand({ collMod: nombre, ...opciones });
    print(`actualizado  ${nombre}`);
  } else {
    hotel.createCollection(nombre, opciones);
    print(`creado       ${nombre}`);
  }
}

print(`\nColecciones en '${hotel.getName()}': ${hotel.getCollectionNames().sort().join(", ")}`);
