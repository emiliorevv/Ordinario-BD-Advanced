// Evidencia de índices: compara cada consulta frecuente SIN índice (forzando un
// recorrido completo con hint {$natural: 1}) y CON el índice de 02_indices.js,
// usando explain("executionStats").
//
//   ./db/nosql/run.sh evidencia/02_explain.js | tee db/nosql/evidencia/02_explain.txt
//
// Inserta datos sintéticos (ids >= 900000, que no existen en PostgreSQL) para
// tener volumen, y al final los borra.

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");
const BASE = 900000;
const N_RESENAS = 5000, N_PERFILES = 3000, N_BITACORA = 20000, HABITACIONES = 50;
const MARCA = "evidencia_explain";
const t0 = new Date("2026-01-01T00:00:00Z").getTime();
const dia = 86400000;

function limpiar() {
  hotel.resenas.deleteMany({ reservacion_id: { $gte: BASE } });
  hotel.perfiles_huesped.deleteMany({ huesped_id: { $gte: BASE } });
  hotel.bitacora.deleteMany({ detalle: MARCA });
}

function enLotes(coleccion, total, generar) {
  for (let i = 0; i < total; i += 1000) {
    const lote = [];
    for (let j = i; j < Math.min(i + 1000, total); j++) lote.push(generar(j));
    hotel.getCollection(coleccion).insertMany(lote, { ordered: false });
  }
}

// ---------- datos sintéticos ----------
limpiar();
enLotes("resenas", N_RESENAS, (i) => ({
  reservacion_id: BASE + i, huesped_id: BASE + (i % 800), habitacion_id: BASE + (i % HABITACIONES),
  tipo_habitacion_id: 1 + (i % 4), calificacion: 1 + (i % 5), fecha: new Date(t0 + (i % 330) * dia),
}));
enLotes("perfiles_huesped", N_PERFILES, (i) => ({
  huesped_id: BASE + i, preferencias: { tipo_cama: ["individual", "matrimonial", "queen", "king"][i % 4] },
  alergias: [], notas: [], version: 0, actualizado: new Date(t0),
}));
const usuarios = ["recep1", "recep2", "recep3", "gerente1"];
const entidades = ["reservacion", "pago", "huesped", "perfil_huesped", "resena"];
enLotes("bitacora", N_BITACORA, (i) => ({
  usuario: usuarios[i % usuarios.length], rol: i % 4 === 3 ? "gerente" : "recepcionista",
  accion: "actualizar", entidad: entidades[i % entidades.length], entidad_id: BASE + (i % 2000),
  antes: null, despues: { n: i }, origen: i % 2 ? "postgres" : "mongo", detalle: MARCA,
  timestamp: new Date(Date.now() - (i % 300) * dia),
}));

// ---------- lectura del plan ----------
function etapas(plan) {
  const nombres = [];
  let nodo = plan;
  while (nodo) {
    nombres.push(nodo.stage + (nodo.indexName ? `(${nodo.indexName})` : ""));
    nodo = nodo.inputStage || (nodo.inputStages && nodo.inputStages[0]);
  }
  return nombres.join(" <- ");
}

function resumen(explicacion) {
  // find devuelve queryPlanner/executionStats arriba; aggregate puede traerlos en stages[0].$cursor
  const raiz = explicacion.queryPlanner ? explicacion : explicacion.stages[0].$cursor;
  const ganador = raiz.queryPlanner.winningPlan;
  const s = raiz.executionStats;
  return {
    plan: etapas(ganador.queryPlan || ganador),
    devueltos: s.nReturned,
    llavesRevisadas: s.totalKeysExamined,
    docsRevisados: s.totalDocsExamined,
    ms: s.executionTimeMillis,
  };
}

const filas = [];
function comparar(titulo, sinIndice, conIndice) {
  const a = resumen(sinIndice()), d = resumen(conIndice());
  filas.push({ titulo, a, d });
  print(`\n### ${titulo}`);
  print(`  SIN índice: ${a.plan}`);
  print(`              devueltos=${a.devueltos} llaves=${a.llavesRevisadas} docs=${a.docsRevisados} ms=${a.ms}`);
  print(`  CON índice: ${d.plan}`);
  print(`              devueltos=${d.devueltos} llaves=${d.llavesRevisadas} docs=${d.docsRevisados} ms=${d.ms}`);
}

const NATURAL = { $natural: 1 };
const hab = BASE + 7, huesped = BASE + 1234, entidadId = BASE + 40; // múltiplo de 5 -> sí hay eventos de "reservacion"
const desde = new Date(Date.now() - 30 * dia);

print(`Datos: resenas=${N_RESENAS}, perfiles_huesped=${N_PERFILES}, bitacora=${N_BITACORA} (sintéticos)`);
print(`MongoDB ${db.version()}`);

comparar("1. Reseñas de una habitación, más recientes primero (pantalla Reseñas)",
  () => hotel.resenas.find({ habitacion_id: hab }).sort({ fecha: -1 }).limit(20).hint(NATURAL).explain("executionStats"),
  () => hotel.resenas.find({ habitacion_id: hab }).sort({ fecha: -1 }).limit(20).explain("executionStats"));

comparar("2. Perfil de un huésped (alta/edición de huésped)",
  () => hotel.perfiles_huesped.find({ huesped_id: huesped }).hint(NATURAL).explain("executionStats"),
  () => hotel.perfiles_huesped.find({ huesped_id: huesped }).explain("executionStats"));

comparar("3. Historial de una entidad en la bitácora (visor de bitácora)",
  () => hotel.bitacora.find({ entidad: "reservacion", entidad_id: entidadId }).sort({ timestamp: -1 }).hint(NATURAL).explain("executionStats"),
  () => hotel.bitacora.find({ entidad: "reservacion", entidad_id: entidadId }).sort({ timestamp: -1 }).explain("executionStats"));

comparar("4. Acciones de un usuario en los últimos 30 días (visor de bitácora)",
  () => hotel.bitacora.find({ usuario: "recep2", timestamp: { $gte: desde } }).sort({ timestamp: -1 }).hint(NATURAL).explain("executionStats"),
  () => hotel.bitacora.find({ usuario: "recep2", timestamp: { $gte: desde } }).sort({ timestamp: -1 }).explain("executionStats"));

const reporte = [
  { $match: { tipo_habitacion_id: { $gte: 1 } } },
  { $group: { _id: "$tipo_habitacion_id", promedio: { $avg: "$calificacion" }, total: { $sum: 1 } } },
];
comparar("5. Reporte: calificación promedio por tipo de habitación",
  () => hotel.resenas.explain("executionStats").aggregate(reporte, { hint: NATURAL }),
  () => hotel.resenas.explain("executionStats").aggregate(reporte, { hint: "tipo_calificacion" }));

// ---------- tabla resumen (para la documentación) ----------
print("\n| Consulta | Plan sin índice | Docs revisados | Plan con índice | Llaves | Docs revisados |");
print("|---|---|---|---|---|---|");
for (const { titulo, a, d } of filas) {
  print(`| ${titulo.replace(/ \(.*\)$/, "")} | ${a.plan} | ${a.docsRevisados} | ${d.plan} | ${d.llavesRevisadas} | ${d.docsRevisados} |`);
}

limpiar();
print("\nDatos sintéticos borrados.");
