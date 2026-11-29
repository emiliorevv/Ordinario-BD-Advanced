// Inicializa el replica set rs0 la primera vez. Es idempotente: si ya está
// inicializado no hace nada. Lo ejecuta el healthcheck de docker-compose.
//
// MONGO_RS_HOST es el host:puerto que el replica set anuncia a los clientes.
// - Local:   localhost:27017
// - Remoto:  <IP o DNS de la máquina>:27017 (escena 7 del video)

const host = process.env.MONGO_RS_HOST || "localhost:27017";

try {
  rs.status();
  print("replica set ya inicializado");
} catch (e) {
  if (e.codeName !== "NotYetInitialized") throw e;
  rs.initiate({ _id: "rs0", members: [{ _id: 0, host: host }] });
  print(`replica set rs0 inicializado con host ${host}`);
}

// El healthcheck solo pasa cuando este nodo ya es PRIMARY.
if (!db.hello().isWritablePrimary) {
  quit(1);
}
