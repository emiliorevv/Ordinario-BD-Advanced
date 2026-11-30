# Proyecto Final — Bases de Datos Avanzadas
## Sistema de Reservaciones de Hotel

**Profesor:** Fernando de Jesús Martínez Chacón · **Periodo:** 202660 · **Valor:** 100 pts

| Entregable | Puntos |
|---|---|
| Documentación y diseño (PDF) | 25 |
| Código fuente (SQL, NoSQL, usuarios/roles, aplicación) | 50 |
| Video de funcionalidad | 25 |

---

## 1. Visión general

Sistema para que un hotel gestione habitaciones, huéspedes, reservaciones y pagos. Además guarda reseñas, preferencias de huéspedes y una bitácora de auditoría.

| Capa | Tecnología | Qué guarda |
|---|---|---|
| Relacional | **PostgreSQL 16** | Habitaciones, tipos, tarifas, huéspedes, reservaciones, pagos, empleados |
| No relacional | **MongoDB 7** (replica set o Atlas) | Reseñas, perfil/preferencias del huésped, bitácora de eventos |
| Aplicación | **Python 3.12** + FastAPI (web) o Streamlit | Interfaz para consultar y actualizar ambas bases |
| Respaldo | Script Python + `pg_dump` / `mongodump` → nube (S3 o Google Drive) | Respaldos automáticos remotos |

**Por qué dos bases:** los datos de dinero y disponibilidad necesitan integridad estricta (ACID, llaves foráneas, constraints), así que van en SQL. Las reseñas, preferencias y logs tienen una estructura variable y crecen rápido, así que van en documentos.

### Reglas de negocio (base para la documentación)
1. Una habitación **no puede tener dos reservaciones activas con fechas traslapadas**.
2. Una reservación solo se confirma si el pago inicial se registra; si el pago falla, no existe la reservación.
3. `check_out` debe ser mayor que `check_in`.
4. El precio se toma de la tarifa vigente al momento de reservar y se guarda en la reservación (no cambia aunque luego cambie la tarifa).
5. Solo el gerente puede modificar tarifas y cancelar reservaciones pagadas.
6. Solo puede reseñar un huésped con una reservación en estado `finalizada`.
7. Toda operación de escritura queda en la bitácora (MongoDB).

### Roles de usuario del sistema
| Rol | Puede |
|---|---|
| `recepcionista` | Crear/consultar reservaciones, registrar huéspedes y pagos, hacer check-in/out |
| `gerente` | Todo lo anterior + tarifas, cancelaciones, reportes |
| `auditor` | Solo lectura en todo, incluida la bitácora |

---

## 2. Reparto de tareas

### 👤 Persona 1 — Experto en Base de Datos Relacional (PostgreSQL)

**Diseño**
- [ ] Modelo entidad-relación: `tipo_habitacion`, `habitacion`, `tarifa`, `huesped`, `empleado`, `reservacion`, `pago`.
- [ ] Normalización hasta 3FN y su justificación en la documentación.
- [ ] Diccionario de datos de las tablas (campo, tipo, nulo, PK/FK, descripción, restricciones).

**Código (`/sql`)**
- [ ] `01_create_database.sql`: tablas, PK, FK, CHECKs, extensión `btree_gist`.
- [ ] `02_concurrencia.sql`: exclusion constraint contra reservas traslapadas, columna `version` en `tarifa`.
- [ ] `03_procedimientos.sql`: función `reservar(...)`, que es el contrato con la Persona 3 (sección 4).
- [ ] `04_indices.sql`: índices para las consultas frecuentes, con evidencia de `EXPLAIN ANALYZE` antes y después.
- [ ] `05_usuarios_roles.sql`: roles `rol_recepcionista`, `rol_gerente`, `rol_auditor`, usuario `app_user`, `GRANT/REVOKE`.
- [ ] `06_datos_prueba.sql`: unos 20 cuartos, 50 huéspedes y 100 reservas.

**Infraestructura**
- [ ] Conexión remota: `listen_addresses`, `pg_hba.conf` con `scram-sha-256`, SSL activado.
- [ ] Respaldo: comando `pg_dump -Fc` y prueba de restauración con `pg_restore`.

---

### 👤 Persona 2 — Experto en Base de Datos No Relacional (MongoDB)

**Diseño**
- [ ] Colecciones:
  - `resenas`: `{ reservacion_id, huesped_id, habitacion_id, calificacion, comentario, fotos[], fecha }`
  - `perfiles_huesped`: `{ huesped_id, preferencias: {...}, alergias[], notas[], version }`
  - `bitacora`: `{ usuario, rol, accion, entidad, entidad_id, antes, despues, timestamp }`
