# NoSQL — MongoDB Atlas (Persona 2)

La base no relacional vive en **MongoDB Atlas**, cluster gratuito `ReservaPro` (proyecto `Project 0`, host `reservapro.uxsp0gh.mongodb.net`): MongoDB 8.0, replica set de 3 nodos, TLS y autenticación siempre activos. Ahí se conectan los tres integrantes y la app, y es la que se muestra en el video (escena 7, conexión remota).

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
| `02_indices.js` | Crea 8 índices (compuestos, únicos y TTL de 2 años en la bitácora; `BITACORA_TTL_DIAS=0` lo desactiva). Se puede volver a correr. |
| `tests/02_indices.test.js` | Revisa que existan los índices y que los únicos rechacen duplicados |
| `evidencia/02_explain.js` | `explain("executionStats")` sin índice y con índice de las 5 consultas frecuentes. La salida está en `evidencia/02_explain.txt`. |
| `03_usuarios_roles_atlas.sh` | Crea los 4 roles y 4 usuarios con la Atlas CLI (se corre directo, no con `run.sh`). Se puede volver a correr. |
| `tests/03_roles.test.js` | Se conecta como cada usuario y prueba lo que puede y no puede hacer |
| `04_datos_prueba.js` | 50 perfiles, 40 reseñas, 20 acumulados y 481 eventos, con los mismos ids que los datos de prueba de PostgreSQL. Se puede volver a correr. |
| `respaldo_mongo.sh` | `mongodump` de la base `hotel` a `backup/out/mongo_hotel_<fecha>.archive.gz` |
| `restaurar_mongo.sh <archivo>` | `mongorestore --drop` desde un respaldo (pide confirmación) |

Orden para una base nueva: `01` → `02` → `03` → `04`. Las pruebas usan ids desde 999001, así que no chocan con los datos de prueba.

Si `00_verificar_conexion.js` termina con `Transacciones: OK`, la base sirve para el proyecto.

Esquema completo: [DICCIONARIO.md](DICCIONARIO.md).

## Configurar MongoDB Atlas (una sola vez)

1. Crea una cuenta en <https://www.mongodb.com/cloud/atlas/register>.
2. **Create cluster** → plan **Free**. Nuestro cluster se llama `ReservaPro`.
3. **Database Access**: el usuario que crea el onboarding de Atlas (en nuestro caso `emiliorevueltas_db_user`) tiene el rol **Atlas admin**. Solo se usa para correr los scripts de administración; la app usa los usuarios por rol (ver abajo).
4. **Network Access** → **Add IP Address**: agrega la IP de cada integrante. Usa `0.0.0.0/0` solo de forma temporal para grabar el video.
5. **Connect** → **Drivers** → copia el *connection string* (`mongodb+srv://...`) y pégalo en `.env` como `MONGO_ADMIN_URI`, **entre comillas**.
6. Corre `./db/nosql/run.sh 00_verificar_conexion.js`. Debe decir `(Atlas)` y `Transacciones: OK`.

Para invitar a los demás integrantes: **Project → Access Manager → Invite to Project**.

## Roles y usuarios

```bash
atlas auth login                         # una vez, abre el navegador
./db/nosql/03_usuarios_roles_atlas.sh    # crea/actualiza roles y usuarios
./db/nosql/run.sh tests/03_roles.test.js # prueba los permisos
```

Las contraseñas se generan al azar la primera vez y se guardan **solo** en `.env` (`MONGO_PASS_*`). Quien no corra el script se las pide al admin por un canal privado.

| Usuario | Rol | `perfiles_huesped` | `resenas` | `stats_habitacion` | `bitacora` |
|---|---|---|---|---|---|
| `hotel_recepcionista` | `rol_recepcionista` | leer, crear, editar | leer, crear | leer, crear, editar | **solo insertar** |
| `hotel_gerente` | `rol_gerente` (hereda recepcionista) | + borrar | + editar, borrar | igual | insertar + **leer** |
| `hotel_auditor` | `rol_auditor` | leer | leer | leer | leer |
| `app_user` | `rol_app_servicio` (outbox) | leer, crear, editar | — | — | solo insertar |

