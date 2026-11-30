// Verifica que el cluster de Atlas cumple lo que necesita el proyecto:
// replica set, autenticación, versión y transacciones multi-documento.
//
//   ./db/nosql/run.sh 00_verificar_conexion.js

const nombreDb = process.env.MONGO_DB || "hotel";
const hotel = db.getSiblingDB(nombreDb);

const hello = db.hello();
const build = db.version();
const conn = db.runCommand({ connectionStatus: 1 }).authInfo;
const esAtlas = /mongodb\.net/.test(hello.me || hello.primary || "");

print(`Servidor:      ${hello.me || hello.primary} ${esAtlas ? "(Atlas)" : "(NO es Atlas)"}`);
print(`Versión:       MongoDB ${build}`);
print(`Replica set:   ${hello.setName || "NINGUNO"}`);
print(`Es primario:   ${hello.isWritablePrimary}`);
print(`Usuario:       ${conn.authenticatedUsers.map((u) => `${u.user}@${u.db}`).join(", ") || "sin autenticar"}`);

if (!hello.setName) {
  print("ERROR: no hay replica set; las transacciones no funcionarán.");
  quit(1);
}

// Transacción de prueba: dos inserts que se confirman juntos y uno que se aborta.
const coleccion = "verificacion_tx";
hotel.getCollection(coleccion).drop();
hotel.createCollection(coleccion);

const sesion = db.getMongo().startSession();
const tx = sesion.getDatabase(nombreDb).getCollection(coleccion);

sesion.withTransaction(() => {
  tx.insertOne({ paso: 1 });
  tx.insertOne({ paso: 2 });
});

sesion.startTransaction();
tx.insertOne({ paso: "abortado" });
sesion.abortTransaction();
sesion.endSession();

const total = hotel.getCollection(coleccion).countDocuments();
hotel.getCollection(coleccion).drop();

if (total !== 2) {
  print(`ERROR: se esperaban 2 documentos tras commit+abort y hay ${total}.`);
  quit(1);
}
print("Transacciones: OK (commit de 2 inserts, abort descartado)");
