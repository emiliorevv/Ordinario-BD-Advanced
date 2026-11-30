# Evidencia de índices — `EXPLAIN ANALYZE` antes y después

PostgreSQL 16 · entorno de prueba en Docker · configuración por omisión

## Cómo reproducir

```bash
psql -d hotel_bda -f db/sql/01_create_database.sql
psql -d hotel_bda -f db/sql/02_concurrencia.sql
psql -d hotel_bda -f db/sql/03_procedimientos.sql
psql -d hotel_bda -v habitaciones=60 -v huespedes=8000 -v reservas_por_habitacion=700 \
     -f db/sql/06_datos_prueba.sql
#  <-- medir aquí (ANTES). 06 ya deja corrido VACUUM ANALYZE.
psql -d hotel_bda -f db/sql/04_indices.sql
#  <-- medir de nuevo (DESPUÉS)
```

Sin los parámetros, `06_datos_prueba.sql` carga el juego chico de demostración (20 habitaciones, 50 huéspedes, 95 reservaciones). Ese volumen **no sirve** para medir índices: el planner elige *seq scan* con razón, porque recorrer 95 filas es más barato que abrir un índice.

## Volumen de la prueba

| Tabla | Filas |
|---|---|
| `tipo_habitacion` | 6 |
| `habitacion` | 60 |
| `tarifa` | 12 |
| `huesped` | 8,000 |
| `empleado` | 5 |
| `reservacion` | 39,900 |
| `pago` | 35,921 |

Las reservaciones se generan consecutivas por habitación (estancias de 3 noches cada 4 días), por construcción sin traslapes, para no pelearse con el `EXCLUDE` constraint. Las 3 habitaciones en mantenimiento no reciben reservaciones, de ahí que sean 39,900 y no 42,000.

`06` termina con `VACUUM ANALYZE`, y eso importa para la medición: sin `VACUUM` el mapa de visibilidad está vacío y PostgreSQL **no puede** elegir *Index Only Scan*, así que la mitad de las mejoras no aparecerían.

## Resumen

| # | Consulta | Antes | Después | Índice usado |
|---|---|---|---|---|
| Q1 | Historial de un huésped | Seq Scan · 1,159 bloques · 1.303 ms | Bitmap Index Scan · 10 bloques · **0.047 ms** | `ix_reservacion_huesped` |
| Q2 | Ingresos de un mes | Seq Scan · 318 bloques · 1.555 ms | **Index Only Scan** · 4 bloques · **0.051 ms** | `ix_pago_ingresos` |
| Q3 | Pagos de una reservación | Seq Scan · 318 bloques · 0.836 ms | Index Scan · 3 bloques · **0.021 ms** | `ix_pago_reservacion` |
| Q4 | Huésped por nombre parcial | Seq Scan · 119 bloques · 2.114 ms | Bitmap Index Scan (GIN) · 57 bloques · **0.146 ms** | `ix_huesped_nombre_trgm` |
| Q5 | Ocupación por mes | Seq Scan · 1,159 bloques · 1.710 ms | **Index Only Scan** · 10 bloques · **0.754 ms** | `ix_reservacion_check_in` |
| Q6 | Disponibilidad de una habitación | Bitmap Index Scan · 4 bloques · 0.175 ms | sin cambio · 0.098 ms | `no_traslape` (ya existía) |
| Q7 | Historial de una habitación por año | Bitmap Index Scan · 81 bloques · 0.138 ms | Index Scan · 78 bloques · **0.083 ms** | `ix_reservacion_habitacion_fechas` |

**La métrica que importa es `Buffers`, no el tiempo.** Con 39,900 filas la tabla entera cabe en caché, así que los milisegundos son casi todos de CPU y se ven pequeños. Los bloques leídos sí escalan con el tamaño de la tabla: Q3 pasó de tocar 318 bloques a 3, y esa es la diferencia que se multiplica cuando la tabla ya no cabe en memoria.

---

## Q1 · Historial de reservaciones de un huésped

```sql
SELECT id, habitacion_id, check_in, check_out, estado, total
  FROM reservacion
 WHERE huesped_id = 4242
 ORDER BY check_in DESC;
```

**Antes**
```
Sort (actual rows=5)
  Buffers: shared hit=1159
  ->  Seq Scan on reservacion (actual rows=5)
        Filter: (huesped_id = 4242)
        Rows Removed by Filter: 39895
        Buffers: shared hit=1156
Execution Time: 1.303 ms
```

