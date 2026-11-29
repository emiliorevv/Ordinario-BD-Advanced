# NoSQL — MongoDB Atlas (Persona 2)

La base no relacional vive en **MongoDB Atlas**, cluster gratuito: MongoDB 8.0, replica set de 3 nodos, TLS y autenticación siempre activos. Ahí se conectan los tres integrantes y la app, y es la que se muestra en el video (escena 7, conexión remota).

## Correr los scripts

```bash
cp .env.example .env            # y pega tu connection string
./db/nosql/run.sh 00_verificar_conexion.js
```

| Script | Qué hace |
|---|---|
| `00_verificar_conexion.js` | Revisa replica set, versión, usuario y transacciones (commit y abort) |
| `01_create_collections.js` | Crea `resenas`, `perfiles_huesped`, `bitacora` y `stats_habitacion` con `$jsonSchema`. Se puede volver a correr. |
| `tests/01_validacion.test.js` | Prueba que los validadores aceptan y rechazan lo que deben |

Si `00_verificar_conexion.js` termina con `Transacciones: OK`, la base sirve para el proyecto.

## Configurar MongoDB Atlas (una sola vez)

1. Crea una cuenta en <https://www.mongodb.com/cloud/atlas/register>.
2. **Create cluster** → plan **Free**. Elige un proveedor y una región cercana (por ejemplo AWS `us-east-1`). Nombre: `hotel-bda`.
3. **Database Access** → **Add New Database User**:
   - Usuario `hotel_admin`, autenticación por contraseña (SCRAM).
   - Rol integrado **Atlas admin**. Solo se usa para correr los scripts de administración; la app usa otros usuarios (PR de roles).
4. **Network Access** → **Add IP Address**: agrega la IP de cada integrante. Usa `0.0.0.0/0` solo de forma temporal para grabar el video.
5. **Connect** → **Drivers** → copia el *connection string* (`mongodb+srv://...`) y pégalo en `.env` como `MONGO_ADMIN_URI`, **entre comillas**.
6. Corre `./db/nosql/run.sh 00_verificar_conexion.js`. Debe decir `(Atlas)` y `Transacciones: OK`.

Para invitar a los demás integrantes: **Project → Access Manager → Invite to Project**.

## Lo que Atlas maneja por nosotros (y cómo lo documentamos)

| Requisito de la rúbrica | Cómo se cumple en Atlas |
|---|---|
| Replica set (transacciones) | Viene de fábrica: 3 nodos |
| Autenticación | Siempre activa (SCRAM). No se puede desactivar. |
| Acceso remoto / `bindIp` | Lista de IPs permitidas en *Network Access* |
| TLS | Siempre activo en `mongodb+srv://` |
| Usuarios y roles | **Solo** desde la UI de Atlas, la Atlas CLI o la Admin API. Si se crean desde `mongosh`, Atlas los revierte. Por eso el script de roles usa la Atlas CLI. |
| Durabilidad | `w=majority` en el connection string |

## Límites del cluster gratuito

- 512 MB (datos + índices), 100 operaciones/s, 500 conexiones.
- No admite JavaScript del lado del servidor (`$where`, map-reduce).
- `mongodump` / `mongorestore` no pueden usar `--dumpDbUsersAndRoles` ni `--oplog`, ni acceder a la base `admin`.
- Atlas puede pausar el cluster tras 30 días sin conexiones.