- **La bitácora es inmutable:** ningún rol de la app puede editar ni borrar eventos, ni siquiera el gerente.
- Todos los roles tienen `listCollections` para poder navegar en Compass.
- En Atlas, una acción no permitida responde `AtlasError` (código 8000): `user is not allowed to do action [insert] on [hotel.bitacora]`. En MongoDB autogestionado sería `Unauthorized` (código 13).

## Datos de prueba: ids compartidos con PostgreSQL

Los documentos de `04_datos_prueba.js` apuntan a ids de PostgreSQL (`huesped_id`, `habitacion_id`, `reservacion_id`, `tipo_habitacion_id`). Para que esas referencias existan, **`db/sql/06_datos_prueba.sql` (Persona 1) debe insertar los datos con esta distribución**. Las tablas usan `GENERATED ALWAYS AS IDENTITY`, así que el id es el orden de inserción (1, 2, 3…).

| Tabla | Ids | Regla |
|---|---|---|
| `tipo_habitacion` | 1..4 | 1 Sencilla, 2 Doble, 3 Suite junior, 4 Suite |
| `habitacion` | 1..20 | `tipo_id = 1 + ((id - 1) % 4)` → la 1 es Sencilla, la 2 Doble, la 3 Suite junior, la 4 Suite, la 5 Sencilla… |
| `huesped` | 1..50 | Todos tienen perfil en `perfiles_huesped` |
| `empleado` | 1..3 | 1 gerente (`usuario_bd = 'hotel_gerente'`), 2 recepcionista (`'hotel_recepcionista'`), 3 auditor (`'hotel_auditor'`). Coinciden con los usuarios de Mongo y con `bitacora.usuario` |
| `reservacion` | 1..100 | `huesped_id = 1 + ((id - 1) % 50)`, `habitacion_id = 1 + ((id - 1) % 20)` |
| `reservacion.estado` | — | 1–60 `finalizada`, 61–70 `cancelada`, 71–80 `en_curso`, 81–100 `confirmada` |

Lo que depende de esto en Mongo:
- **Reseñas:** solo de reservaciones `finalizada` (1–60), y no todas reseñan (las que son múltiplo de 3 no). En total son 40.
- **Bitácora:** cada reservación tiene su historia (crear, pago, check-in, check-out o cancelación) según su estado.
- **Fechas:** el check-in aproximado de la reservación `r` es `2026-01-05 + (r - 1) × 3 días`. Cada habitación se repite cada 20 reservaciones (60 días), así que las estancias cortas no se traslapan y respetan la restricción `no_traslape`.

Si la Persona 1 prefiere otra distribución, solo hay que cambiar las 4 funciones al inicio de `04_datos_prueba.js` (`tipoDeHabitacion`, `huespedDeReservacion`, `habitacionDeReservacion`, `estadoDeReservacion`) y volver a correrlo.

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

## Respaldo y restauración

```bash
./db/nosql/respaldo_mongo.sh                                   # crea backup/out/mongo_hotel_<fecha>.archive.gz
./db/nosql/restaurar_mongo.sh backup/out/mongo_hotel_<fecha>.archive.gz
```

- El archivo trae **documentos, índices y validadores** de cada colección (probado: después de restaurar quedaron iguales).
- **No** trae usuarios ni roles, porque Atlas no permite `--dumpDbUsersAndRoles`. Se recrean con `03_usuarios_roles_atlas.sh`.
- `mongodump` lee de un nodo secundario (`--readPreference=secondary`) para no cargar al primario.
- Subirlo a la nube, programarlo y borrar respaldos viejos lo hace `backup/respaldo.py` (Persona 3), que llama a `respaldo_mongo.sh`.