**Después**
```
Sort (actual rows=5)
  Buffers: shared hit=8 read=2
  ->  Bitmap Heap Scan on reservacion (actual rows=5)
        ->  Bitmap Index Scan on ix_reservacion_huesped (actual rows=5)
Execution Time: 0.047 ms
```

Leía 39,900 filas para devolver 5 y descartaba 39,895. `huesped_id` es llave foránea, y PostgreSQL **no** crea índices automáticamente en las FK: solo en las llaves primarias y en las restricciones `UNIQUE`. Por eso el script indexa explícitamente las cuatro FK del modelo.

---

## Q2 · Ingresos de un mes

```sql
SELECT SUM(monto) AS ingresos
  FROM pago
 WHERE estado = 'completado'
   AND pagado_en >= '2024-06-01'
   AND pagado_en <  '2024-07-01';
```

**Antes**
```
Aggregate (actual rows=1)
  ->  Seq Scan on pago (actual rows=399)
        Rows Removed by Filter: 35522
        Buffers: shared hit=318
Execution Time: 1.555 ms
```

**Después**
```
Aggregate (actual rows=1)
  Buffers: shared hit=1 read=3
  ->  Index Only Scan using ix_pago_ingresos on pago (actual rows=399)
Execution Time: 0.051 ms
```

Es el mejor caso de la prueba: 4 bloques en lugar de 318, con **Index Only Scan**. El índice es parcial y de cobertura:

```sql
CREATE INDEX ix_pago_ingresos ON pago (pagado_en) INCLUDE (monto)
    WHERE estado = 'completado';
```

- `WHERE estado = 'completado'` lo vuelve parcial: solo indexa las filas que el reporte consulta, así que ocupa menos y no se actualiza al insertar pagos fallidos o reembolsados.
- `INCLUDE (monto)` guarda el monto dentro del índice. Como la consulta solo necesita `pagado_en` y `monto`, PostgreSQL **nunca va a la tabla**: responde con el índice solo.

---

## Q3 · Pagos de una reservación

```sql
SELECT id, monto, metodo, estado, pagado_en FROM pago WHERE reservacion_id = 21001;
```

**Antes**
```
Seq Scan on pago (actual rows=1)
  Rows Removed by Filter: 35920
  Buffers: shared hit=318
Execution Time: 0.836 ms
```

**Después**
```
Index Scan using ix_pago_reservacion on pago (actual rows=1)
  Buffers: shared hit=1 read=2
Execution Time: 0.021 ms
```

De 318 bloques a 3 para devolver una fila. Es la consulta más frecuente del sistema: la app la ejecuta en cada pantalla de detalle de reservación y dentro de `registrar_pago()` y `hacer_check_out()` para calcular el saldo.

---

## Q4 · Búsqueda de huésped por nombre parcial

```sql
SELECT id, nombre, apellido, email
  FROM huesped
 WHERE (nombre || ' ' || apellido) ILIKE '%iego Varg%';
```

**Antes**
```
Seq Scan on huesped (actual rows=27)
  Rows Removed by Filter: 7973
  Buffers: shared hit=119
Execution Time: 2.114 ms
```

**Después**
```
Bitmap Heap Scan on huesped (actual rows=27)
  Buffers: shared hit=42
  ->  Bitmap Index Scan on ix_huesped_nombre_trgm (actual rows=27)
        Buffers: shared hit=15
Execution Time: 0.146 ms
```

Un índice B-tree normal **no sirve** para `ILIKE '%texto%'`: el comodín inicial impide aprovechar el orden del árbol. La solución es un índice GIN de trigramas con la extensión `pg_trgm`:

```sql
CREATE EXTENSION pg_trgm;
CREATE INDEX ix_huesped_nombre_trgm
    ON huesped USING gin ((nombre || ' ' || apellido) gin_trgm_ops);
```

Es un índice **sobre una expresión**, así que la consulta debe escribir la concatenación exactamente igual para poder usarlo. Si la app busca por `nombre ILIKE ... OR apellido ILIKE ...` el índice no entra.

---

## Q5 · Ocupación por mes

```sql
SELECT date_trunc('month', check_in) AS mes, count(*) AS reservas
  FROM reservacion
 WHERE check_in >= '2024-01-01' AND check_in < '2025-01-01'
 GROUP BY 1 ORDER BY 1;
```

**Antes**
```
HashAggregate (actual rows=12)
  ->  Seq Scan on reservacion (actual rows=5244)
        Rows Removed by Filter: 34656
        Buffers: shared hit=1156
Execution Time: 1.710 ms
```

