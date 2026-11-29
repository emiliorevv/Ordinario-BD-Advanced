# NoSQL — MongoDB (Persona 2)

| Entorno | Dónde | Para qué |
|---|---|---|
| **Desarrollo** | Docker local (`docker-compose.yml`), MongoDB 8.0 replica set `rs0` | Probar scripts sin gastar el límite de Atlas |
| **Producción / video** | **MongoDB Atlas**, cluster gratuito (MongoDB 8.0, replica set de 3 nodos, TLS) | Conexión remota desde la app (escena 7) |

Los scripts `nosql/*.js` corren igual en los dos entornos. Solo cambia `MONGO_ADMIN_URI` en `.env`.

## Correr los scripts

```bash
cp .env.example .env            # y llena los valores
./nosql/run.sh 00_verificar_conexion.js
```

| Script | Qué hace |
|---|---|
| `00_verificar_conexion.js` | Revisa replica set, versión, usuario y transacciones |
| `01_create_collections.js` | Crea `resenas`, `perfiles_huesped`, `bitacora` y `stats_habitacion` con `$jsonSchema`. Se puede volver a correr. |
| `tests/01_validacion.test.js` | Prueba que los validadores aceptan y rechazan lo que deben |

`00_verificar_conexion.js` muestra el servidor, la versión, el replica set y el usuario. También corre una transacción de prueba (commit y abort). Si termina con `Transacciones: OK`, la base sirve para el proyecto.

## Configurar MongoDB Atlas (una sola vez)

1. Crea una cuenta en <https://www.mongodb.com/cloud/atlas/register>.
2. **Create cluster** → plan **Free**. Elige un proveedor y una región cercana (por ejemplo AWS `us-east-1`). Nombre: `hotel-bda`.
3. **Database Access** → **Add New Database User**:
   - Usuario `hotel_admin`, autenticación por contraseña (SCRAM).
   - Rol integrado **Atlas admin**. Solo se usa para correr los scripts de administración; la app usa otros usuarios (PR de roles).
4. **Network Access** → **Add IP Address**: agrega la IP de cada integrante. Usa `0.0.0.0/0` solo de forma temporal para grabar el video.
5. **Connect** → **Drivers** → copia el *connection string* (`mongodb+srv://...`) y pégalo en `.env` como `MONGO_ADMIN_URI`, **entre comillas**.
6. Corre `./nosql/run.sh 00_verificar_conexion.js`. Debe decir `(Atlas)` y `Transacciones: OK`.

## Diferencias de Atlas que afectan al proyecto

| Tema | Local (Docker) | Atlas (cluster gratuito) |
|---|---|---|
| Usuarios y roles | `createRole` / `createUser` desde `mongosh` | **Solo** desde la UI de Atlas, la Atlas CLI o la Admin API. Si se crean desde `mongosh`, Atlas los revierte. Tendremos un script para cada caso. |
| `authorization` / `bindIp` | En `nosql/config/mongod.conf` | Siempre activo. El acceso se controla con la lista de IPs (*Network Access*). |
| TLS | No | Siempre activo |
| `mongodump` / `mongorestore` | Completo | No se puede usar `--dumpDbUsersAndRoles` ni `--oplog`, ni acceder a la base `admin` |
| Límites | Los de tu máquina | 512 MB, 100 operaciones/s, 500 conexiones, sin `$where` ni map-reduce |
| Inactividad | — | Atlas puede pausar el cluster tras 30 días sin conexiones |
