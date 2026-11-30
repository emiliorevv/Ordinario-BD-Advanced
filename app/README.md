# App — Python / FastAPI (Persona 3)

Referencia de diseño: [`planeacion_frontend.md`](../planeacion_frontend.md).

## Correr la app

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # llena PG_*, CLAVE_*/PASS_APP_* y MONGO_PASS_APP_USER (canal privado)
uvicorn app.main:app --reload     # http://127.0.0.1:8000
```

Las dos bases viven en la nube: PostgreSQL en Supabase y MongoDB en Atlas. Para Supabase se usa el **Session pooler**, porque la conexión directa solo funciona con IPv6. Con el pooler, el usuario se escribe como `app_recepcion.<ref>`, y la app agrega ese sufijo sola si `PG_PROYECTO_REF` está en `.env`. Aparte de Python, no hace falta instalar nada.

## Login

| Usuario de BD | Rol | Empleados de prueba |
|---|---|---|
| `app_recepcion` | Recepcionista | Luis Mora, Elena Cruz, Marco Salas (se elige uno después del login) |
| `app_gerencia` | Gerente | Sofia Diaz |
| `app_auditoria` | Auditor | Ricardo Aguilar |

La contraseña es **la misma en PostgreSQL y en MongoDB**. Está en `.env` como `CLAVE_*`; pídela por un canal privado.

**Modo demo** (`MODO_DEMO=1` en `.env`, pensado para el video). La franja y el menú completo solo aparecen si entras con un botón demo; con usuario y contraseña la app se ve normal:
- El login muestra botones "Entrar como … (demo)". El servidor toma la contraseña de `.env` y nunca la manda al navegador.
- Una franja amarilla "MODO DEMO" permite cambiar de rol sin cerrar sesión.
- El menú muestra todas las pantallas a todos los roles. Si el rol no puede hacer algo, **lo rechaza la base**, no la app.
- Después de cada acción aparece el panel **"Resultado en las bases"** con lo que pasó en cada una. Por ejemplo, `PostgreSQL ✔ reservar() → reservación #123 (COMMIT)` y `MongoDB ✔ bitacora.insertOne → crear reservacion #123`, o `PostgreSQL ✖ 42501 permission denied for function cancelar_reservacion (ROLLBACK)`.

## Cómo funciona la seguridad

- El login se conecta a **PostgreSQL y a MongoDB** con el usuario y la contraseña escritos. Si cualquiera de las dos bases los rechaza, no hay sesión. Los intentos fallidos quedan como `login_fallido` en la bitácora.
- Después se buscan los empleados activos con `usuario_bd = current_user`. Su `id` es el que se manda a `reservar()`, `hacer_check_in()`, etc.
- La sesión vive **en memoria del servidor**. El navegador solo recibe una cookie `hotel_sesion` con un id aleatorio (`HttpOnly`, `SameSite=Lax`). Las contraseñas solo existen dentro de los pools y clientes de conexión, nunca en la cookie, en los logs ni en el repo.
- Cuando una base rechaza una operación, la app muestra "Permiso denegado por la base de datos" con el mensaje original. Por ejemplo: `permission denied for function cancelar_reservacion` (escena 3).

## Estructura

