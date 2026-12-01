# Hotel BDA — Sistema de reservaciones

Proyecto final de Bases de Datos Avanzadas.

| Pieza | Tecnología | Dónde vive |
|---|---|---|
| Base relacional | PostgreSQL 17 | Supabase (nube) |
| Base no relacional | MongoDB 8 | Atlas, cluster `ReservaPro` (nube) |
| Aplicación | Python + FastAPI | Tu compu: http://127.0.0.1:8000 |
| Respaldo | `pg_dump` + `mongodump` + rclone | Google Drive, carpeta "Respaldos Hotel BDA" |

## TL;DR: correr la app

Las dos bases ya están en la nube, con datos. Solo hace falta Python 3.

```bash
git clone https://github.com/emiliorevv/Ordinario-BD-Advanced.git && cd Ordinario-BD-Advanced
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # y llenar las contraseñas (pedirlas por un canal privado)
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abrir **http://127.0.0.1:8000** y entrar con un usuario de la tabla de abajo o, con `MODO_DEMO=1`, con los botones **"Entrar como … (demo)"**.

Para detener el servidor: `Ctrl+C`. Si sale `address already in use`, el puerto 8000 ya está ocupado. Cierra la otra terminal o usa `--port 8001`.

### Qué poner en `.env` para la app

| Variable | Valor |
|---|---|
| `PG_HOST` | `aws-0-us-east-2.pooler.supabase.com` (ya viene en `.env.example`) |
| `PG_PROYECTO_REF` | `eyxzucaaimpaolljkrtc` (ya viene) |
| `MONGO_HOST` | `reservapro.uxsp0gh.mongodb.net` (ya viene) |
| `MONGO_PASS_APP_USER` | contraseña del usuario de servicio de Mongo (bitácora de login y reintentos) |
| `CLAVE_RECEPCION` / `CLAVE_GERENCIA` / `CLAVE_AUDITORIA` | contraseñas de los tres roles; solo hacen falta para los botones demo |
| `MODO_DEMO` | `1` para el video (botones demo y panel "Resultado en las bases"); `0` si no |

### Usuarios

La misma contraseña sirve en PostgreSQL y en MongoDB. El login se valida contra las dos bases.

| Usuario | Rol | Qué puede hacer |
|---|---|---|
| `app_recepcion` | Recepcionista | Reservar, check-in/out, pagos, huéspedes, reseñas. No puede cancelar ni leer la bitácora |
| `app_gerencia` | Gerente | Todo lo anterior, más cancelar, cambiar tarifas, bitácora, reportes y pendientes |
| `app_auditoria` | Auditor | Solo lectura en las dos bases |

> **Cuidado:** con `MODO_DEMO=1`, cualquiera que llegue al servidor entra como gerente sin contraseña. Por eso se corre siempre con `--host 127.0.0.1`.

## Demos para el video

```bash
# Concurrencia: dos recepcionistas reservan la misma habitación a la vez; una recibe 23P01
.venv/bin/python -m app.demo_concurrencia --limpiar
.venv/bin/python -m app.demo_concurrencia --habitacion 102 --entrada 2027-02-10 --noches 3

# Respaldo remoto: respalda las dos bases y las sube a Google Drive
.venv/bin/python backup/respaldo.py

# Restaurar desde Drive (Mongo va a la base de prueba hotel_restaurada)
.venv/bin/python backup/restaurar.py --listar
.venv/bin/python backup/restaurar.py

# Reintentar lo que no llegó a MongoDB (outbox)
.venv/bin/python -m app.procesar_outbox
```

`demo_concurrencia` usa las contraseñas de `.env` (`CLAVE_RECEPCION` y `CLAVE_GERENCIA`) y necesita `MODO_DEMO=1`. Con `--pausa` de 5 s o más puede chocar con el `lock_timeout` del rol; el valor por defecto de 4 s funciona.

## Comandos por área

Estos son para administrar las bases. Para solo usar la app no hacen falta.

### Herramientas extra (macOS)

```bash
brew install libpq rclone                              # psql / pg_dump 17+ y subida a Drive
brew install mongosh mongodb-database-tools mongodb-atlas-cli
```

### PostgreSQL (Supabase): `db/sql/`, [`db/README.md`](db/README.md)

```bash
./db/aplicar.sh                  # aplica 01–06 (esquema, concurrencia, funciones, índices, roles, datos)
./db/aplicar.sh --solo-esquema   # sin datos de prueba
./db/aplicar.sh --si             # sin pedir confirmación
```

Usa `PSQL_STRING_URI` (usuario `postgres.<ref>` por el pooler) y `CLAVE_*` de `.env`. **Ya está aplicado en Supabase.** Si se reaplica sin `CLAVE_*`, los roles quedan con contraseñas aleatorias y la app deja de entrar.

### MongoDB (Atlas): `db/nosql/`, [`db/nosql/README.md`](db/nosql/README.md)

```bash
./db/nosql/run.sh 00_verificar_conexion.js       # replica set, versión y transacción de prueba
./db/nosql/run.sh 01_create_collections.js       # colecciones + validadores $jsonSchema
./db/nosql/run.sh 02_indices.js                  # índices (incluye TTL de bitácora)
./db/nosql/03_usuarios_roles_atlas.sh            # roles y usuarios (Atlas CLI; usa PASS_APP_*)
.venv/bin/python db/nosql/datos_desde_postgres.py    # datos de prueba leyendo PostgreSQL
```

Usan `MONGO_ADMIN_URI` de `.env`. Todo es idempotente: se puede volver a correr.

### Pruebas

```bash
./db/nosql/run.sh tests/01_validacion.test.js     # validadores
./db/nosql/run.sh tests/02_indices.test.js        # índices y explain
./db/nosql/run.sh tests/03_roles.test.js          # permisos de cada rol en Atlas
.venv/bin/python db/nosql/tests/04_coherencia_pg.py   # Mongo coherente con PostgreSQL
```

### Respaldo y restauración: [`backup/README.md`](backup/README.md)

```bash
.venv/bin/python backup/respaldo.py                          # PG + Mongo → Google Drive (retención 7 días)
.venv/bin/python backup/restaurar.py --listar                # respaldos en Drive
.venv/bin/python backup/restaurar.py [sello] [--pg-destino URI] [--mongo-destino base]
./db/backup/respaldo_pg.sh                                   # solo PostgreSQL, a disco local
./db/nosql/respaldo_mongo.sh                                 # solo MongoDB, a backup/out/
```

Antes del primer respaldo, una vez por compu, hay que configurar rclone con `rclone config create gdrive_hotel drive scope=drive.file`, que abre el navegador para autorizar Google. Además hace falta `PSQL_STRING_URI` en `.env`. El respaldo se corre a mano; no está programado con cron.

## Estructura

```
app/            Aplicación FastAPI (login por rol, pantallas, demo de concurrencia, outbox)
backup/         Respaldo remoto a Google Drive y restauración
db/sql/         PostgreSQL: esquema, concurrencia, funciones, índices, roles, datos, diccionario
db/nosql/       MongoDB: colecciones, índices, roles (Atlas CLI), datos, pruebas, diccionario
db/backup/      Respaldo y restauración de PostgreSQL
db/config/      Configuración de referencia de PostgreSQL (TLS, pg_hba, parámetros por rol)
planeacion_*.md Planeación del proyecto y de la aplicación
```
