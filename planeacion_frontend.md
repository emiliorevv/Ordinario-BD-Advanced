# Planeación — Aplicación web (frontend + backend)

Complementa a [planeacion_proyecto_BDA.md](planeacion_proyecto_BDA.md) (sección "Persona 3"). **La Persona 3 ya está programando la app en FastAPI** y se encarga del login. Este documento es la referencia para que su app y las dos bases encajen. La app cuenta para la rúbrica ("Aplicación Python", dentro de los 50 pts de código), y en el video se usa en las escenas 1, 2, 3, 5, 6 y 7.

**Objetivo:** una app web sencilla pero completa que permita **enseñar en el video** que:
1. Las dos bases trabajan juntas: cada operación escribe en PostgreSQL y deja rastro en MongoDB.
2. La **seguridad la aplica la base**, no la interfaz: cada rol se conecta con su propio usuario de BD.
3. La concurrencia y las transacciones funcionan: se ven en pantalla "habitación ocupada", el conflicto de versión y el rollback.

---

## 1. Tecnología ✅ decidido: FastAPI

| Opción | Pros | Contras |
|---|---|---|
| **FastAPI + Jinja2 + HTMX + Pico.css** ⭐ | Todo en Python. Páginas renderizadas en el servidor, sin build ni Node. HTMX permite formularios y tablas que se actualizan sin recargar. Se ve como una app real en el video. | Hay que escribir HTML (plantillas) |
| Streamlit | Lo más rápido de programar | Manejar sesión y login por rol es incómodo, se ve menos "app", poco control del diseño |
| React + FastAPI (API) | Interfaz más moderna | Dos proyectos, JavaScript y build. Es mucho trabajo para el tiempo que tenemos |

**Decisión del equipo:** FastAPI. Jinja2 + HTMX + Pico.css es lo sugerido para las vistas; la Persona 3 decide los detalles.

| Pieza | Paquete |
|---|---|
| Servidor web | `fastapi`, `uvicorn[standard]` |
| Plantillas | `jinja2` |
| Interactividad | HTMX 2 (un `<script>` desde CDN) |
| Estilos | Pico.css (un `<link>` desde CDN), sin clases |
| PostgreSQL | `psycopg[binary]` 3 + `psycopg_pool` |
| MongoDB | `pymongo` |
| Configuración | `python-dotenv` |
| Pruebas | `pytest`, `httpx` |

---

## 2. Requisitos previos (antes de programar pantallas)

Al revisar `db/sql/` (ya en `main`) encontramos tres cosas que hay que resolver primero:

| # | Problema | Propuesta | Responsable |
|---|---|---|---|
| P1 ✅ aprobado | **Los datos de prueba no coinciden.** `06_datos_prueba.sql` tiene 6 tipos de habitación, 5 empleados, fechas que dependen de `CURRENT_DATE` y ninguna reservación cancelada. `04_datos_prueba.js` supone otra distribución, así que las reseñas y la bitácora apuntan a combinaciones que no existen en PG. | Reescribir los datos de prueba de Mongo como **script Python** que **lea PostgreSQL** (reservaciones `finalizada`, huéspedes, tipos) y genere las reseñas, perfiles y bitácora a partir de esos datos. Así coinciden siempre, aunque cambie el SQL. | P2 |
| P2 ✅ hecho | **Los usuarios se llaman distinto en cada base.** PG: `app_recepcion`, `app_gerencia`, `app_auditoria`. Mongo: `hotel_recepcionista`, `hotel_gerente`, `hotel_auditor`. | Renombrar los usuarios de Mongo a los de PG y usar **la misma contraseña en ambas bases**. Así el login pide una sola credencial y se conecta a las dos. | P2 (Mongo) + P1 (contraseñas de PG) |
| P3 ✅ resuelto | **PostgreSQL en la nube.** La escena 7 necesita las dos bases remotas. | Ya está en **Supabase**. Falta documentar en `.env.example` las variables de conexión (host, puerto, base, usuarios por rol). | P1 |

---

## 3. Arquitectura

