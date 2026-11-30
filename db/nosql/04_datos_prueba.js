// 04 — Datos de prueba de MongoDB, alineados con los datos de prueba de PostgreSQL.
//
//   ./db/nosql/run.sh 04_datos_prueba.js
//
// Se puede volver a correr: borra y regenera SOLO los documentos de los rangos
// de ids de abajo. Usa un generador pseudoaleatorio con semilla fija, así que
// siempre produce los mismos datos.
//
// CONTRATO CON db/sql/06_datos_prueba.sql (Persona 1). Las tablas usan
// IDENTITY, así que los ids son el orden de inserción (1, 2, 3, ...):
//   tipo_habitacion 1..4   1 Sencilla, 2 Doble, 3 Suite junior, 4 Suite
//   habitacion      1..20  tipo_id = 1 + ((id - 1) % 4)
//   huesped         1..50
//   empleado        1 gerente (usuario_bd hotel_gerente),
//                   2 recepcionista (usuario_bd hotel_recepcionista),
//                   3 auditor (usuario_bd hotel_auditor)
//   reservacion     1..100 huesped_id    = 1 + ((id - 1) % 50)
//                          habitacion_id = 1 + ((id - 1) % 20)
//                          estado: 1..60 finalizada, 61..70 cancelada,
//                                  71..80 en_curso, 81..100 confirmada
// Si el SQL usa otra distribución, solo hay que cambiar las funciones de abajo.

const hotel = db.getSiblingDB(process.env.MONGO_DB || "hotel");

const N_HABITACIONES = 20, N_HUESPEDES = 50, N_RESERVACIONES = 100;
const tipoDeHabitacion = (h) => 1 + ((h - 1) % 4);
const huespedDeReservacion = (r) => 1 + ((r - 1) % N_HUESPEDES);
const habitacionDeReservacion = (r) => 1 + ((r - 1) % N_HABITACIONES);
const estadoDeReservacion = (r) =>
  r <= 60 ? "finalizada" : r <= 70 ? "cancelada" : r <= 80 ? "en_curso" : "confirmada";