- [ ] Justificar embebido vs referencia (por ejemplo, `huesped_id` es una referencia a PostgreSQL).
- [ ] Diccionario de datos de las colecciones.

**Código (`/nosql`)**
- [ ] `01_create_collections.js`: colecciones con validación `$jsonSchema`.
- [ ] `02_indices.js`: índices compuestos (`{habitacion_id:1, fecha:-1}`), TTL opcional en bitácora, evidencia con `.explain("executionStats")`.
- [ ] `03_usuarios_roles.js`: `createRole` / `createUser` para los tres roles + `app_user`. El auditor tiene solo `find`.
- [x] `datos_desde_postgres.py`: datos de prueba generados leyendo PostgreSQL (reemplaza a `04_datos_prueba.js`).

**Infraestructura**
- [ ] **Replica set obligatorio** (aunque sea de un nodo) o usar MongoDB Atlas. Sin replica set, **MongoDB no permite transacciones**.
- [ ] Autenticación activada (`security.authorization: enabled`), `bindIp` configurado, TLS si se usa Atlas.
- [ ] Respaldo: `mongodump --gzip --archive` y prueba con `mongorestore`.

---

### 👤 Persona 3 — Experto en Lenguaje de Programación (Python)

**Aplicación (`/app`)**
- [ ] Estructura del proyecto, `requirements.txt` y `.env` para credenciales (no se suben al repo).
- [ ] Conexiones: `psycopg` (v3) con pool y `pymongo`.
- [ ] Login: cada rol de la app se conecta a las bases con su propio usuario. Así la seguridad la aplica la base y no solo la interfaz, y eso se puede demostrar en el video.
- [ ] Pantallas mínimas:
  - Disponibilidad por fechas
  - Crear / cancelar reservación
  - Check-in / check-out
  - Registrar pago
  - Alta/edición de huésped + preferencias (escribe en ambas bases)
  - Reseñas (crear / listar por habitación)
  - Tarifas (solo gerente)
  - Visor de bitácora (gerente / auditor)
  - Reportes: ocupación por mes, ingresos, calificación promedio por tipo de habitación
- [ ] Manejo de transacciones y reintentos en código (sección 3.3).
- [ ] `demo_concurrencia.py`: script con 2 hilos que intentan reservar lo mismo al mismo tiempo (se usa en el video).

**Respaldo (`/backup`)**
- [ ] `respaldo.py`: ejecuta `pg_dump` + `mongodump`, comprime, nombra con fecha, sube a la nube, borra los respaldos de más de N días y registra el resultado.
- [ ] Programarlo con cron o el Programador de tareas de Windows.
- [ ] `restaurar.py` (o instrucciones) para descargar y restaurar.

**Documentación**
- [ ] Manual de usuario con capturas de cada pantalla.

---

### 👥 Tareas compartidas
| Tarea | Responsable principal | Apoyo |
|---|---|---|
| Contexto, reglas de negocio, necesidades de información | P1 | Todos |
| Tecnologías + links de descarga y manuales | P3 | P1, P2 |
| Diseño de concurrencia (redacción) | P1 | P2 |
| Diseño y justificación del respaldo remoto | P3 | P1, P2 |
| Integrar el PDF final | P3 | — |
| Guion y grabación del video | Todos | — |

---

## 3. Concurrencia y transacciones (la parte importante)

### 3.1 PostgreSQL

**Problema principal:** dos recepcionistas venden la habitación 101 para el 10–12 de diciembre al mismo tiempo (doble reservación).

**Solución en dos capas:**

**Capa 1: la base lo impide sí o sí (exclusion constraint).**
```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE reservacion
  ADD CONSTRAINT no_traslape
  EXCLUDE USING gist (
    habitacion_id WITH =,
    daterange(check_in, check_out, '[)') WITH &&
  ) WHERE (estado IN ('confirmada', 'en_curso'));
```
Aunque la aplicación falle, PostgreSQL rechaza la segunda reserva con el error `23P01 exclusion_violation`. El rango `[)` permite que un huésped salga el día 12 y otro entre ese mismo día.