```
Navegador (HTML + HTMX)
        │  cookie de sesión (solo un id aleatorio)
        ▼
FastAPI  ──  rutas/  →  servicios/  →  db_postgres.py ── pool por rol ──► PostgreSQL (app_recepcion / app_gerencia / app_auditoria)
                                 └──►  db_mongo.py    ── cliente por rol ► MongoDB Atlas (mismos usuarios)
```

### Login y sesión (la parte que se demuestra en el video)
1. La pantalla de login pide **usuario de BD** (`app_recepcion`, `app_gerencia` o `app_auditoria`) y **contraseña**.
2. La app intenta conectarse a **PostgreSQL y a MongoDB con esas credenciales**. Si alguna base las rechaza, no hay sesión. **La app no guarda contraseñas en su propio código ni en una tabla.**
3. Con esa conexión consulta `SELECT id, nombre, puesto FROM empleado WHERE usuario_bd = current_user AND activo`. Si hay varios empleados con ese usuario (hay 3 recepcionistas), pide elegir cuál. Ese es el `empleado_id` que se manda a `reservar()`, `hacer_check_in()`, etc.
4. La sesión vive **en memoria del servidor**: un diccionario `id_sesion → {rol, empleado, pool PG, cliente Mongo}`. El navegador solo recibe una cookie con el id aleatorio (`HttpOnly`, `SameSite=Lax`).
5. Cada sesión escribe `login` en la bitácora. Si el login falla, `app_user` (servicio) escribe `login_fallido`.

### Perfil demo (en el login) y modo demostración
Sirve para enseñar la app sin escribir contraseñas y para que **se vean los resultados en las dos bases**. Solo se activa con `MODO_DEMO=1` en `.env`; en uso normal no aparece.

1. **Botones de acceso rápido en el login:** "Entrar como Recepcionista (demo)", "Gerente (demo)" y "Auditor (demo)".
   - El servidor toma las credenciales del rol de `.env` (`PG_PASS_*` / `MONGO_PASS_*`). **Nunca llegan al navegador.**
   - Igual se conecta a las dos bases **con el usuario de ese rol**, así que los permisos los sigue aplicando la base. El perfil demo no es un superusuario.
   - Para recepcionista usa el primer empleado activo con ese `usuario_bd`.
2. **Franja visible "MODO DEMO — rol: …"** en todas las pantallas, con un botón para cambiar de rol sin cerrar el navegador.
3. **Todos los botones visibles,** aunque el rol no los pueda usar. En el video, el auditor presiona "Cancelar reservación" y se ve que **la rechaza la base**, no la app (escena 3).
4. **Panel "Resultado en las bases"** después de cada acción, con lo que pasó en cada base. Por ejemplo:
   - `PostgreSQL ✔ reservar() → reservación 123, pago 456 (COMMIT)`
   - `MongoDB ✔ bitacora.insertOne → _id 6650…`
   - o `PostgreSQL ✖ 42501 permission denied for function cancelar_reservacion`

   Así se ve en pantalla lo mismo que luego se enseña en pgAdmin y en Compass.

### Orden de escritura entre las dos bases (sección 3.4 de la planeación)
1. Operación en PostgreSQL en una transacción, y COMMIT.
2. Escribir en MongoDB (bitácora o perfil).
3. Si Mongo falla, se guarda el evento en `pendientes_mongo`. El rol recepcionista ya tiene `INSERT` sobre esa tabla.
4. La pantalla "Pendientes" (gerente) los reintenta. El gerente tiene `SELECT, UPDATE` sobre `pendientes_mongo`.

### Errores de la base → mensajes en pantalla

| Origen | Código | Mensaje en la app | Acción |
|---|---|---|---|
| PG | `23P01` exclusion_violation | "La habitación ya está reservada en esas fechas" | No se reintenta |
| PG | `40001` / `40P01` | — | Reintento automático (hasta 3 veces) |
| PG | `42501` insufficient_privilege | "🔒 PostgreSQL rechazó la operación: tu rol no tiene permiso" | Se muestra tal cual (escena 3) |
| PG | `P0001` (RAISE de las funciones) | El texto de la función, por ejemplo "Solo una reservación confirmada admite check-in" | — |
| Mongo | `13` / `8000` AtlasError | "🔒 MongoDB rechazó la operación: tu rol no tiene permiso" | Se muestra tal cual |
| Mongo | `11000` duplicate key | "Esa reservación ya tiene reseña" | — |
| Mongo | `modified_count == 0` con `version` | "Otro usuario modificó este perfil. Recarga para ver los cambios." | Escena 5 |
| Mongo | `121` validación | "Datos inválidos: …" | — |