// ---------- generador determinista (mulberry32) ----------
let semilla = 20261129;
const azar = () => {
  semilla = (semilla + 0x6d2b79f5) | 0;
  let t = Math.imul(semilla ^ (semilla >>> 15), 1 | semilla);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const elegir = (lista) => lista[Math.floor(azar() * lista.length)];
const dia = 86400000;
const fechaBase = new Date("2026-01-05T15:00:00Z").getTime();
const fechaReservacion = (r) => new Date(fechaBase + (r - 1) * 3 * dia); // check-in aproximado

// ---------- limpieza de los rangos de prueba ----------
hotel.perfiles_huesped.deleteMany({ huesped_id: { $gte: 1, $lte: N_HUESPEDES } });
hotel.resenas.deleteMany({ reservacion_id: { $gte: 1, $lte: N_RESERVACIONES } });
hotel.stats_habitacion.deleteMany({ habitacion_id: { $gte: 1, $lte: N_HABITACIONES } });
hotel.bitacora.deleteMany({ detalle: "datos_prueba" });

// ---------- perfiles_huesped (uno por huésped) ----------
const idiomas = ["es", "es", "es", "en", "en", "fr", "de"];
const alergiasPosibles = ["nuez", "lactosa", "gluten", "mariscos", "plumas", "latex"];
const notasPosibles = [
  "Prefiere check-in temprano", "Viaja por negocios", "Celebra aniversario",
  "Solicita factura a nombre de empresa", "Llega en vuelo nocturno", "Viaja con mascota pequeña",
];

const perfiles = [];
for (let h = 1; h <= N_HUESPEDES; h++) {
  const preferencias = {
    tipo_cama: elegir(["individual", "matrimonial", "queen", "king"]),
    piso: elegir(["bajo", "medio", "alto"]),
    almohada: elegir(["suave", "firme", "hipoalergenica"]),
    idioma: elegir(idiomas),
    fumador: azar() < 0.1,
  };
  // Estructura variable: algunas preferencias solo existen en ciertos perfiles.
  if (azar() < 0.4) preferencias.temperatura_c = 19 + Math.floor(azar() * 6);
  if (azar() < 0.25) preferencias.vista = elegir(["mar", "ciudad", "jardin"]);
  if (azar() < 0.15) preferencias.dieta = elegir(["vegetariana", "vegana", "kosher"]);

  const alergias = [...new Set(alergiasPosibles.filter(() => azar() < 0.12))];
  const notas = azar() < 0.5
    ? [{ texto: elegir(notasPosibles), autor: "hotel_recepcionista", fecha: new Date(fechaBase + h * dia) }]
    : [];
  const version = notas.length + (azar() < 0.3 ? 1 : 0);

  perfiles.push({ huesped_id: h, preferencias, alergias, notas, version, actualizado: new Date(fechaBase + h * dia) });
}
hotel.perfiles_huesped.insertMany(perfiles);

// ---------- resenas (solo reservaciones finalizadas, regla 6) ----------
const comentarios = {
  5: ["Excelente servicio, volveríamos sin duda", "Habitación impecable y personal muy amable"],
  4: ["Muy buena estancia, el desayuno podría mejorar", "Cómoda y limpia, buena ubicación"],
  3: ["Correcta, aunque algo ruidosa por la noche", "Cumple, pero el aire acondicionado fallaba"],
  2: ["La limpieza dejó que desear", "Tardaron mucho en el check-in"],
  1: ["Mala experiencia, no la recomiendo"],
};
const baseCalificacion = { 1: 3.4, 2: 3.8, 3: 4.2, 4: 4.6 }; // las suites salen mejor evaluadas

const resenas = [];
for (let r = 1; r <= N_RESERVACIONES; r++) {
  if (estadoDeReservacion(r) !== "finalizada" || r % 3 === 0) continue; // no todos reseñan
  const habitacion = habitacionDeReservacion(r);
  const tipo = tipoDeHabitacion(habitacion);
  const calificacion = Math.max(1, Math.min(5, Math.round(baseCalificacion[tipo] + (azar() - 0.5) * 2.4)));
  const resena = {
    reservacion_id: r, huesped_id: huespedDeReservacion(r), habitacion_id: habitacion,
    tipo_habitacion_id: tipo, calificacion, fecha: new Date(fechaReservacion(r).getTime() + 4 * dia),
  };
  if (azar() < 0.85) resena.comentario = elegir(comentarios[calificacion]);
  if (azar() < 0.2) resena.fotos = [`https://fotos.hotel-bda.example/resena-${r}-1.jpg`];
  resenas.push(resena);
}
hotel.resenas.insertMany(resenas);

// ---------- stats_habitacion (acumulados coherentes con las reseñas) ----------
const stats = {};
for (const { habitacion_id, tipo_habitacion_id, calificacion, fecha } of resenas) {
  const s = (stats[habitacion_id] ??= { habitacion_id, tipo_habitacion_id, total: 0, suma: 0, actualizado: fecha });
  s.total += 1; s.suma += calificacion;
  if (fecha > s.actualizado) s.actualizado = fecha;
}
hotel.stats_habitacion.insertMany(Object.values(stats));

// ---------- bitacora (historia coherente de cada reservación) ----------
const eventos = [];
const evento = (usuario, rol, accion, entidad, entidad_id, antes, despues, origen, timestamp) =>
  eventos.push({ usuario, rol, accion, entidad, entidad_id, antes, despues, origen, detalle: "datos_prueba", timestamp });
const R = "hotel_recepcionista", G = "hotel_gerente";

for (let h = 1; h <= N_HUESPEDES; h++) {
  const t = new Date(fechaBase - 2 * dia + h * 3600000);
  evento(R, "recepcionista", "crear", "huesped", h, null, { id: h }, "postgres", t);
  evento(R, "recepcionista", "crear", "perfil_huesped", h, null, { huesped_id: h, version: 0 }, "mongo", new Date(t.getTime() + 60000));
}
for (let r = 1; r <= N_RESERVACIONES; r++) {
  const estado = estadoDeReservacion(r);
  const t = fechaReservacion(r).getTime() - 10 * dia;
  evento(R, "recepcionista", "crear", "reservacion", r, null, { estado: "confirmada", habitacion_id: habitacionDeReservacion(r) }, "postgres", new Date(t));
  evento(R, "recepcionista", "pago", "pago", r, null, { reservacion_id: r, estado: "completado" }, "postgres", new Date(t + 1000));
  if (estado === "cancelada") {
    evento(G, "gerente", "cancelar", "reservacion", r, { estado: "confirmada" }, { estado: "cancelada" }, "postgres", new Date(t + 2 * dia));
    continue;
  }
  if (estado === "finalizada" || estado === "en_curso") {
    evento(R, "recepcionista", "check_in", "reservacion", r, { estado: "confirmada" }, { estado: "en_curso" }, "postgres", new Date(t + 10 * dia));
  }
  if (estado === "finalizada") {
    evento(R, "recepcionista", "check_out", "reservacion", r, { estado: "en_curso" }, { estado: "finalizada" }, "postgres", new Date(t + 12 * dia));
  }
}
for (const resena of resenas) {
  evento(R, "recepcionista", "crear", "resena", resena.reservacion_id, null, { calificacion: resena.calificacion }, "mongo", resena.fecha);
}
evento(G, "gerente", "actualizar", "tarifa", 4, { precio_noche: 3200, version: 1 }, { precio_noche: 3500, version: 2 }, "postgres", new Date("2026-06-01T09:00:00Z"));
hotel.bitacora.insertMany(eventos);

// ---------- resumen ----------
print(`perfiles_huesped  ${perfiles.length}`);
print(`resenas           ${resenas.length}  (de ${N_RESERVACIONES} reservaciones; solo finalizadas)`);
print(`stats_habitacion  ${Object.keys(stats).length}`);
print(`bitacora          ${eventos.length}`);
print("\nCalificación promedio por tipo de habitación:");
hotel.resenas.aggregate([
  { $group: { _id: "$tipo_habitacion_id", promedio: { $avg: "$calificacion" }, resenas: { $sum: 1 } } },
  { $sort: { _id: 1 } },
]).forEach((t) => print(`  tipo ${t._id}: ${t.promedio.toFixed(2)} (${t.resenas} reseñas)`));
