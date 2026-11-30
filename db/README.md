# Cómo aplicar el esquema de PostgreSQL

## Requisitos

Hace falta el cliente `psql`. **No** hace falta instalar el servidor de PostgreSQL si usas Docker.

```bash
# macOS: solo el cliente, es mucho mas ligero que el servidor completo
brew install libpq && brew link --force libpq

# Ubuntu / Debian
sudo apt install postgresql-client
```

Si prefieres no instalar nada, el script puede usar el `psql` que ya viene dentro del contenedor de PostgreSQL con `--docker`.

## Uso

```bash
./db/aplicar.sh                      # cliente local, datos de demostracion
./db/aplicar.sh --docker hotel-pg    # psql dentro del contenedor "hotel-pg"
./db/aplicar.sh --solo-esquema       # 01 a 05, sin datos de prueba
./db/aplicar.sh --volumen            # datos masivos, para reproducir evidencia_indices.md
./db/aplicar.sh --si                 # sin pedir confirmacion
```

## Conexión

El script lee el archivo `.env` de la raíz del repositorio si existe, y usa
`PSQL_STRING_URI`:

```
PSQL_STRING_URI=postgresql://postgres:CAMBIAR@localhost:5432/hotel_bda?sslmode=prefer
```

Para empezar, copiar la plantilla y poner las credenciales reales:

```bash
cp .env.example .env
```

`.env` está en `.gitignore` y nunca se sube. La plantilla `.env.example` sí se
versiona, y es la que documenta qué variables hacen falta. Al imprimir a qué
base se va a conectar, el script **oculta la contraseña**:

```
destino: PSQL_STRING_URI postgresql://postgres:***@localhost:5432/hotel_bda?sslmode=prefer
```

Si no hay `PSQL_STRING_URI`, usa las variables de siempre:

```bash
export PGHOST=192.168.1.50 PGPORT=5432 PGUSER=postgres PGDATABASE=hotel_bda
export PGPASSWORD='...'   # o mejor, ponerla en ~/.pgpass con permisos 600
./db/aplicar.sh
```

Con `--docker` se ignora la URI y se usa el socket local del contenedor, porque
ahí el destino es, por definición, la base de ese contenedor.

### Las contraseñas de los roles no están en el repositorio

`05_usuarios_roles.sql` **no** trae las contraseñas escritas. Las recibe como
variables de psql, y `aplicar.sh` las toma del `.env`:

```
CLAVE_RECEPCION=...
CLAVE_GERENCIA=...
CLAVE_AUDITORIA=...
```

Si alguna viene vacía, el script **no** usa un valor por omisión conocido:
asigna una contraseña aleatoria de 64 caracteres que no se imprime en ningún
lado, de modo que ese rol queda inservible en lugar de quedar abierto con una
clave que cualquiera puede leer en GitHub. Al terminar avisa cuáles quedaron
así:

```
AVISO sin clave en el .env: app_recepcion, app_gerencia, app_auditoria
      Se les asigno una clave aleatoria irrecuperable: esos roles NO
      pueden conectarse. Definir CLAVE_RECEPCION, CLAVE_GERENCIA y
      CLAVE_AUDITORIA en el .env, o ponerlas con ALTER ROLE.
```

Esto importa porque la base puede estar expuesta a internet. Con una clave
escrita en el script, cualquiera con el enlace del repositorio podría
conectarse.

### Correr contra una base gestionada (Supabase, RDS, Cloud SQL)

Los scripts funcionan en un entorno donde el usuario **no** es superusuario,
pero hacen falta dos permisos que el superusuario se salta:

```sql
GRANT hotel_owner TO CURRENT_USER;
GRANT USAGE, CREATE ON SCHEMA public TO hotel_owner;
```

Los dos están en `05_usuarios_roles.sql`. El primero es porque desde
PostgreSQL 16 ceder la propiedad de una tabla exige poder hacer `SET ROLE` al
rol destino; el segundo porque al cambiar de dueño PostgreSQL verifica que el
*nuevo* dueño tenga `CREATE` en el esquema.