---

## 4. Pantallas

R = recepcionista, G = gerente, A = auditor.

| # | Pantalla | Roles | PostgreSQL | MongoDB | Escena |
|---|---|---|---|---|---|
| 1 | **Login** | todos | conexión con el usuario del rol | conexión con el usuario del rol; `bitacora` (`login`) | 3, 7 |
| 2 | **Inicio**: llegadas y salidas de hoy, ocupación | todos | `reservacion` del día | — | 1 |
| 3 | **Disponibilidad** por fechas y tipo | todos | `habitaciones_disponibles(in, out, tipo)`, `fn_precio_vigente` | `stats_habitacion` (estrellas promedio de cada habitación) | 1 |
| 4 | **Nueva reservación**: huésped, habitación, fechas, pago inicial | R, G | `reservar(...)` (todo o nada) | `bitacora` (`crear` + `pago`) después del COMMIT | 1, 4, 6 |
| 5 | **Reservaciones**: lista y detalle | todos | `reservacion` + `pago` | historial de la reservación en `bitacora` (G, A) | 2 |
| 6 | Acciones en el detalle: **check-in / check-out / registrar pago** | R, G | `hacer_check_in`, `hacer_check_out`, `registrar_pago` | `bitacora` | 1 |
| 7 | Acción en el detalle: **cancelar** | G (`EXECUTE` solo para `rol_gerente`) | `cancelar_reservacion` | `bitacora` (`cancelar`, antes/después) | 2, 3 |
| 8 | **Huéspedes**: búsqueda, alta y edición | R, G (A solo lectura) | `INSERT/UPDATE huesped` | `perfiles_huesped`: preferencias, alergias y notas, con **bloqueo optimista por `version`** | 2, 5 |
| 9 | **Reseñas**: por habitación y "nueva reseña" | todos (crear: R, G) | reservaciones `finalizada` del huésped que aún no tienen reseña | **transacción** `resenas` + `stats_habitacion` | 1 |
| 10 | **Tarifas**: lista, editar precio y programar una tarifa futura | G (R y A ven) | `actualizar_tarifa(id, precio, version, empleado)` (optimista), `programar_tarifa` | `bitacora` | 3 |
| 11 | **Bitácora**: filtros por entidad, usuario y fechas | G, A | — | `bitacora` (usa los índices `entidad_historial` y `usuario_fecha`) | 1, 3 |
| 12 | **Reportes**: ocupación por mes, ingresos, calificación por tipo | G, A | ocupación e ingresos (ingresos en `REPEATABLE READ`) | promedio por tipo desde `stats_habitacion` / `resenas`, con nombres de tipo desde PG | — |
| 13 | **Pendientes** (outbox) | G | `pendientes_mongo` | reintento de la escritura | — |

---

## 5. Estructura de carpetas

```
app/
├── main.py              # crea la app FastAPI y registra las rutas
├── config.py            # lee .env
├── sesiones.py          # login, sesión en memoria, decorador "requiere_rol"
├── db_postgres.py       # pools por rol, transacciones, reintentos, traducción de errores
├── db_mongo.py          # clientes por rol, writeConcern/readConcern majority
├── errores.py           # excepciones de negocio (HabitacionOcupada, ConflictoVersion, PermisoDenegado...)
├── servicios/           # lógica: reservaciones, huespedes, resenas, tarifas, bitacora, reportes, outbox
├── rutas/               # endpoints FastAPI por pantalla
├── templates/           # base.html + una plantilla por pantalla + fragmentos HTMX
├── static/              # estilos propios mínimos
└── demo_concurrencia.py # 2 hilos reservan la misma habitación (escena 4)
tests/                   # pytest contra las bases de prueba
requirements.txt
```

---

## 6. PRs (en orden, cada uno se puede revisar solo)