**Capa 2: bloqueo pesimista dentro de la transacción.**
```sql
CREATE OR REPLACE FUNCTION reservar(
  p_huesped INT, p_habitacion INT, p_in DATE, p_out DATE,
  p_monto NUMERIC, p_metodo TEXT, p_empleado INT
) RETURNS INT AS $$
DECLARE v_id INT; v_precio NUMERIC;
BEGIN
  -- Bloquea la fila de la habitación: otra transacción que quiera
  -- reservar ESTA habitación espera hasta que terminemos.
  PERFORM 1 FROM habitacion WHERE id = p_habitacion FOR UPDATE;

  SELECT precio_noche INTO v_precio FROM tarifa
   WHERE tipo_id = (SELECT tipo_id FROM habitacion WHERE id = p_habitacion)
     AND vigente_desde <= p_in ORDER BY vigente_desde DESC LIMIT 1;

  INSERT INTO reservacion(huesped_id, habitacion_id, check_in, check_out,
                          precio_noche, estado, empleado_id)
  VALUES (p_huesped, p_habitacion, p_in, p_out, v_precio, 'confirmada', p_empleado)
  RETURNING id INTO v_id;

  INSERT INTO pago(reservacion_id, monto, metodo) VALUES (v_id, p_monto, p_metodo);
  RETURN v_id;
END $$ LANGUAGE plpgsql;
```
La función completa corre dentro de una sola transacción: si el `INSERT` del pago falla, la reservación tampoco queda (atomicidad).

**Caso extra: bloqueo optimista en tarifas.** Dos gerentes editan la misma tarifa a la vez:
```sql
UPDATE tarifa SET precio_noche = 1500, version = version + 1
 WHERE id = 7 AND version = 3;   -- si devuelve 0 filas, alguien la cambió antes
```

**Niveles de aislamiento (para la documentación):** se usa `READ COMMITTED` (el default) junto con `FOR UPDATE` en reservaciones. Para el reporte de ingresos se usa `REPEATABLE READ`, así los totales son consistentes aunque entren pagos mientras corre.

### 3.2 MongoDB

| Situación | Mecanismo |
|---|---|
| Actualizar un solo documento | Las operaciones sobre un documento ya son atómicas (`$set`, `$push`, `$inc`) |
| Dos usuarios editan las preferencias del mismo huésped | Bloqueo optimista con campo `version`: `update_one({_id, version: v}, {$set:..., $inc:{version:1}})`. Si `modified_count == 0`, hay conflicto y se avisa al usuario |
| Crear reseña + actualizar promedio de la habitación | Transacción multi-documento con `session.with_transaction()` |
| Durabilidad | `writeConcern: majority`, `readConcern: majority` |

```python
with client.start_session() as s:
    def txn(session):
        db.resenas.insert_one(resena, session=session)
        db.stats_habitacion.update_one(
            {"habitacion_id": hab},
            {"$inc": {"total": 1, "suma": resena["calificacion"]}},
            upsert=True, session=session)
    s.with_transaction(txn)   # reintenta sola si hay conflicto transitorio
```

### 3.3 Transacciones en la aplicación (Python)

```python
from psycopg import errors

def crear_reserva(pool, datos, intentos=3):
    for i in range(intentos):
        try:
            with pool.connection() as conn, conn.transaction():
                rid = conn.execute("SELECT reservar(%s,%s,%s,%s,%s,%s,%s)",
                                   datos).fetchone()[0]
            return rid
        except errors.ExclusionViolation:
            raise HabitacionOcupada()          # error de negocio: no se reintenta
        except (errors.SerializationFailure, errors.DeadlockDetected):
            continue                           # error transitorio: se reintenta
    raise Exception("No se pudo completar tras varios intentos")
```

### 3.4 Consistencia entre las dos bases

No existe una transacción que abarque PostgreSQL y MongoDB a la vez. Lo resolvemos así:
1. Primero se hace commit en **PostgreSQL**, que es la fuente de verdad.
2. Después se escribe en **MongoDB** (bitácora/perfil).
3. Si falla Mongo, el evento se guarda en una tabla `pendientes_mongo` en PostgreSQL y un proceso lo reintenta (patrón *outbox*).

Con esto se explica en la documentación que se pensó el problema y cómo se mitiga.

---

## 4. Contrato entre personas (para trabajar en paralelo)

La Persona 3 puede programar desde el día 1 si se acuerda esto desde el inicio:

| Elemento | Definido por | Usado por |
|---|---|---|
| Firma de `reservar(huesped, habitacion, in, out, monto, metodo, empleado) → id` | P1 | P3 |
| Códigos de error: `23P01` = ocupada, `40001` = reintentar | P1 | P3 |
| Esquema JSON de `resenas`, `perfiles_huesped`, `bitacora` | P2 | P3 |
| Nombres de usuarios de BD por rol y variables de `.env` | P1 + P2 | P3 |
| Datos de prueba de Mongo generados leyendo PostgreSQL (`datos_desde_postgres.py`), ver [db/nosql/README.md](db/nosql/README.md#datos-de-prueba-se-generan-desde-postgresql). No requiere acordar ids | P2 | P1 |

Recomendación: un `docker-compose.yml` con PostgreSQL y MongoDB (replica set) para que los tres tengan el mismo entorno local.

---

## 5. Estructura del repositorio

```
hotel-bda/
├── docker-compose.yml
├── sql/                 # Persona 1
│   ├── 01_create_database.sql
│   ├── 02_concurrencia.sql
│   ├── 03_procedimientos.sql
│   ├── 04_indices.sql
│   ├── 05_usuarios_roles.sql
│   └── 06_datos_prueba.sql
├── nosql/               # Persona 2
│   ├── 01_create_collections.js
│   ├── 02_indices.js
│   ├── 03_usuarios_roles.js
│   └── datos_desde_postgres.py
├── app/                 # Persona 3
│   ├── main.py
│   ├── db_postgres.py
│   ├── db_mongo.py
│   ├── servicios/
│   ├── templates/
│   └── demo_concurrencia.py
├── backup/              # Persona 3 (+ P1/P2 para comandos)
│   ├── respaldo.py
│   └── restaurar.py
├── docs/
│   └── Documentacion_Proyecto.pdf
├── .env.example
└── requirements.txt
```

---

## 6. Cronograma sugerido

| Fase | P1 (SQL) | P2 (NoSQL) | P3 (Python) |
|---|---|---|---|
| **1. Diseño** | Modelo ER, reglas de negocio | Diseño de colecciones | Docker compose, estructura de la app, maqueta de pantallas |
| **2. Construcción** | Scripts 01–04, función `reservar` | Scripts 01–02, replica set | CRUD de huéspedes, habitaciones y reservas |
| **3. Seguridad y remoto** | Roles, `pg_hba`, SSL | Roles, auth, Atlas/VM | Login por rol, conexión remota desde la app |
| **4. Concurrencia y respaldo** | Pruebas de traslape, `EXPLAIN` | Transacciones, versionado | `demo_concurrencia.py`, `respaldo.py` + cron |
| **5. Cierre** | Diccionario SQL | Diccionario NoSQL | Manual de usuario, integrar PDF |
| **6. Video** | Todos | Todos | Edición |

---

## 7. Guion del video (25 pts)

| # | Escena | Qué se ve | Quién narra |
|---|---|---|---|
| 1 | Funcionamiento | Crear reservación en la app → mostrar la fila nueva en pgAdmin/DBeaver y el documento en bitácora en Compass | P3 |
| 2 | Cambios en ambas bases | Editar preferencias del huésped → antes/después en Mongo; cancelar reserva → cambio de estado en SQL | P3 |
| 3 | Seguridad | Entrar como auditor → intentar editar → error de permisos **de la base**. Mostrar los `GRANT` | P1 + P2 |
| 4 | Concurrencia SQL | Correr `demo_concurrencia.py`: 2 hilos reservan la 101 → uno gana y el otro recibe "habitación ocupada". Repetir con dos terminales `psql` y `FOR UPDATE` para ver la espera | P1 |
| 5 | Concurrencia Mongo | Dos ventanas editan el mismo perfil → la segunda recibe conflicto de versión | P2 |
| 6 | Transacción / rollback | Forzar fallo en el pago → mostrar que la reservación **no** quedó | P1 |
| 7 | Conexión remota | La app corriendo en la laptop de P3 conectada a las bases en otra máquina/nube (mostrar IP/host) | P3 |
| 8 | Respaldo | Ejecutar `respaldo.py` → archivo en la nube → borrar datos → restaurar → los datos vuelven | Todos |

---

## 8. Checklist final contra la rúbrica

**Documentación (PDF)**
- [ ] Contexto, reglas de negocio, necesidades de información
- [ ] Tecnologías utilizadas
- [ ] Links de descarga y manuales de cada tecnología
- [ ] Diseño de BD + cómo resuelve la concurrencia (sección 3)
- [ ] Diccionario de datos (SQL y NoSQL)
- [ ] Diseño y justificación del respaldo remoto
- [ ] Manual de usuario

**Código**
- [ ] Creación de BD relacional (`.sql`)
- [ ] Creación de BD no relacional (`.js`)
- [ ] Usuarios, roles y privilegios (ambas)
- [ ] Aplicación Python

**Ambas bases cubren:** transacciones · concurrencia · conexión remota · seguridad · respaldo · consultas eficientes (con evidencia `EXPLAIN`)

**Video:** escenas 1–8 grabadas
