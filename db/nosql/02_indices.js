// 02 — Índices para las consultas frecuentes de la app.
//
//   ./db/nosql/run.sh 02_indices.js
//
// Es idempotente: createIndex no hace nada si el índice ya existe con las mismas
// opciones. Si cambia la retención de la bitácora, actualiza el TTL con collMod.
// Evidencia de rendimiento: evidencia/02_explain.js (antes vs. después).

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");

// Retención de la bitácora (TTL). Por defecto 2 años; BITACORA_TTL_DIAS=0 lo desactiva.
const ttlDias = Number(process.env.BITACORA_TTL_DIAS ?? 730);

const indices = {
  resenas: [
    // Pantalla "Reseñas por habitación": filtro por habitación, más recientes primero.
    { key: { habitacion_id: 1, fecha: -1 }, name: "habitacion_fecha" },
    // Regla de negocio 6: una sola reseña por reservación finalizada.
    { key: { reservacion_id: 1 }, name: "reservacion_unica", unique: true },
    // Reporte "calificación promedio por tipo de habitación" (índice cubriente).
    { key: { tipo_habitacion_id: 1, calificacion: 1 }, name: "tipo_calificacion" },
  ],
  perfiles_huesped: [
    // Alta/edición de huésped: un perfil por huésped, búsqueda por huesped_id.
    { key: { huesped_id: 1 }, name: "huesped_unico", unique: true },
  ],
  stats_habitacion: [
    // El upsert de la transacción de reseñas busca por habitación; unique evita duplicados.
    { key: { habitacion_id: 1 }, name: "habitacion_unica", unique: true },
  ],
  bitacora: [
    // Visor: historial de una entidad (p. ej. reservación 10), más reciente primero.
    { key: { entidad: 1, entidad_id: 1, timestamp: -1 }, name: "entidad_historial" },
    // Visor: qué hizo un usuario en un rango de fechas.
    { key: { usuario: 1, timestamp: -1 }, name: "usuario_fecha" },
    // Visor general por fecha + retención automática (TTL).
    ttlDias > 0
      ? { key: { timestamp: -1 }, name: "timestamp_ttl", expireAfterSeconds: ttlDias * 86400 }
      : { key: { timestamp: -1 }, name: "timestamp_ttl" },
  ],
};

for (const [coleccion, lista] of Object.entries(indices)) {
  const c = hotel.getCollection(coleccion);
  const actuales = Object.fromEntries(c.getIndexes().map((i) => [i.name, i]));

  for (const { key, name, ...opciones } of lista) {
    const actual = actuales[name];
    if (actual && name === "timestamp_ttl" && actual.expireAfterSeconds !== opciones.expireAfterSeconds) {
      if (opciones.expireAfterSeconds === undefined) {
        // Quitar el TTL: se recrea el índice sin la opción.
        c.dropIndex(name);
        c.createIndex(key, { name });
      } else {
        hotel.runCommand({ collMod: coleccion, index: { name, expireAfterSeconds: opciones.expireAfterSeconds } });
      }
      print(`actualizado  ${coleccion}.${name}`);
      continue;
    }
    c.createIndex(key, { name, ...opciones });
    print(`${actual ? "existe     " : "creado     "}  ${coleccion}.${name}  ${JSON.stringify(key)}${opciones.unique ? " unique" : ""}${opciones.expireAfterSeconds ? ` TTL ${ttlDias} días` : ""}`);
  }
}
