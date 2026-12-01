# Respaldo remoto (PostgreSQL + MongoDB → Google Drive)

| Archivo | Qué hace |
|---|---|
| `respaldo.py` | Respalda las dos bases, sube a Google Drive, verifica la subida y borra los respaldos viejos |
| `restaurar.py` | Baja un respaldo de Drive, comprueba el SHA-256 de cada archivo y lo restaura |
| `../db/backup/respaldo_pg.sh` | `pg_dump -Fc` + `pg_dumpall --globals-only`, con verificación del archivo (lo llama `respaldo.py`) |
| `../db/nosql/respaldo_mongo.sh` | `mongodump --gzip --archive` de Atlas (lo llama `respaldo.py`) |

## Diseño

```
cron (diario 02:30)
   └─ backup/respaldo.py
        ├─ respaldo_pg.sh    → Supabase (pooler, usuario postgres.<ref>)  → postgres_<sello>.dump + globales_<sello>.sql
        ├─ respaldo_mongo.sh → Atlas (lee del secundario)                 → mongo_hotel_<sello>.archive.gz
        ├─ manifiesto.json   (bytes + SHA-256 de cada archivo, extensiones de PG)
        ├─ rclone copy  → Google Drive: "Respaldos Hotel BDA/<sello>/"
        ├─ rclone check --one-way  (todo lo local está en Drive con el mismo hash)
        └─ retención: borra carpetas de más de DIAS_RETENCION días (Drive y local)
```

Cada corrida es una carpeta con fecha (`AAAAMMDD_HHMMSS`) y se registra en `backup/out/respaldo.log`. Si cualquier paso falla, el script termina con código 1 y la línea `ERROR …` queda en el log.

### Por qué así

- **Respaldo lógico** (`pg_dump`, `mongodump`) y no copia de archivos. Las dos bases son servicios gestionados (Supabase y Atlas), así que no hay acceso al disco del servidor. Además, un respaldo lógico se puede restaurar en otra versión u otro proveedor.
- **Fuera del proveedor.** Supabase y Atlas tienen sus propios respaldos, pero si se pierde la cuenta o el proyecto se pierden también. Google Drive es otro proveedor, otra cuenta y otra región: es una copia realmente remota.
- **Consistente mientras la app escribe.**
  - `pg_dump` lee todo en una sola transacción `REPEATABLE READ`.
  - `mongodump` lee del secundario (`--readPreference=secondary`) para no cargar al primario.
- **Verificado en tres puntos.**
  - **Al crearlo:** `pg_restore --list` revisa que el `.dump` no esté corrupto.
  - **Al subirlo:** `rclone check` compara tamaño y hash contra Drive.
  - **Al restaurarlo:** `restaurar.py` compara el SHA-256 con el manifiesto antes de tocar una base.
- **Solo el esquema `public` de PostgreSQL.** Los esquemas `auth`, `storage`, etc. son internos de Supabase y no se pueden restaurar en otro servidor. Las extensiones que usa el esquema (`btree_gist` para el `EXCLUDE` de reservaciones y `pg_trgm` para buscar huéspedes) se anotan en el manifiesto, y `restaurar.py` las crea antes de restaurar.
- **Sin contraseñas en los archivos ni en la línea de comandos.**
  - **En los archivos:** los globales se respaldan con `--no-role-passwords`, y las contraseñas viven solo en `.env`.
  - **En la línea de comandos:** `respaldo.py` pasa la conexión de PostgreSQL por variables `PG*`, no como argumento, así que no aparece en `ps`.
- **Acceso mínimo a Drive.** rclone se autorizó con el permiso `drive.file`: solo ve los archivos que él mismo crea, no el resto del Drive.
- **Retención de 7 días** (`DIAS_RETENCION`). Alcanza para volver a un día anterior a un error sin llenar el Drive. Cada respaldo pesa unos 85 KB.

## Requisitos (una vez por computadora)

```bash
brew install rclone libpq            # libpq trae pg_dump 17+, el de Supabase es 17
brew install mongodb-database-tools  # mongodump / mongorestore
rclone config create gdrive_hotel drive scope=drive.file   # abre el navegador para autorizar Google
```

En `.env` se necesitan `PSQL_STRING_URI` (usuario `postgres` de Supabase por el pooler) y `MONGO_ADMIN_URI`. Opcionales:

- `RCLONE_DESTINO`: por defecto `gdrive_hotel:Respaldos Hotel BDA`.
- `DIAS_RETENCION`: por defecto 7.
- `PG_ESQUEMAS`: por defecto `public`.

## Uso

```bash
.venv/bin/python backup/respaldo.py
```

Salida real (30/11/2026):

```
2026-11-30 19:25:53 INICIO respaldo 20261130_192553
2026-11-30 19:25:53 PostgreSQL: postgres.eyxzucaaimpaolljkrtc@aws-0-us-east-2.pooler.supabase.com (pg_dump (PostgreSQL) 19.0)
2026-11-30 19:26:05 PostgreSQL OK -> postgres_20261130_192553.dump
2026-11-30 19:26:06 PostgreSQL extensiones: btree_gist, pg_trgm
2026-11-30 19:26:09 MongoDB OK -> mongo_hotel_20261130_192553.archive.gz
2026-11-30 19:26:33 Drive OK -> gdrive_hotel:Respaldos Hotel BDA/20261130_192553
2026-11-30 19:26:34 Retención 7 días: 0 en Drive y 0 locales eliminados
2026-11-30 19:26:34 FIN respaldo correcto (3 archivos, 85 KB)
```

### Programarlo (cron)

```bash
crontab -e
```

```
30 2 * * * cd /ruta/a/Ordinario-BD-Advanced && .venv/bin/python backup/respaldo.py >> backup/out/cron.log 2>&1
```

En macOS, cron necesita *Acceso total al disco* (Ajustes del Sistema → Privacidad y seguridad) si el repo está en `Documents`. En Windows se usa el Programador de tareas con la misma línea.

## Restaurar

```bash
.venv/bin/python backup/restaurar.py --listar                 # respaldos que hay en Drive
.venv/bin/python backup/restaurar.py                          # el más reciente
.venv/bin/python backup/restaurar.py 20261130_192553 --pg-destino "postgresql://postgres@127.0.0.1:5499/hotel_restaurada"
```

- **MongoDB** se restaura por defecto en la base **`hotel_restaurada`**, no en `hotel`, para poder comprobar un respaldo sin tocar la base real. Con `--mongo-destino hotel` se reemplaza la real, y pide confirmación.
- **PostgreSQL** solo se verifica (`pg_restore --list`) a menos que se pase `--pg-destino`. En ese caso crea las extensiones, restaura con `pg_restore --clean --exit-on-error` y muestra los conteos.
- Para no tener que confirmar a mano: `CONFIRMAR=si`.

Prueba real: se restauró el respaldo `20261130_192553`, bajado de Drive, en un PostgreSQL 17 local vacío y en `hotel_restaurada` de Atlas.

| Base | Resultado |
|---|---|
| PostgreSQL | `tipo_habitacion` 6, `habitacion` 20, `huesped` 50, `reservacion` 97, `pago` 89, y la restricción `no_traslape` presente |
| MongoDB | `bitacora` 446, `perfiles_huesped` 50, `resenas` 24, `stats_habitacion` 18 |