**Después**
```
HashAggregate (actual rows=12)
  Buffers: shared hit=1 read=6
  ->  Index Only Scan using ix_reservacion_check_in on reservacion (actual rows=5244)
Execution Time: 0.754 ms
```

La mejora en tiempo es la más modesta (2.3×) porque la consulta sí necesita leer 5,244 filas y agruparlas, y ese trabajo no desaparece. Pero en bloques pasó de 1,156 a 7: el `count(*)` se resuelve con **Index Only Scan**, sin tocar la tabla ni una vez.

---

## Q6 · Disponibilidad — ya estaba cubierta

```sql
SELECT 1 FROM reservacion r
 WHERE r.habitacion_id = 30
   AND r.estado IN ('pendiente','confirmada','en_curso')
   AND daterange(r.check_in, r.check_out, '[)') && daterange('2027-07-10','2027-07-12','[)');
```

```
Bitmap Heap Scan on reservacion r (actual rows=1)
  ->  Bitmap Index Scan on no_traslape (actual rows=1)
        Index Cond: ((habitacion_id = 30) AND (daterange(...) && '[2027-07-10,2027-07-12)'))
Buffers: shared hit=4
```

Idéntico antes y después, y es un resultado importante: **el `EXCLUDE` constraint de `02_concurrencia.sql` creó un índice GiST que el planner ya estaba usando**. La consulta más crítica del sistema —la de disponibilidad, que corre en cada búsqueda y dentro de `reservar()`— ya estaba indexada como efecto secundario de la restricción de integridad.

No hizo falta agregar nada, y agregar un índice propio habría sido duplicar 1,392 kB para nada. Es el argumento de diseño más limpio de esta sección: la restricción que garantiza la integridad y el índice que da el rendimiento son el mismo objeto físico.

---

## Q7 · Historial de una habitación, y el papel de `random_page_cost`

```sql
SELECT id, check_in, check_out, estado, total FROM reservacion
 WHERE habitacion_id = 30 AND check_in >= '2024-01-01' AND check_in < '2025-01-01'
 ORDER BY check_in DESC;
```

Con el costeo por omisión (`random_page_cost = 4`) el planner usa el índice compuesto, pero como *Bitmap Index Scan*, que pierde el orden y obliga a ordenar después:
```
Bitmap Index Scan on ix_reservacion_habitacion_fechas (actual rows=92)
  Buffers: shared hit=78 read=3
Execution Time: 0.138 ms
```

Con `random_page_cost = 1.1` elige un *Index Scan* directo, que entrega las filas ya ordenadas por `check_in DESC` y no necesita paso de ordenamiento:
```
Index Scan using ix_reservacion_habitacion_fechas on reservacion (actual rows=92)
  Buffers: shared hit=78
Execution Time: 0.083 ms
```

1.7× más rápido. El valor por omisión de `random_page_cost` (4.0) asume que una lectura aleatoria cuesta cuatro veces más que una secuencial, lo cual era cierto en discos mecánicos; en SSD la diferencia es mínima. Recomendación para `postgresql.conf`:

```
random_page_cost = 1.1
effective_cache_size = 3GB
```

`effective_cache_size` no reserva memoria: solo le dice al planner cuánta caché del sistema puede suponer. Con el valor por omisión (4GB en PG16, pero bajo en instalaciones viejas) el planner subestima el beneficio de los índices y se inclina de más por los *seq scan*.

---

## Costo de los índices

| Concepto | Tamaño |
|---|---|
| Datos de `reservacion` | 9,248 kB |
| `reservacion` con sus índices | 14 MB |
| Todos los índices del esquema | 11 MB |

Los índices suman más que los propios datos de la tabla, y cada `INSERT` o `UPDATE` debe actualizarlos todos. Es el intercambio de siempre: lecturas rápidas a cambio de escrituras más lentas y más disco. Se justifica porque el sistema lee muchísimo más de lo que escribe: cada búsqueda de disponibilidad consulta, cada reservación escribe una sola vez.

Los índices parciales mitigan ese costo. `ix_reservacion_activas_fecha` ocupa 152 kB contra los 288 kB de `ix_reservacion_check_in`, que indexa la misma columna sin filtro, porque solo incluye las reservaciones en estado activo. Lo mismo aplica a `ix_pago_ingresos` y a `ix_outbox_pendientes`, que en operación normal está casi vacío porque la cola de reintentos a MongoDB se procesa y se vacía.
