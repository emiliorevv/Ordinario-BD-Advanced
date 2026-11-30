CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS ix_habitacion_tipo
    ON habitacion (tipo_id);

CREATE INDEX IF NOT EXISTS ix_reservacion_huesped
    ON reservacion (huesped_id);

CREATE INDEX IF NOT EXISTS ix_reservacion_empleado
    ON reservacion (empleado_id);

CREATE INDEX IF NOT EXISTS ix_pago_reservacion
    ON pago (reservacion_id);

CREATE INDEX IF NOT EXISTS ix_reservacion_check_in
    ON reservacion (check_in);

CREATE INDEX IF NOT EXISTS ix_reservacion_activas_fecha
    ON reservacion (check_in)
    WHERE estado IN ('pendiente', 'confirmada', 'en_curso');

CREATE INDEX IF NOT EXISTS ix_reservacion_habitacion_fechas
    ON reservacion (habitacion_id, check_in DESC);

CREATE INDEX IF NOT EXISTS ix_pago_ingresos
    ON pago (pagado_en) INCLUDE (monto)
    WHERE estado = 'completado';

CREATE INDEX IF NOT EXISTS ix_huesped_nombre_trgm
    ON huesped USING gin ((nombre || ' ' || apellido) gin_trgm_ops);

CREATE INDEX IF NOT EXISTS ix_outbox_pendientes
    ON pendientes_mongo (creado_en)
    WHERE estado = 'pendiente';

ANALYZE tipo_habitacion;
ANALYZE habitacion;
ANALYZE tarifa;
ANALYZE huesped;
ANALYZE empleado;
ANALYZE reservacion;
ANALYZE pago;
ANALYZE pendientes_mongo;
