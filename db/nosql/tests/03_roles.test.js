// Prueba que cada usuario solo puede hacer lo que su rol permite. La base
// rechaza lo demás (en Atlas: código 8000 "user is not allowed to do action").
// Sirve para la escena 3 del video.
//
//   ./db/nosql/run.sh tests/03_roles.test.js
//
// Se conecta como cada usuario con las contraseñas de .env (MONGO_PASS_*).
// Al final borra, como admin, los documentos de prueba que insertó.

const nombreDb = process.env.MONGO_DB || "hotel";
const host = process.env.MONGO_HOST;
if (!host) { print("Falta MONGO_HOST en .env"); quit(1); }

const ID = 999001; // ids ficticios que no existen en PostgreSQL
const MARCA = "prueba_roles";
const ahora = new Date();
let fallas = 0;

function conectar(usuario, variable) {
  const pass = process.env[variable];
  if (!pass) { print(`Falta ${variable} en .env (misma contraseña que el usuario en PostgreSQL; corre 03_usuarios_roles_atlas.sh)`); quit(1); }
  const uri = `mongodb+srv://${usuario}:${encodeURIComponent(pass)}@${host}/?retryWrites=true&w=majority&appName=hotel-bda`;
  return new Mongo(uri).getDB(nombreDb);
}

function permitido(quien, caso, fn) {
  try { fn(); print(`  ok   ${quien} PUEDE ${caso}`); }
  catch (e) { fallas++; print(`  FALLA ${quien} debía poder ${caso} -> ${e.codeName || e.message}`); }
}

// MongoDB autogestionado responde 13 (Unauthorized). Atlas intercepta antes y
// responde 8000 (AtlasError) con "user is not allowed to do action [...] on [...]".
const esDenegacion = (e) =>
  e.code === 13 || (e.code === 8000 && /not allowed to do action/.test(e.message));

function denegado(quien, caso, fn) {
  try {
    const r = fn();
    // update/delete que no encuentran nada no lanzan error: no cuenta como prueba válida
    fallas++; print(`  FALLA ${quien} NO debía poder ${caso} (resultado: ${JSON.stringify(r)})`);
  } catch (e) {
    if (esDenegacion(e)) print(`  ok   ${quien} NO puede ${caso} -> "${e.message}"`);
    else { fallas++; print(`  FALLA ${quien} error inesperado al ${caso} -> ${e.codeName}: ${e.message}`); }
  }
}

const evento = (usuario, rol) => ({
  usuario, rol, accion: "crear", entidad: "perfil_huesped", entidad_id: ID,
  antes: null, despues: { prueba: true }, origen: "mongo", detalle: MARCA, timestamp: ahora,
});

// ---------- recepcionista ----------
print("app_recepcion (rol_recepcionista)");
const recep = conectar("app_recepcion", "PASS_APP_RECEPCION");
permitido("recepcionista", "crear un perfil de huésped", () =>
  recep.perfiles_huesped.insertOne({ huesped_id: ID, preferencias: { tipo_cama: "king" }, alergias: [], notas: [], version: 0, actualizado: ahora }));
permitido("recepcionista", "editar el perfil con bloqueo optimista", () => {
  const r = recep.perfiles_huesped.updateOne({ huesped_id: ID, version: 0 }, { $set: { "preferencias.piso": "alto", actualizado: ahora }, $inc: { version: 1 } });
  if (r.modifiedCount !== 1) throw new Error("no modificó el documento");
});
permitido("recepcionista", "escribir en la bitácora", () => recep.bitacora.insertOne(evento("app_recepcion", "recepcionista")));
permitido("recepcionista", "crear reseña + stats en una transacción", () => {
  const s = recep.getMongo().startSession();
  try {
    s.withTransaction(() => {
      const d = s.getDatabase(nombreDb);
      d.resenas.insertOne({ reservacion_id: ID, huesped_id: ID, habitacion_id: ID, tipo_habitacion_id: 1, calificacion: 4, fecha: ahora });
      d.stats_habitacion.updateOne({ habitacion_id: ID }, { $inc: { total: 1, suma: 4 }, $set: { tipo_habitacion_id: 1, actualizado: ahora } }, { upsert: true });
    });
  } finally { s.endSession(); }
});
denegado("recepcionista", "leer la bitácora", () => recep.bitacora.findOne());
denegado("recepcionista", "borrar una reseña", () => recep.resenas.deleteOne({ reservacion_id: ID }));
denegado("recepcionista", "editar la bitácora", () => recep.bitacora.updateOne({ detalle: MARCA }, { $set: { usuario: "otro" } }));

// ---------- gerente ----------
print("app_gerencia (rol_gerente, hereda rol_recepcionista)");
const gerente = conectar("app_gerencia", "PASS_APP_GERENCIA");
permitido("gerente", "leer la bitácora", () => { if (!gerente.bitacora.findOne({ detalle: MARCA })) throw new Error("no encontró el evento"); });
permitido("gerente", "leer perfiles (heredado)", () => gerente.perfiles_huesped.findOne({ huesped_id: ID }));
permitido("gerente", "borrar una reseña", () => gerente.resenas.deleteOne({ reservacion_id: ID }));
denegado("gerente", "borrar eventos de la bitácora", () => gerente.bitacora.deleteOne({ detalle: MARCA }));
denegado("gerente", "editar eventos de la bitácora", () => gerente.bitacora.updateOne({ detalle: MARCA }, { $set: { usuario: "otro" } }));

// ---------- auditor ----------
print("app_auditoria (rol_auditor)");
const auditor = conectar("app_auditoria", "PASS_APP_AUDITORIA");
permitido("auditor", "leer la bitácora", () => auditor.bitacora.find({ detalle: MARCA }).toArray());
permitido("auditor", "leer perfiles", () => auditor.perfiles_huesped.findOne({ huesped_id: ID }));
permitido("auditor", "listar colecciones", () => auditor.getCollectionNames());
denegado("auditor", "editar un perfil", () => auditor.perfiles_huesped.updateOne({ huesped_id: ID }, { $set: { actualizado: ahora } }));
denegado("auditor", "escribir en la bitácora", () => auditor.bitacora.insertOne(evento("app_auditoria", "auditor")));
denegado("auditor", "crear una reseña", () => auditor.resenas.insertOne({ reservacion_id: ID, huesped_id: ID, habitacion_id: ID, tipo_habitacion_id: 1, calificacion: 5, fecha: ahora }));

// ---------- app_user ----------
print("app_user (rol_app_servicio)");
const app = conectar("app_user", "MONGO_PASS_APP_USER");
permitido("app_user", "escribir en la bitácora", () => app.bitacora.insertOne(evento("app_user", "sistema")));
denegado("app_user", "leer reseñas", () => app.resenas.findOne());
denegado("app_user", "leer la bitácora", () => app.bitacora.findOne());

// ---------- limpieza (como admin) ----------
const hotel = db.getSiblingDB(nombreDb);
hotel.bitacora.deleteMany({ detalle: MARCA });
hotel.perfiles_huesped.deleteMany({ huesped_id: ID });
hotel.resenas.deleteMany({ reservacion_id: ID });
hotel.stats_habitacion.deleteMany({ habitacion_id: ID });

print(fallas === 0 ? "\nTodas las pruebas de permisos pasaron" : `\n${fallas} prueba(s) fallaron`);
if (fallas) quit(1);
