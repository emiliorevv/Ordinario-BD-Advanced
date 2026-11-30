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
| `datos_desde_postgres.py` | Genera perfiles, reseñas, acumulados y bitácora **leyendo PostgreSQL**, así las referencias siempre existen. Se puede volver a correr. |
| `tests/04_coherencia_pg.py` | Revisa que toda referencia de Mongo exista en PostgreSQL y que se cumpla la regla 6 |
| `respaldo_mongo.sh` | `mongodump` de la base `hotel` a `backup/out/mongo_hotel_<fecha>.archive.gz` |
| `restaurar_mongo.sh <archivo>` | `mongorestore --drop` desde un respaldo (pide confirmación) |

Orden para una base nueva: `01` → `02` → `03` → `datos_desde_postgres.py` (después de cargar `db/sql/06_datos_prueba.sql`). Las pruebas usan ids desde 999001, así que no chocan con los datos de prueba.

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

Los usuarios `app_recepcion`, `app_gerencia` y `app_auditoria` se llaman **igual que en PostgreSQL** (`db/sql/05_usuarios_roles.sql`) y usan **la misma contraseña** (`PASS_APP_*` en `.env`). Así el login de la app pide una sola credencial y con ella se conecta a las dos bases. Si cambia la contraseña en PostgreSQL, se actualiza `PASS_APP_*` y se vuelve a correr el script. `app_user` solo existe en Mongo (`MONGO_PASS_APP_USER`). Las contraseñas viven **solo** en `.env` y se comparten por un canal privado.

| Usuario | Rol | `perfiles_huesped` | `resenas` | `stats_habitacion` | `bitacora` |
|---|---|---|---|---|---|
| `app_recepcion` | `rol_recepcionista` | leer, crear, editar | leer, crear | leer, crear, editar | **solo insertar** |
| `app_gerencia` | `rol_gerente` (hereda recepcionista) | + borrar | + editar, borrar | igual | insertar + **leer** |
| `app_auditoria` | `rol_auditor` | leer | leer | leer | leer |
| `app_user` | `rol_app_servicio` (outbox) | leer, crear, editar | — | — | solo insertar |

- **La bitácora es inmutable:** ningún rol de la app puede editar ni borrar eventos, ni siquiera el gerente.
- Todos los roles tienen `listCollections` para poder navegar en Compass.
- En Atlas, una acción no permitida responde `AtlasError` (código 8000): `user is not allowed to do action [insert] on [hotel.bitacora]`. En MongoDB autogestionado sería `Unauthorized` (código 13).

## Datos de prueba: se generan desde PostgreSQL

Los documentos de Mongo apuntan a ids de PostgreSQL (`huesped_id`, `habitacion_id`, `reservacion_id`, `tipo_habitacion_id`). Para que esas referencias **siempre** existan, `datos_desde_postgres.py` lee PostgreSQL (solo `SELECT`, en una transacción `REPEATABLE READ READ ONLY`) y genera los documentos a partir de esos datos:

| Colección | Qué genera |
|---|---|
| `perfiles_huesped` | Uno por cada huésped de PG, con estructura variable |
| `resenas` | Solo de reservaciones `finalizada` (regla 6); ~2 de cada 3 reseñan. La calificación depende del tipo de habitación |
| `stats_habitacion` | Acumulados coherentes con las reseñas |
| `bitacora` | Alta de cada huésped y perfil; creación, pagos, check-in y check-out de cada reservación, con el `usuario_bd` real del empleado que la atendió |

No hay que acordar ids con la Persona 1: si cambia `06_datos_prueba.sql` o se vuelve a correr otro día (usa `CURRENT_DATE`), basta con volver a correr el script.

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r db/nosql/requirements.txt   # una vez
.venv/bin/python db/nosql/datos_desde_postgres.py
.venv/bin/python db/nosql/tests/04_coherencia_pg.py
```

Necesita en `.env` la variable `PG_LECTURA_URI`: una conexión de **solo lectura** a PostgreSQL, por ejemplo el usuario `app_auditoria` de Supabase.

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
