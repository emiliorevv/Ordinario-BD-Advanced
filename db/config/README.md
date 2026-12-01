# Conexión remota, seguridad y respaldo — PostgreSQL

Todo lo de este documento está probado contra PostgreSQL 16. Los resultados citados son salidas reales, no ejemplos.

## Archivos

| Archivo | Qué es |
|---|---|
| `postgresql-hotel.conf` | Parámetros del servidor: escucha remota, SSL, afinación del planner, registro |
| `pg_hba.conf` | Reglas de autenticación: quién se puede conectar, desde dónde y cómo |
| `parametros_por_rol.sql` | Tiempos límite por rol, se corre después de `05_usuarios_roles.sql` |
| `../backup/respaldo_pg.sh` | Respaldo con `pg_dump` + `pg_dumpall`, verificación y retención |
| `../backup/restaurar_pg.sh` | Restauración completa |

## 1. Generar el certificado TLS

Para la demostración basta uno autofirmado. En producción se usaría uno de una autoridad reconocida.

```bash
cd "$(psql -U postgres -t -A -c 'SHOW data_directory')"
openssl req -new -x509 -days 365 -nodes -text \
  -out server.crt -keyout server.key -subj '/CN=hotel-bda.local'
chmod 600 server.key
chown postgres:postgres server.crt server.key
```

El `chmod 600` no es opcional: PostgreSQL **se niega a arrancar** si la llave privada tiene permisos más abiertos.

## 2. Aplicar la configuración

```bash
DATA="$(psql -U postgres -t -A -c 'SHOW data_directory')"
cp postgresql-hotel.conf "$DATA/"
echo "include = 'postgresql-hotel.conf'" >> "$DATA/postgresql.conf"
cp pg_hba.conf "$DATA/"
```

Ajustar el rango de red del `pg_hba.conf` al de la red real antes de copiarlo. Como está, acepta `192.168.0.0/16`.

Reiniciar, porque `listen_addresses` y `ssl` no se recargan en caliente:

```bash
sudo systemctl restart postgresql
psql -U postgres -c "SELECT name, setting FROM pg_settings
  WHERE name IN ('ssl','listen_addresses','password_encryption','random_page_cost');"
```

Los cambios solo al `pg_hba.conf` sí se aplican con `SELECT pg_reload_conf();`.

Después, los tiempos límite por rol:

```bash
psql -U postgres -d hotel_bda -f parametros_por_rol.sql
```

## 3. Qué hace cada parte

### `postgresql-hotel.conf`

| Parámetro | Valor | Por qué |
|---|---|---|
| `listen_addresses` | `'*'` | Sin esto solo acepta conexiones locales. Es el requisito de conexión remota |
| `ssl` | `on` | Habilita TLS. Sin él, `hostssl` en el `pg_hba` rechaza todo |
| `password_encryption` | `scram-sha-256` | Algoritmo con el que se guardan las contraseñas nuevas. `md5` está obsoleto |
| `random_page_cost` | `1.1` | El valor por omisión (4.0) asume disco mecánico y desalienta el uso de índices |
| `effective_cache_size` | `3GB` | No reserva memoria; le dice al planner cuánta caché puede suponer |
| `log_connections` / `log_disconnections` | `on` | Rastro de quién entró y cuándo |
| `log_statement` | `'ddl'` | Registra cambios de esquema, no el tráfico normal |
| `log_min_duration_statement` | `500` | Registra solo las consultas de más de medio segundo |
| `log_lock_waits` | `on` | Deja rastro de las esperas por bloqueo, útil para la demostración de concurrencia |
| `deadlock_timeout` | `1s` | Cuánto espera antes de buscar un abrazo mortal |

### `pg_hba.conf`

Las reglas se evalúan **en orden y gana la primera que coincide**, por eso las de rechazo van al final.

