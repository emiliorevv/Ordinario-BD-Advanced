# Diccionario de datos — MongoDB (base `hotel`)

Fuente de verdad del esquema: [`01_create_collections.js`](01_create_collections.js) (validadores `$jsonSchema`, `validationLevel: strict`, `validationAction: error`) e índices en [`02_indices.js`](02_indices.js).

**Convenciones**
- **Entero**: `bsonType: "number"` con `multipleOf: 1`. Acepta `int`, `long` y `double` sin decimales, así funciona igual desde mongosh y desde pymongo.
- **Ref. PG**: referencia a la llave primaria de una tabla de PostgreSQL. MongoDB no puede verificar que exista; la app solo escribe en Mongo **después** del COMMIT en PostgreSQL (patrón outbox, tabla `pendientes_mongo`).
- Todas las colecciones tienen `additionalProperties: false` en el nivel principal: no se aceptan campos que no estén definidos, salvo dentro de `perfiles_huesped.preferencias`.

---

## `resenas`

Reseña de un huésped sobre una estancia **finalizada** (regla de negocio 6).

| Campo | Tipo | Oblig. | Llave / referencia | Restricciones | Descripción |
|---|---|---|---|---|---|
| `_id` | objectId | sí (auto) | PK | — | Identificador del documento |
| `reservacion_id` | entero | sí | Ref. PG `reservacion.id` · **único** | ≥ 1 | Reservación reseñada; solo una reseña por reservación |
| `huesped_id` | entero | sí | Ref. PG `huesped.id` | ≥ 1 | Autor de la reseña |
| `habitacion_id` | entero | sí | Ref. PG `habitacion.id` | ≥ 1 | Habitación evaluada |
| `tipo_habitacion_id` | entero | sí | Ref. PG `tipo_habitacion.id` | ≥ 1 | Copia del tipo al momento de la reseña (desnormalizado para el reporte por tipo) |
| `calificacion` | entero | sí | — | 1 a 5 | Estrellas |
| `comentario` | string | no | — | máx. 2000 caracteres | Texto libre |
| `fotos` | array\<string> | no | — | máx. 10; cada una empieza con `http://` o `https://` | URLs de fotos |
| `fecha` | date | sí | — | — | Fecha en que se escribió |

**Índices:** `habitacion_fecha {habitacion_id: 1, fecha: -1}` · `reservacion_unica {reservacion_id: 1}` (único) · `tipo_calificacion {tipo_habitacion_id: 1, calificacion: 1}` (cubriente para el reporte).

---

## `perfiles_huesped`

Preferencias y notas del huésped. Su estructura cambia de un huésped a otro.

| Campo | Tipo | Oblig. | Llave / referencia | Restricciones | Descripción |
|---|---|---|---|---|---|
| `_id` | objectId | sí (auto) | PK | — | Identificador del documento |
| `huesped_id` | entero | sí | Ref. PG `huesped.id` · **único** | ≥ 1 | Un perfil por huésped |
| `preferencias` | object | sí | — | admite claves nuevas | Preferencias del huésped (ver abajo) |
| `preferencias.tipo_cama` | string | no | — | `individual`, `matrimonial`, `queen`, `king` | — |
| `preferencias.piso` | string | no | — | `bajo`, `medio`, `alto` | — |
| `preferencias.almohada` | string | no | — | `suave`, `firme`, `hipoalergenica` | — |
| `preferencias.idioma` | string | no | — | máx. 30 | Idioma preferido |
| `preferencias.fumador` | bool | no | — | — | — |
| `preferencias.temperatura_c` | number | no | — | 16 a 30 | Temperatura preferida |
| `preferencias.*` | cualquiera | no | — | — | Claves nuevas sin validar (p. ej. `vista`, `dieta`) |
| `alergias` | array\<string> | sí | — | sin repetidos; cada una de 1 a 60 caracteres | Puede estar vacío |
| `notas` | array\<object> | sí | **embebido** | — | Notas del personal. Puede estar vacío |
| `notas[].texto` | string | sí | — | 1 a 500 caracteres | — |
| `notas[].autor` | string | sí | — | — | Usuario de BD que escribió la nota |
| `notas[].fecha` | date | sí | — | — | — |
| `version` | entero | sí | — | ≥ 0 | **Bloqueo optimista**: `update_one({huesped_id, version: v}, {$set..., $inc: {version: 1}})` |
| `actualizado` | date | sí | — | — | Última modificación |