| Archivo | Qué hace |
|---|---|
| `config.py` | Lee `.env`, define el usuario de BD de cada rol y `MODO_DEMO` |
| `sesiones.py` | Sesiones en memoria; la cookie solo lleva un id aleatorio |
| `resultado.py` | Junta lo que pasó en cada base durante la petición para el panel "Resultado en las bases" |
| `db_postgres.py` | Un pool de psycopg 3 por rol. `transaccion()` con reintentos en `40001`/`40P01` y traducción de errores (`23P01` → `HabitacionOcupada`, `P0001` → `ErrorNegocio`, `42501` → `PermisoDenegado`, constraints → mensajes en español) |
| `db_mongo.py` | Un `MongoClient` por rol, abierto en el login (`w=majority`, `readConcern=majority`, `maxPoolSize=5`). `app_user` usa `MONGO_PASS_APP_USER` |
| `errores.py` | Errores propios de la app |
| `web.py` | Plantillas, menú, avisos, filtros (`dinero`, `fecha_hora`) y `hoy()` en la zona del hotel |
| `servicios/auth.py` | Login contra las dos bases, elección de empleado y modo demo |
| `servicios/bitacora.py` | Registra cada escritura en `bitacora`. Si Mongo falla, la guarda en `pendientes_mongo` (outbox) |
| `servicios/reservas.py` | Disponibilidad, lista y detalle; crear con `reservar()` y cancelar con `cancelar_reservacion()` |
| `servicios/estancias.py` | Llegadas y hospedados; `hacer_check_in()` y `hacer_check_out()` |
| `servicios/pagos.py` | `registrar_pago()` y lista de pagos con totales |
| `servicios/huespedes.py` | Alta y edición en PostgreSQL y perfil en Mongo (preferencias, alergias y notas), con bloqueo optimista por `version`. Si Mongo falla al crear el perfil, va al outbox |
| `servicios/resenas.py` | Reseñas en Mongo. La regla 6 (solo estancias `finalizada`) se valida en PostgreSQL antes de escribir. La reseña y `stats_habitacion` van en **una transacción** (`with_transaction`) |
| `servicios/tarifas.py` | `actualizar_tarifa()` con bloqueo optimista por `version` y `programar_tarifa()`. Solo el gerente: lo aplica la base |
| `servicios/bitacora.py` | Además de registrar: búsqueda con filtros (usa los índices `entidad_historial` y `usuario_fecha`) e historial por registro |
| `servicios/reportes.py` | Ocupación e ingresos en **una transacción `REPEATABLE READ`** (cifras de la misma foto) y calificación por tipo con `$group` en Mongo |
| `servicios/outbox.py` | Reintenta `pendientes_mongo`: `FOR UPDATE SKIP LOCKED`, escribe como `app_user`, idempotente (un duplicado cuenta como enviado) y queda `fallido` tras 5 intentos |
| `procesar_outbox.py` | El mismo reintento sin abrir la app, para cron: `python -m app.procesar_outbox` |
| `demo_concurrencia.py` | Escena 4: dos hilos reservan la misma habitación (ver abajo) |
| `rutas/` | Una ruta por grupo de pantallas: `login`, `reservaciones`, `estancias`, `pagos`, `huespedes`, `resenas`, `tarifas`, `bitacora`, `reportes`, `pendientes` |
| `main.py` | Arma la app: middleware de sesión, manejo de errores y registro de rutas |
| `templates/`, `static/` | HTML (Jinja2) y CSS |

## Regla para escribir en las dos bases

1. Primero la transacción en PostgreSQL, con `db_postgres.transaccion(...)`.
2. Después del commit, `bitacora.registrar(...)` y lo que toque en Mongo.
3. Si Mongo falla, el evento queda en `pendientes_mongo` y no se pierde.

## Demo de concurrencia (escena 4 del video)

```bash
python -m app.demo_concurrencia                 # habitación 101, dentro de 60 días, pausa de 4 s
python -m app.demo_concurrencia --limpiar       # igual, y al final el gerente cancela la reservación
python -m app.demo_concurrencia --habitacion 102 --entrada 2027-02-10 --noches 3 --pausa 6
```

Dos recepcionistas (Luis y Elena) llaman a `reservar()` al mismo tiempo para la misma habitación y fechas. El primero bloquea la fila de la habitación (`FOR UPDATE`) y mantiene su transacción abierta `--pausa` segundos. El segundo **espera**; cuando el primero hace COMMIT, recibe `23P01` "ya está reservada". Al final se consulta la base y queda **una sola** reservación.

**Ojo:** guarda una reservación real en la base compartida. Para repetir el ensayo usa `--limpiar` (la deja `cancelada`) o cambia `--entrada`. Los eventos que deja en la bitácora no se pueden borrar.