```
local       all         postgres                                peer
hostssl     hotel_bda   app_recepcion       192.168.0.0/16      scram-sha-256
hostssl     hotel_bda   app_gerencia        192.168.0.0/16      scram-sha-256
hostssl     hotel_bda   app_auditoria       192.168.0.0/16      scram-sha-256
hostssl     all         postgres            192.168.0.0/16      scram-sha-256
host        all         all                 0.0.0.0/0           reject
host        all         all                 ::/0                reject
```

- `hostssl` en lugar de `host` es la pieza clave: **obliga** a TLS. Con `host`, un cliente podría conectarse en texto claro.
- Los tres usuarios de la aplicación solo pueden entrar a `hotel_bda`, no a `postgres` ni a `template1`.
- `postgres` sí necesita `all` en la base, porque `pg_dumpall` y la restauración se conectan a bases de mantenimiento.
- `peer` en la línea `local` exige que el usuario del sistema operativo coincida con el de la base. No hay ningún `trust` en el archivo.

### `parametros_por_rol.sql`

Los tiempos límite se ponen por rol y no globalmente, porque un `statement_timeout` global rompería el respaldo y las cargas masivas.

| Rol | Ajustes |
|---|---|
| `app_recepcion` | `statement_timeout=30s`, `lock_timeout=5s`, `idle_in_transaction_session_timeout=60s` |
| `app_gerencia` | Los mismos, más holgados, porque corre reportes |
| `app_auditoria` | `statement_timeout=300s` y `default_transaction_read_only=on` |

`lock_timeout=5s` importa para la concurrencia: si un recepcionista queda esperando el bloqueo de una habitación, falla en 5 segundos con un error claro en lugar de dejar la pantalla congelada. Y `default_transaction_read_only` en el auditor es una segunda barrera: aunque algún día se le otorgara permiso de escritura por error, sus transacciones siguen siendo de solo lectura.

## 4. Pruebas de conexión remota

Resultados reales contra el servidor configurado:

```
$ psql "host=172.17.0.3 dbname=hotel_bda user=app_recepcion sslmode=require"
 conectado como app_recepcion
 cifrado: TLSv1.3, TLS_AES_256_GCM_SHA384
```

```
$ psql "host=... user=app_recepcion sslmode=disable"
FATAL:  pg_hba.conf rejects connection for host "...", user "app_recepcion",
        database "hotel_bda", no encryption
```

```
$ PGPASSWORD=equivocada psql "host=... user=app_recepcion sslmode=require"
FATAL:  password authentication failed for user "app_recepcion"
```

```
$ psql "host=... dbname=postgres user=postgres sslmode=require"
FATAL:  pg_hba.conf rejects connection for host "...", user "postgres",
        database "postgres", SSL encryption
```

La segunda es la que vale la pena mostrar en el video: el mismo usuario con la misma contraseña es rechazado por no cifrar.

Para confirmar el cifrado de una sesión ya abierta:

```sql
SELECT ssl, version, cipher FROM pg_stat_ssl WHERE pid = pg_backend_pid();
```

## 5. Respaldo

```bash
export PGHOST=192.168.1.50 PGUSER=postgres PGDATABASE=hotel_bda
export DIR_RESPALDOS=/var/respaldos/hotel DIAS_RETENCION=7
./db/backup/respaldo_pg.sh
```

Genera dos archivos por corrida:

| Archivo | Contenido |
|---|---|
| `hotel_bda_AAAAMMDD_HHMMSS.dump` | Esquema y datos, formato `custom` comprimido |
| `globales_AAAAMMDD_HHMMSS.sql` | Roles, pertenencias y permisos |

**Los dos son necesarios.** `pg_dump` no incluye los roles, y como las tablas pertenecen a `hotel_owner`, restaurar solo el `.dump` falla. Por eso el script corre también `pg_dumpall --globals-only`.

El script verifica el archivo con `pg_restore --list` antes de darlo por bueno, y si sale corrupto lo borra y termina con error en lugar de dejar un respaldo inservible. Salida real:

