# Diccionario de datos — PostgreSQL

Generado desde el catálogo (`pg_attribute`, `pg_constraint`, `pg_enum`) de una base construida con `01`–`06`, así que refleja el esquema real y no una copia a mano.

**Convención de las columnas de cada tabla:** PK = llave primaria, FK = llave foránea, U = restricción `UNIQUE`, G = columna calculada (`GENERATED`).

---

## Tipos enumerados

| Tipo | Valores | Dónde se usa |
|---|---|---|
| `puesto_empleado` | `recepcionista`, `gerente`, `auditor` | `empleado.puesto` |
| `estado_habitacion` | `activa`, `mantenimiento`, `fuera_servicio` | `habitacion.estado` |
| `estado_reservacion` | `pendiente`, `confirmada`, `en_curso`, `finalizada`, `cancelada`, `no_show` | `reservacion.estado` |
| `metodo_pago` | `efectivo`, `tarjeta_credito`, `tarjeta_debito`, `transferencia` | `pago.metodo` |
| `estado_pago` | `pendiente`, `completado`, `fallido`, `reembolsado` | `pago.estado` |
| `estado_outbox` | `pendiente`, `enviado`, `fallido` | `pendientes_mongo.estado` |

Se usan `ENUM` nativos en lugar de `VARCHAR` + `CHECK` porque documentan los valores válidos en el catálogo, ocupan 4 bytes y se pueden usar dentro del predicado `WHERE` del `EXCLUDE` constraint.

`estado_habitacion` **no** incluye `ocupada` a propósito: la ocupación se deriva de `reservacion` y guardarla aquí sería redundante, además de abrir la puerta a que las dos tablas se contradigan.

---

## `tipo_habitacion`

Catálogo de categorías de habitación. La tarifa cuelga del tipo, no de la habitación individual, porque todas las habitaciones de una misma categoría cuestan lo mismo.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador del tipo |
| `nombre` | `varchar(50)` | NO | U | | Nombre comercial (Sencilla, Suite…) |
| `descripcion` | `text` | SÍ | | | Texto para mostrar al huésped |
| `capacidad_max` | `smallint` | NO | | | Máximo de huéspedes; se valida contra `reservacion.num_huespedes` |
| `num_camas` | `smallint` | NO | | `1` | Número de camas |
| `metros_cuadrados` | `numeric(5,2)` | SÍ | | | Superficie |

**Restricciones:** `capacidad_max` entre 1 y 10 · `num_camas` entre 1 y 6 · `metros_cuadrados` nulo o mayor que 0.

---

## `habitacion`

Habitaciones físicas. Su fila es la que se bloquea con `FOR UPDATE` dentro de `reservar()`, para serializar los intentos simultáneos sobre el mismo cuarto.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador |
| `numero` | `varchar(10)` | NO | U | | Número visible (101, 203…) |
| `tipo_id` | `integer` | NO | FK → `tipo_habitacion.id` | | Categoría |
| `piso` | `smallint` | NO | | | Piso, entre 0 y 50 |
| `estado` | `estado_habitacion` | NO | | `activa` | Estado **operativo**, no de ocupación |
| `notas` | `text` | SÍ | | | Observaciones de mantenimiento |

**Restricciones:** FK con `ON DELETE RESTRICT` (no se borra un tipo con habitaciones) · `piso` entre 0 y 50.

Solo el gerente puede modificar esta tabla, y únicamente las columnas `estado` y `notas`, por un `GRANT UPDATE (estado, notas)`.

---

## `tarifa`

Historial de precios por tipo de habitación. No se actualiza el precio en su lugar: se inserta una fila nueva con otra fecha de vigencia, de modo que se puede reconstruir el precio de cualquier fecha pasada.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador |
| `tipo_id` | `integer` | NO | FK → `tipo_habitacion.id`, U | | Tipo al que aplica |
| `precio_noche` | `numeric(10,2)` | NO | | | Precio por noche, mayor que 0 |
| `vigente_desde` | `date` | NO | U | | Fecha en que entra en vigor |
| `version` | `integer` | NO | | `1` | Contador para bloqueo optimista |
| `creada_en` | `timestamptz` | NO | | `now()` | Alta del registro |

**Restricciones:** `UNIQUE (tipo_id, vigente_desde)` — una sola tarifa por tipo y fecha de inicio, para que el "precio vigente" nunca sea ambiguo · `precio_noche > 0` · `version > 0`.

El precio vigente es la fila con el mayor `vigente_desde` menor o igual a la fecha consultada, que es lo que resuelve `fn_precio_vigente(tipo, fecha)`.

`version` la incrementa el trigger `tr_tarifa_version` en cada `UPDATE`, así el bloqueo optimista no depende de que el programador lo recuerde: `UPDATE tarifa SET precio_noche = ? WHERE id = ? AND version = ?`. Si devuelve 0 filas, otro gerente ya modificó la tarifa.

---