**Índices:** `huesped_unico {huesped_id: 1}` (único).

---

## `bitacora`

Auditoría de toda operación de escritura (regla 7). **Inmutable:** ningún rol de la app puede editarla ni borrarla.

| Campo | Tipo | Oblig. | Llave / referencia | Restricciones | Descripción |
|---|---|---|---|---|---|
| `_id` | objectId | sí (auto) | PK | — | Identificador del evento |
| `usuario` | string | sí | ≈ PG `empleado.usuario_bd` | mín. 1 | Usuario de BD que hizo la operación |
| `rol` | string | sí | — | `recepcionista`, `gerente`, `auditor`, `sistema` | Rol con el que actuó |
| `accion` | string | sí | — | `crear`, `actualizar`, `eliminar`, `cancelar`, `check_in`, `check_out`, `pago`, `login`, `login_fallido` | Qué se hizo |
| `entidad` | string | sí | — | `reservacion`, `pago`, `huesped`, `habitacion`, `tarifa`, `empleado`, `perfil_huesped`, `resena`, `sesion` | Sobre qué se hizo |
| `entidad_id` | int / long / double / string / objectId / null | no | PK en PG o `_id` en Mongo | — | Registro afectado |
| `antes` | object / null | no | — | — | Estado previo (null en altas) |
| `despues` | object / null | no | — | — | Estado nuevo (null en bajas) |
| `origen` | string | sí | — | `postgres`, `mongo` | Base donde ocurrió la escritura |
| `detalle` | string | no | — | máx. 1000 | Texto libre (p. ej. un mensaje de error) |
| `timestamp` | date | sí | — | — | Momento del evento (UTC) |

**Índices:** `entidad_historial {entidad: 1, entidad_id: 1, timestamp: -1}` · `usuario_fecha {usuario: 1, timestamp: -1}` · `timestamp_ttl {timestamp: -1}` (TTL de 730 días; `BITACORA_TTL_DIAS=0` lo desactiva).

---

## `stats_habitacion`

Acumulados de reseñas por habitación. Se actualiza **en la misma transacción** que inserta la reseña, así que siempre coincide con `resenas`.

| Campo | Tipo | Oblig. | Llave / referencia | Restricciones | Descripción |
|---|---|---|---|---|---|
| `_id` | objectId | sí (auto) | PK | — | — |
| `habitacion_id` | entero | sí | Ref. PG `habitacion.id` · **único** | ≥ 1 | — |
| `tipo_habitacion_id` | entero | no | Ref. PG `tipo_habitacion.id` | ≥ 1 | Para agrupar por tipo sin cruzar con PG |
| `total` | entero | sí | — | ≥ 0 | Número de reseñas |
| `suma` | entero | sí | — | ≥ 0 | Suma de calificaciones; promedio = `suma / total` |
| `actualizado` | date | no | — | — | Fecha de la última reseña |

**Índices:** `habitacion_unica {habitacion_id: 1}` (único; el `upsert` no crea duplicados).

---

## Embebido vs. referencia

| Dato | Decisión | Por qué |
|---|---|---|
| Huésped, habitación, reservación, tipo | **Referencia** a PostgreSQL (`*_id`) | PostgreSQL es la fuente de verdad (ACID, llaves foráneas). Copiar nombre, email o precio a Mongo crearía datos que pueden quedar desactualizados. |
| `notas[]` del perfil | **Embebido** | Solo se leen junto con el perfil y son pocas por huésped. Un `$push` es atómico sobre un solo documento. |
| `fotos[]` de la reseña | **Embebido** (URLs) | Pertenecen a una sola reseña y tienen un máximo de 10. Las imágenes viven en almacenamiento externo. |
| `preferencias` | **Embebido**, esquema flexible | Cada huésped tiene preferencias distintas; es la razón principal para usar documentos. |
| `tipo_habitacion_id` en `resenas` | **Copia** del valor del momento (desnormalización) | El reporte "calificación promedio por tipo" se resuelve en Mongo sin un join entre bases, y refleja el tipo que tenía la habitación cuando se evaluó. |
| `stats_habitacion` | **Colección aparte** | Si se embebiera en la habitación, viviría en PG. Separada se actualiza en la misma transacción de Mongo que la reseña. |

## Usuarios y roles

Ver la matriz en [`README.md`](README.md#roles-y-usuarios). Script: [`03_usuarios_roles_atlas.sh`](03_usuarios_roles_atlas.sh).