Lo que **no** se puede aplicar en una base gestionada es `config/pg_hba.conf`
ni `config/postgresql-hotel.conf`: ahí el servidor no es tuyo. Esa parte se
demuestra con el PostgreSQL en Docker.

Los scripts de `backup/` no leen el `.env`: usan `PGHOST`, `PGUSER` y
`PGDATABASE` porque corren en el servidor, donde lo normal es combinarlas con
`~/.pgpass`.

Salida de una corrida correcta:

```
  01_create_database.sql             ok (0s)
  02_concurrencia.sql                ok (0s)
  03_procedimientos.sql              ok (0s)
  04_indices.sql                     ok (0s)
  05_usuarios_roles.sql              ok (0s)
  parametros_por_rol.sql             ok (0s)
  06_datos_prueba.sql                ok (1s)

listo en 1s

    tabla    | count
-------------+-------
 habitacion  |    20
 huesped     |    50
 reservacion |    95
 pago        |    87
```

Si un script falla, se detiene ahí, dice en cuál fue, muestra el error y termina con código 1. No sigue con los pasos siguientes.

## Levantar PostgreSQL en Docker para probar

```bash
docker run -d --name hotel-pg \
  -e POSTGRES_PASSWORD=test -e POSTGRES_DB=hotel_bda \
  -p 5432:5432 postgres:16

./db/aplicar.sh --docker hotel-pg
```

Para la configuración de conexión remota, SSL y respaldo, ver `config/README.md`.

## El orden importa

| Paso | Por qué va ahí |
|---|---|
| `01_create_database.sql` | Tablas, tipos y restricciones. Todo lo demás depende de esto |
| `02_concurrencia.sql` | El `EXCLUDE` constraint y los triggers necesitan las tablas creadas |
| `03_procedimientos.sql` | Las funciones referencian tablas y tipos |
| `04_indices.sql` | Después de las tablas; antes de `05` para que los índices queden con el dueño correcto |
| `05_usuarios_roles.sql` | Los `GRANT` necesitan que existan las tablas **y** las funciones |
| `parametros_por_rol.sql` | Los `ALTER ROLE` necesitan que los roles existan |
| `06_datos_prueba.sql` | Usa `fn_precio_vigente()` de `03`, así que va al final |

## Esto no son migraciones incrementales

Importa tenerlo claro, porque el nombre engaña.

Los seis scripts **reconstruyen** el esquema: `01` arranca con `DROP TABLE ... CASCADE` de las ocho tablas y `06` hace `TRUNCATE`. Correrlos es volver a cero, no aplicar un cambio encima de lo que ya hay. Son idempotentes en el sentido de que puedes correrlos cuantas veces quieras y siempre llegas al mismo estado, pero el precio es que **se pierden los datos**.

Para este proyecto eso está bien y es lo más simple:

- En local, si alguien cambia el esquema, los demás corren `./db/aplicar.sh` y en un segundo tienen el esquema nuevo con datos de prueba frescos.
- Para la evidencia de índices hace falta justamente poder reconstruir con otro volumen.

**Cuándo deja de servir:** cuando en el servidor de la demostración haya datos que quieras conservar. A partir de ese momento, volver a correr `01` destruye la demostración. Si llegamos a ese punto, lo que se hace es:

1. Crear `db/sql/migraciones/` con archivos incrementales con fecha, por ejemplo `2026-12-05_agregar_descuento_a_reservacion.sql`, que solo contengan `ALTER TABLE` y nunca `DROP`.
2. Llevar una tabla `schema_version` que registre qué archivos ya se aplicaron, para no repetirlos.
3. Seguir manteniendo `01`–`06` como la forma de construir una base nueva desde cero.

Las dos cosas conviven: los scripts numerados describen el estado final y sirven para montar un entorno limpio; las migraciones llevan una base existente de un estado al siguiente.

Mientras el esquema siga cambiando y nadie dependa de datos guardados, `aplicar.sh` es suficiente y más sencillo.