## `huesped`

Datos de identidad del huésped. Sus preferencias, alergias y notas viven en MongoDB (`perfiles_huesped`), referenciadas por este `id`.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | **Llave que MongoDB usa como referencia externa** |
| `nombre` | `varchar(80)` | NO | | | Nombre de pila |
| `apellido` | `varchar(80)` | NO | | | Apellidos |
| `email` | `varchar(120)` | NO | U | | Correo, con formato validado |
| `telefono` | `varchar(25)` | NO | | | Teléfono de contacto |
| `documento_identidad` | `varchar(30)` | NO | U | | INE, pasaporte o equivalente |
| `fecha_nacimiento` | `date` | SÍ | | | Opcional; si viene, debe ser mayor de edad |
| `nacionalidad` | `varchar(60)` | SÍ | | | Nacionalidad declarada |
| `registrado_en` | `timestamptz` | NO | | `now()` | Alta en el sistema |

**Restricciones:** `email` y `documento_identidad` únicos · `email` con expresión regular de formato · `fecha_nacimiento` nula o con al menos 18 años cumplidos · `nombre` y `apellido` no vacíos tras recortar espacios.

---

## `empleado`

Personal del hotel. El puesto determina con qué usuario de PostgreSQL se conecta la aplicación.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador |
| `nombre` | `varchar(80)` | NO | | | Nombre de pila |
| `apellido` | `varchar(80)` | NO | | | Apellidos |
| `email` | `varchar(120)` | NO | U | | Correo institucional |
| `puesto` | `puesto_empleado` | NO | | | Determina qué puede hacer |
| `usuario_bd` | `varchar(63)` | SÍ | | | Rol de PostgreSQL con el que se conecta |
| `activo` | `boolean` | NO | | `true` | Las funciones rechazan empleados inactivos |
| `contratado_en` | `date` | NO | | `CURRENT_DATE` | Fecha de contratación |

**Restricciones:** `email` único y con formato validado · `nombre` y `apellido` no vacíos.

`usuario_bd` **no** es único a propósito: los usuarios de base de datos son por rol y no por persona, así que los tres recepcionistas comparten `app_recepcion`. Sirve para que la bitácora en MongoDB pueda correlacionar al empleado con la sesión de base de datos que hizo el cambio.

---

## `reservacion`

Tabla central del sistema. Es donde vive la restricción de concurrencia más importante.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador |
| `huesped_id` | `integer` | NO | FK → `huesped.id` | | Quién se hospeda |
| `habitacion_id` | `integer` | NO | FK → `habitacion.id` | | Qué cuarto |
| `empleado_id` | `integer` | NO | FK → `empleado.id` | | Quién atendió el último movimiento |
| `check_in` | `date` | NO | | | Fecha de entrada |
| `check_out` | `date` | NO | | | Fecha de salida, posterior a la entrada |
| `precio_noche` | `numeric(10,2)` | NO | | | **Precio congelado** al momento de reservar |
| `num_huespedes` | `smallint` | NO | | `1` | Validado contra la capacidad del tipo |
| `estado` | `estado_reservacion` | NO | | `pendiente` | Etapa del ciclo de vida |
| `creada_en` | `timestamptz` | NO | | `now()` | Alta |
| `actualizada_en` | `timestamptz` | NO | | `now()` | La mantiene el trigger `tr_reservacion_actualizada_en` |
| `check_in_real` | `timestamptz` | SÍ | | | Momento del check-in efectivo |
| `check_out_real` | `timestamptz` | SÍ | | | Momento del check-out efectivo |
| `noches` | `integer` | SÍ | G | `check_out - check_in` | Calculada |
| `total` | `numeric(12,2)` | SÍ | G | `precio_noche * noches` | Calculada |

**Ciclo de vida:** `pendiente` → `confirmada` (al registrarse el pago) → `en_curso` (check-in) → `finalizada` (check-out). Desde `pendiente`, `confirmada` o `en_curso` también puede pasar a `cancelada`, y una `confirmada` que nunca llegó se marca `no_show`. **Solo `finalizada` habilita reseñar** en MongoDB.

**Restricciones:**

| Nombre | Qué garantiza |
|---|---|
| `no_traslape` | `EXCLUDE USING gist` sobre `(habitacion_id =, daterange(check_in, check_out, '[)') &&)` filtrado a `pendiente`, `confirmada` y `en_curso`. Impide dos reservaciones activas traslapadas en la misma habitación, aunque la aplicación falle |
| `ck_reservacion_fechas` | `check_out > check_in` |
| `ck_reservacion_estancia_maxima` | La estancia no pasa de 365 noches |
| `ck_reservacion_precio_positivo` | `precio_noche > 0` |
| `ck_reservacion_num_huespedes` | Entre 1 y 10 (el límite real por tipo lo aplica un trigger) |
| `ck_reservacion_checkout_despues_checkin` | El check-out real no es anterior al check-in real |
| `ck_reservacion_checkout_requiere_checkin` | No hay check-out real sin check-in real |
| Las tres FK | `ON DELETE RESTRICT`: no se borran huéspedes, habitaciones ni empleados con historial |

