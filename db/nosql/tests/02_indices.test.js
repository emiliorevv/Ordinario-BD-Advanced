// Prueba que existen los índices esperados y que los únicos rechazan duplicados
// (código 11000 DuplicateKey). Borra lo que inserta.
//
//   ./db/nosql/run.sh tests/02_indices.test.js

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");
const ahora = new Date();
const ID = 999101;
let fallas = 0;

const esperados = {
  resenas: ["habitacion_fecha", "reservacion_unica", "tipo_calificacion"],
  perfiles_huesped: ["huesped_unico"],
  stats_habitacion: ["habitacion_unica"],
  bitacora: ["entidad_historial", "usuario_fecha", "timestamp_ttl"],
};

print("índices");
for (const [coleccion, nombres] of Object.entries(esperados)) {
  const actuales = hotel.getCollection(coleccion).getIndexes().map((i) => i.name);
  for (const n of nombres) {
    if (actuales.includes(n)) print(`  ok   ${coleccion}.${n}`);
    else { fallas++; print(`  FALLA falta ${coleccion}.${n}`); }
  }
}

function duplicado(coleccion, doc, caso) {
  const c = hotel.getCollection(coleccion);
  try {
    c.insertOne({ ...doc });
    c.insertOne({ ...doc });
    fallas++; print(`  FALLA aceptó duplicado: ${caso}`);
  } catch (e) {
    if (e.code === 11000) print(`  ok   rechaza duplicado: ${caso} (E11000)`);
    else { fallas++; print(`  FALLA error inesperado: ${caso} -> ${e.message}`); }
  }
}

print("únicos");
duplicado("resenas",
  { reservacion_id: ID, huesped_id: ID, habitacion_id: ID, tipo_habitacion_id: 1, calificacion: 5, fecha: ahora },
  "dos reseñas para la misma reservación (regla 6)");
duplicado("perfiles_huesped",
  { huesped_id: ID, preferencias: {}, alergias: [], notas: [], version: 0, actualizado: ahora },
  "dos perfiles para el mismo huésped");
duplicado("stats_habitacion", { habitacion_id: ID, total: 0, suma: 0 }, "dos acumulados para la misma habitación");

const ttl = hotel.bitacora.getIndexes().find((i) => i.name === "timestamp_ttl");
print(`TTL bitácora: ${ttl && ttl.expireAfterSeconds ? `${ttl.expireAfterSeconds / 86400} días` : "desactivado"}`);

hotel.resenas.deleteMany({ reservacion_id: ID });
hotel.perfiles_huesped.deleteMany({ huesped_id: ID });
hotel.stats_habitacion.deleteMany({ habitacion_id: ID });

print(fallas === 0 ? "\nTodas las pruebas de índices pasaron" : `\n${fallas} prueba(s) fallaron`);
if (fallas) quit(1);
