// Prueba que los validadores $jsonSchema aceptan documentos correctos y
// rechazan los incorrectos (código 121 DocumentValidationFailure).
// No deja basura: borra lo que inserta. Usa ids 999201 para no chocar con los
// índices únicos ni con los datos de prueba (ids de PostgreSQL).
//
//   ./db/nosql/run.sh tests/01_validacion.test.js

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");
const ahora = new Date();
let fallas = 0;

// Copia sin ciertas claves (undefined se guardaría como null).
const sin = (obj, ...claves) => Object.fromEntries(Object.entries(obj).filter(([k]) => !claves.includes(k)));

function debeAceptar(coleccion, doc, caso) {
  try {
    const { insertedId } = hotel.getCollection(coleccion).insertOne(doc);
    hotel.getCollection(coleccion).deleteOne({ _id: insertedId });
    print(`  ok   acepta  ${coleccion}: ${caso}`);
  } catch (e) {
    fallas++;
    print(`  FALLA debía aceptar ${coleccion}: ${caso} -> ${e.message}`);
  }
}

function debeRechazar(coleccion, doc, caso) {
  try {
    const { insertedId } = hotel.getCollection(coleccion).insertOne(doc);
    hotel.getCollection(coleccion).deleteOne({ _id: insertedId });
    fallas++;
    print(`  FALLA debía rechazar ${coleccion}: ${caso}`);
  } catch (e) {
    if (e.code !== 121) {
      fallas++;
      print(`  FALLA error inesperado en ${coleccion}: ${caso} -> ${e.message}`);
    } else {
      print(`  ok   rechaza ${coleccion}: ${caso}`);
    }
  }
}

const resena = {
  reservacion_id: 999201, huesped_id: 999201, habitacion_id: 999201, tipo_habitacion_id: 2,
  calificacion: 5, comentario: "Excelente", fotos: ["https://ejemplo.com/a.jpg"], fecha: ahora,
};
print("resenas");
debeAceptar("resenas", resena, "reseña completa");
debeAceptar("resenas", sin(resena, "comentario", "fotos"), "sin comentario ni fotos");
debeRechazar("resenas", { ...resena, calificacion: 6 }, "calificación 6");
debeRechazar("resenas", { ...resena, calificacion: 4.5 }, "calificación no entera");
debeRechazar("resenas", sin(resena, "reservacion_id"), "sin reservacion_id");
debeRechazar("resenas", { ...resena, fotos: ["ftp://x"] }, "foto que no es URL http(s)");
debeRechazar("resenas", { ...resena, extra: true }, "campo no definido");

const perfil = {
  huesped_id: 999201,
  preferencias: { tipo_cama: "king", piso: "alto", fumador: false, vista_al_mar: true },
  alergias: ["nuez"], notas: [{ texto: "Llega tarde", autor: "recep1", fecha: ahora }],
  version: 0, actualizado: ahora,
};
print("perfiles_huesped");
debeAceptar("perfiles_huesped", perfil, "perfil con preferencia nueva (vista_al_mar)");
debeRechazar("perfiles_huesped", { ...perfil, preferencias: { tipo_cama: "litera" } }, "tipo_cama fuera del catálogo");
debeRechazar("perfiles_huesped", { ...perfil, alergias: ["nuez", "nuez"] }, "alergia repetida");
debeRechazar("perfiles_huesped", { ...perfil, version: -1 }, "versión negativa");
debeRechazar("perfiles_huesped", { ...perfil, notas: [{ texto: "x" }] }, "nota sin autor ni fecha");

const evento = {
  usuario: "recep1", rol: "recepcionista", accion: "crear", entidad: "reservacion",
  entidad_id: 999201, antes: null, despues: { estado: "confirmada" }, origen: "postgres", timestamp: ahora,
};
print("bitacora");
debeAceptar("bitacora", evento, "alta de reservación");
debeRechazar("bitacora", { ...evento, rol: "root" }, "rol inexistente");
debeRechazar("bitacora", { ...evento, timestamp: "2026-11-29" }, "timestamp como texto");

print("stats_habitacion");
debeAceptar("stats_habitacion", { habitacion_id: 999201, tipo_habitacion_id: 2, total: 1, suma: 5, actualizado: ahora }, "acumulado válido");
debeRechazar("stats_habitacion", { habitacion_id: 999201, total: -1, suma: 0 }, "total negativo");

print(fallas === 0 ? "\nTodas las pruebas pasaron" : `\n${fallas} prueba(s) fallaron`);
if (fallas) quit(1);