```
2026-11-30 01:16:07 INICIO respaldo de hotel_bda en 172.17.0.3:5432
2026-11-30 01:16:07 globales (roles y permisos) -> globales_20261130_011607.sql
2026-11-30 01:16:07 datos -> hotel_bda_20261130_011607.dump (60K, 112 objetos) verificado
2026-11-30 01:16:07 retencion: 0 respaldo(s) de mas de 7 dias eliminados
2026-11-30 01:16:07 FIN respaldo correcto
```

Se programa con cron (diario a las 2:30):

```cron
30 2 * * * PGHOST=192.168.1.50 PGUSER=postgres PGDATABASE=hotel_bda \
           DIR_RESPALDOS=/var/respaldos/hotel \
           /ruta/db/backup/respaldo_pg.sh >> /var/log/respaldo_hotel.log 2>&1
```

La contraseña no va en el cron: se pone en `~/.pgpass` con permisos `600`, con el formato `host:puerto:base:usuario:clave`.

La subida a Google Drive, la verificación y la retención remota las hace `backup/respaldo.py`, que llama a este script con `PG_ESQUEMAS=public` (ver `backup/README.md`).

## 6. Restauración

```bash
./db/backup/restaurar_pg.sh /var/respaldos/hotel/hotel_bda_20261130_011607.dump
```

Encuentra el archivo de globales por el sello de tiempo, restaura primero los roles, crea la base si no existe y luego restaura los datos con `pg_restore --clean --if-exists`.

Probado borrando la base **y los siete roles** antes de restaurar. Al terminar:

| Verificación | Resultado |
|---|---|
| Conteo de filas | `habitacion` 20, `huesped` 50, `reservacion` 95, `pago` 87 — idéntico al origen |
| Dueño de las tablas | `hotel_owner` |
| Funciones `SECURITY DEFINER` | 7 |
| Índices `ix_*` | 10 |
| `EXCLUDE` constraint | presente y **sigue rechazando traslapes** |
| Triggers | 4 |
| Tiempos límite por rol | `statement_timeout=30s, lock_timeout=5s, idle_in_transaction_session_timeout=60s` |

### Las contraseñas no se restauran

El respaldo usa `--no-role-passwords` a propósito, para no guardar los hashes de contraseña en un archivo que acaba en la nube. La consecuencia es que los roles se restauran **sin contraseña** y no pueden conectarse hasta que se repongan:

```
ATENCION los respaldos se generan con --no-role-passwords, asi que estos
         roles quedaron SIN contrasena y no podran conectarse:
           app_auditoria app_gerencia
         Reponerlas desde el .env antes de levantar la aplicacion:
           ALTER ROLE app_auditoria PASSWORD '<clave del .env>';
```

El script detecta esta situación y la reporta al final, con el `ALTER ROLE` listo para cada rol afectado. Verificado: tras reponer la clave, el login funciona y `reservar()` opera con normalidad.

## 7. Dos errores que encontramos al probar esto

Quedan documentados porque son los que cuestan horas si aparecen el día de la entrega.

**`REVOKE ALL ON SCHEMA public FROM PUBLIC` rompe las llaves foráneas.** Las verificaciones de integridad referencial corren con el **dueño de la tabla**, no con el usuario conectado. Al quitarle `USAGE` a `PUBLIC`, `hotel_owner` se queda sin acceso al esquema y cualquier `INSERT` con FK falla con `permission denied for schema public`. La solución es el `GRANT USAGE ON SCHEMA public TO hotel_owner` que está en `05_usuarios_roles.sql`.

**`pg_restore --role=hotel_owner` no puede crear extensiones.** Fuerza un `SET ROLE` a un rol sin privilegio de `CREATE` sobre la base nueva, y la restauración muere en `CREATE EXTENSION btree_gist`. Lo correcto es restaurar como superusuario después de haber restaurado los globales: el propio respaldo trae los `ALTER ... OWNER TO hotel_owner` y repone la propiedad solo.