El rango `[)` del `EXCLUDE` es lo que permite que un huésped salga el día 12 y otro entre ese mismo día.

`precio_noche` es redundante respecto a `tarifa` **a propósito**: congela el precio pactado, de modo que un cambio posterior de tarifa no altera reservaciones ya hechas.

---

## `pago`

Una reservación puede tener varios pagos (anticipo, liquidación, reembolso), por eso es tabla aparte y no columnas en `reservacion`.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `integer` | NO | PK | identidad | Identificador |
| `reservacion_id` | `integer` | NO | FK → `reservacion.id` | | Reservación que se paga |
| `monto` | `numeric(12,2)` | NO | | | Importe, mayor que 0 |
| `metodo` | `metodo_pago` | NO | | | Forma de pago |
| `estado` | `estado_pago` | NO | | `completado` | Un pago `fallido` impide confirmar la reservación |
| `referencia` | `varchar(80)` | SÍ | U | | Folio de autorización |
| `pagado_en` | `timestamptz` | NO | | `now()` | Momento del cobro |

**Restricciones:** `monto > 0` · `referencia` única (los `NULL` no colisionan entre sí) · `ck_pago_referencia_electronica`: todo método distinto de `efectivo` **exige** referencia · FK con `ON DELETE RESTRICT`.

El `RESTRICT` protege el registro financiero: las reservaciones se cancelan cambiando de estado, nunca se borran.

---

## `pendientes_mongo`

Cola *outbox*. No existe transacción distribuida entre PostgreSQL y MongoDB: el commit en PostgreSQL es la fuente de verdad y, si la escritura en Mongo falla, el evento se guarda aquí para reintentarlo después. Es lo que da consistencia eventual entre las dos bases.

| Columna | Tipo | Nulo | Clave | Default | Descripción |
|---|---|---|---|---|---|
| `id` | `bigint` | NO | PK | identidad | Identificador |
| `coleccion_destino` | `varchar(40)` | NO | | | `resenas`, `perfiles_huesped` o `bitacora` |
| `operacion` | `varchar(20)` | NO | | | `insert`, `update` o `delete` |
| `payload` | `jsonb` | NO | | | Documento a escribir en MongoDB |
| `estado` | `estado_outbox` | NO | | `pendiente` | Avance del reintento |
| `intentos` | `smallint` | NO | | `0` | Veces que se intentó, nunca negativo |
| `ultimo_error` | `text` | SÍ | | | Mensaje del último fallo |
| `creado_en` | `timestamptz` | NO | | `now()` | Cuándo se encoló |
| `procesado_en` | `timestamptz` | SÍ | | | Cuándo se entregó |

**Restricciones:** `coleccion_destino` y `operacion` limitados por `CHECK` a los valores válidos · `intentos >= 0` · `ck_outbox_procesado_coherente`: `estado = 'enviado'` si y solo si `procesado_en` no es nulo, de modo que no puede quedar un registro "enviado" sin fecha ni al revés.

Es `varchar` + `CHECK` y no `ENUM` porque los nombres de colección pertenecen al diseño de MongoDB (Persona 2) y cambian con más facilidad que los estados del negocio.

---

## Índices

Además de los que crean las llaves primarias y las restricciones `UNIQUE`:

| Índice | Tabla | Para qué |
|---|---|---|
| `no_traslape` | `reservacion` | GiST creado por el `EXCLUDE`. **Es también el índice que sirve la consulta de disponibilidad** |
| `ix_reservacion_huesped` | `reservacion` | Historial de un huésped |
| `ix_reservacion_empleado` | `reservacion` | Movimientos por empleado |
| `ix_reservacion_check_in` | `reservacion` | Reportes de ocupación por fecha |
| `ix_reservacion_activas_fecha` | `reservacion` | Parcial, solo estados activos |
| `ix_reservacion_habitacion_fechas` | `reservacion` | Historial de una habitación |
| `ix_pago_reservacion` | `pago` | Pagos y saldo de una reservación |
| `ix_pago_ingresos` | `pago` | Parcial y de cobertura, para el reporte de ingresos |
| `ix_habitacion_tipo` | `habitacion` | Unión con el catálogo de tipos |
| `ix_huesped_nombre_trgm` | `huesped` | GIN de trigramas, para búsqueda por nombre parcial |
| `ix_outbox_pendientes` | `pendientes_mongo` | Parcial, para el proceso de reintento |

Los cuatro índices sobre llaves foráneas existen porque **PostgreSQL no indexa las FK automáticamente**: solo crea índices para las llaves primarias y las restricciones `UNIQUE`.

La medición de cada uno, con `EXPLAIN ANALYZE` antes y después, está en `evidencia_indices.md`.