| PR | Contenido | Depende de |
|---|---|---|
| 0a | Datos de prueba de Mongo generados desde PostgreSQL (requisito P1) | SQL en `main` ✅ |
| 0b | ✅ Usuarios de Mongo renombrados a `app_*`; falta poner en PG la misma contraseña (`ALTER ROLE`) | contraseñas de P1 |
| 0c | ✅ PostgreSQL en Supabase; falta documentar sus variables en `.env.example` | P1 |
| 1 | Esqueleto: FastAPI, `config`, layout base, **login/logout + perfil demo**, sesión, menú por rol, bitácora de login (Persona 3) | 0b |
| 2 | Disponibilidad + **nueva reservación** (reintentos y errores `23P01`/`P0001`) | 1 |
| 3 | Reservaciones: lista, detalle, check-in/out, registrar pago, cancelar | 2 |
| 4 | Huéspedes + perfil en Mongo (ambas bases, versión optimista, outbox si falla Mongo) | 1 |
| 5 | Reseñas (transacción Mongo) + estrellas en disponibilidad | 0a, 4 |
| 6 | Tarifas (gerente, versión optimista) | 1 |
| 7 | Bitácora + pendientes (outbox) | 1 |
| 8 | Reportes | 3, 5 |
| 9 | `demo_concurrencia.py`, panel "Resultado en las bases" en todas las pantallas, **manual de usuario con capturas** | todo |

Los PRs 4, 6 y 7 solo dependen del 1, así que se pueden hacer en paralelo.

---

## 7. Cómo se ve cada escena del video

| Escena | Qué se hace en la app |
|---|---|
| 1. Funcionamiento | Login como recepcionista → Disponibilidad → Nueva reservación. Luego mostrar la fila en pgAdmin/DBeaver y el evento en Compass. |
| 2. Cambios en ambas bases | Editar las preferencias de un huésped (antes y después en Compass). Login como gerente → cancelar una reservación (cambia el estado en SQL y queda en la bitácora). |
| 3. Seguridad | Login → "Auditor (demo)" → "Cancelar" y "Editar perfil" → el panel muestra el rechazo 🔒 de PostgreSQL y de MongoDB. |
| 4. Concurrencia SQL | `python -m app.demo_concurrencia` (fuera de la interfaz) |
| 5. Concurrencia Mongo | Dos ventanas abren el mismo perfil → ambas guardan → la segunda ve "Otro usuario modificó este perfil". |
| 6. Rollback | Nueva reservación con un pago inválido (por ejemplo, mayor al total) → error, y la reservación **no** aparece en la lista. |
| 7. Conexión remota | La app corre en la laptop; en la pantalla de inicio se muestra el host de cada base (`*.mongodb.net`, host de PG). |
| 8. Respaldo | Fuera de la interfaz: scripts de respaldo. |

---

## 8. Riesgos

| Riesgo | Mitigación |
|---|---|
| Atlas gratuito: 100 operaciones/s y 500 conexiones | Un cliente Mongo por **rol**, no por petición; pools pequeños (`maxPoolSize=5`) |
| Si PG falla a medio guardar una reservación, el pago no queda | Lo garantiza `reservar()`, que es una sola transacción. La app solo traduce el error. |
| Contraseñas en la sesión | Solo en memoria del servidor; nunca en la cookie, en logs ni en el repo |
| Fechas relativas en `06_datos_prueba.sql` (los estados cambian según el día) | Los datos de Mongo se generan leyendo PG (PR 0a), así que siempre coinciden |
| Poco tiempo | Lo mínimo para el video son los PRs 1 a 5 y el 9. Tarifas, reportes y pendientes se pueden simplificar. |

## 9. Decisiones
| Tema | Estado |
|---|---|
| Tecnología | ✅ FastAPI |
| Quién programa la app | ✅ Persona 3 (incluye login y perfil demo) |
| Datos de Mongo generados desde PostgreSQL | ✅ aprobado (Persona 2) |
| Hosting de PostgreSQL | ✅ Supabase |
| Mismos nombres y contraseñas de usuario en PG y Mongo | ✅ usuarios de Mongo renombrados; falta igualar contraseñas en PG |
