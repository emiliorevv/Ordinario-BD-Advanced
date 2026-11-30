DROP FUNCTION IF EXISTS reservar(INT, INT, DATE, DATE, NUMERIC, TEXT, INT, VARCHAR, SMALLINT);
DROP FUNCTION IF EXISTS registrar_pago(INT, NUMERIC, TEXT, VARCHAR);
DROP FUNCTION IF EXISTS cancelar_reservacion(INT, INT);
DROP FUNCTION IF EXISTS hacer_check_in(INT, INT);
DROP FUNCTION IF EXISTS hacer_check_out(INT, INT);
DROP FUNCTION IF EXISTS actualizar_tarifa(INT, NUMERIC, INT, INT);
DROP FUNCTION IF EXISTS programar_tarifa(INT, NUMERIC, DATE, INT);
DROP FUNCTION IF EXISTS habitaciones_disponibles(DATE, DATE, INT);
DROP FUNCTION IF EXISTS fn_precio_vigente(INT, DATE);

CREATE OR REPLACE FUNCTION fn_precio_vigente(p_tipo INT, p_fecha DATE)
RETURNS NUMERIC AS $$
DECLARE
    v_precio NUMERIC(10,2);
BEGIN
    SELECT precio_noche
      INTO v_precio
      FROM tarifa
     WHERE tipo_id = p_tipo
       AND vigente_desde <= p_fecha
     ORDER BY vigente_desde DESC
     LIMIT 1;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'No hay tarifa vigente para el tipo % en la fecha %',
            p_tipo, p_fecha
            USING ERRCODE = 'P0001',
                  HINT = 'Registre una tarifa con vigente_desde menor o igual a esa fecha.';
    END IF;

    RETURN v_precio;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION habitaciones_disponibles(
    p_in   DATE,
    p_out  DATE,
    p_tipo INT DEFAULT NULL
)
RETURNS TABLE (
    habitacion_id INT,
    numero        VARCHAR(10),
    tipo_id       INT,
    tipo          VARCHAR(50),
    capacidad_max SMALLINT,
    piso          SMALLINT,
    precio_noche  NUMERIC(10,2),
    total_estancia NUMERIC(12,2)
) AS $$
BEGIN
    IF p_out <= p_in THEN
        RAISE EXCEPTION 'check_out (%) debe ser posterior a check_in (%)', p_out, p_in
            USING ERRCODE = 'P0001';
    END IF;

    RETURN QUERY
    SELECT h.id,
           h.numero,
           t.id,
           t.nombre,
           t.capacidad_max,
           h.piso,
           fn_precio_vigente(t.id, p_in),
           fn_precio_vigente(t.id, p_in) * (p_out - p_in)
      FROM habitacion h
      JOIN tipo_habitacion t ON t.id = h.tipo_id
     WHERE h.estado = 'activa'
       AND (p_tipo IS NULL OR h.tipo_id = p_tipo)
       AND NOT EXISTS (
           SELECT 1
             FROM reservacion r
            WHERE r.habitacion_id = h.id
              AND r.estado IN ('pendiente', 'confirmada', 'en_curso')
              AND daterange(r.check_in, r.check_out, '[)')
                  && daterange(p_in, p_out, '[)')
       )
     ORDER BY h.piso, h.numero;
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION reservar(
    p_huesped       INT,
    p_habitacion    INT,
    p_in            DATE,
    p_out           DATE,
    p_monto         NUMERIC,
    p_metodo        TEXT,
    p_empleado      INT,
    p_referencia    VARCHAR DEFAULT NULL,
    p_num_huespedes SMALLINT DEFAULT 1
)
RETURNS INT AS $$
DECLARE
    v_id            INT;
    v_precio        NUMERIC(10,2);
    v_tipo          INT;
    v_estado_hab    estado_habitacion;
    v_metodo        metodo_pago;
    v_total         NUMERIC(12,2);
BEGIN
    IF p_out <= p_in THEN
        RAISE EXCEPTION 'check_out (%) debe ser posterior a check_in (%)', p_out, p_in
            USING ERRCODE = 'P0001';
    END IF;

    IF p_monto IS NULL OR p_monto <= 0 THEN
        RAISE EXCEPTION 'El monto del pago inicial debe ser mayor que cero'
            USING ERRCODE = 'P0001';
    END IF;

    BEGIN
        v_metodo := p_metodo::metodo_pago;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION 'Metodo de pago invalido: %', p_metodo
            USING ERRCODE = 'P0001',
                  HINT = 'Valores validos: efectivo, tarjeta_credito, tarjeta_debito, transferencia.';
    END;

    IF v_metodo <> 'efectivo' AND p_referencia IS NULL THEN
        RAISE EXCEPTION 'Los pagos con % requieren referencia de autorizacion', v_metodo
            USING ERRCODE = 'P0001';
    END IF;

    SELECT tipo_id, estado
      INTO v_tipo, v_estado_hab
      FROM habitacion
     WHERE id = p_habitacion
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La habitacion % no existe', p_habitacion
            USING ERRCODE = 'P0001';
    END IF;

    IF v_estado_hab <> 'activa' THEN
        RAISE EXCEPTION 'La habitacion % no esta disponible (estado: %)',
            p_habitacion, v_estado_hab
            USING ERRCODE = 'P0001';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM reservacion r
         WHERE r.habitacion_id = p_habitacion
           AND r.estado IN ('pendiente', 'confirmada', 'en_curso')
           AND daterange(r.check_in, r.check_out, '[)')
               && daterange(p_in, p_out, '[)')
    ) THEN
        RAISE EXCEPTION 'La habitacion % ya esta reservada entre % y %',
            p_habitacion, p_in, p_out
            USING ERRCODE = '23P01';
    END IF;

    v_precio := fn_precio_vigente(v_tipo, p_in);
    v_total  := v_precio * (p_out - p_in);

    IF p_monto > v_total THEN
        RAISE EXCEPTION 'El pago (%) excede el total de la estancia (%)',
            p_monto, v_total
            USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO reservacion (huesped_id, habitacion_id, empleado_id,
                             check_in, check_out, precio_noche,
                             num_huespedes, estado)
    VALUES (p_huesped, p_habitacion, p_empleado,
            p_in, p_out, v_precio,
            p_num_huespedes, 'confirmada')
    RETURNING id INTO v_id;

    INSERT INTO pago (reservacion_id, monto, metodo, estado, referencia)
    VALUES (v_id, p_monto, v_metodo, 'completado', p_referencia);

    RETURN v_id;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION registrar_pago(
    p_reservacion INT,
    p_monto       NUMERIC,
    p_metodo      TEXT,
    p_referencia  VARCHAR DEFAULT NULL
)
RETURNS INT AS $$
DECLARE
    v_pago_id   INT;
    v_metodo    metodo_pago;
    v_total     NUMERIC(12,2);
    v_pagado    NUMERIC(12,2);
    v_estado    estado_reservacion;
BEGIN
    IF p_monto IS NULL OR p_monto <= 0 THEN
        RAISE EXCEPTION 'El monto debe ser mayor que cero'
            USING ERRCODE = 'P0001';
    END IF;

    BEGIN
        v_metodo := p_metodo::metodo_pago;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION 'Metodo de pago invalido: %', p_metodo
            USING ERRCODE = 'P0001';
    END;

    SELECT estado, total
      INTO v_estado, v_total
      FROM reservacion
     WHERE id = p_reservacion
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La reservacion % no existe', p_reservacion
            USING ERRCODE = 'P0001';
    END IF;

    IF v_estado IN ('cancelada', 'no_show') THEN
        RAISE EXCEPTION 'No se puede pagar una reservacion en estado %', v_estado
            USING ERRCODE = 'P0001';
    END IF;

    SELECT COALESCE(SUM(monto), 0)
      INTO v_pagado
      FROM pago
     WHERE reservacion_id = p_reservacion
       AND estado = 'completado';

    IF v_pagado + p_monto > v_total THEN
        RAISE EXCEPTION 'El pago excede el saldo pendiente (total %, pagado %, saldo %)',
            v_total, v_pagado, v_total - v_pagado
            USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO pago (reservacion_id, monto, metodo, estado, referencia)
    VALUES (p_reservacion, p_monto, v_metodo, 'completado', p_referencia)
    RETURNING id INTO v_pago_id;

    IF v_estado = 'pendiente' THEN
        UPDATE reservacion SET estado = 'confirmada' WHERE id = p_reservacion;
    END IF;

    RETURN v_pago_id;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION cancelar_reservacion(
    p_reservacion INT,
    p_empleado    INT
)
RETURNS VOID AS $$
DECLARE
    v_estado   estado_reservacion;
    v_puesto   puesto_empleado;
    v_pagado   NUMERIC(12,2);
BEGIN
    SELECT puesto INTO v_puesto FROM empleado WHERE id = p_empleado AND activo;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'El empleado % no existe o esta inactivo', p_empleado
            USING ERRCODE = 'P0001';
    END IF;

    SELECT estado INTO v_estado
      FROM reservacion
     WHERE id = p_reservacion
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La reservacion % no existe', p_reservacion
            USING ERRCODE = 'P0001';
    END IF;

    IF v_estado IN ('cancelada', 'finalizada') THEN
        RAISE EXCEPTION 'La reservacion % ya esta en estado % y no se puede cancelar',
            p_reservacion, v_estado
            USING ERRCODE = 'P0001';
    END IF;

    SELECT COALESCE(SUM(monto), 0)
      INTO v_pagado
      FROM pago
     WHERE reservacion_id = p_reservacion
       AND estado = 'completado';

    IF v_pagado > 0 AND v_puesto <> 'gerente' THEN
        RAISE EXCEPTION 'Solo un gerente puede cancelar una reservacion con pagos registrados'
            USING ERRCODE = 'P0001';
    END IF;

    UPDATE reservacion SET estado = 'cancelada' WHERE id = p_reservacion;

    IF v_pagado > 0 THEN
        UPDATE pago
           SET estado = 'reembolsado'
         WHERE reservacion_id = p_reservacion
           AND estado = 'completado';
    END IF;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION hacer_check_in(
    p_reservacion INT,
    p_empleado    INT
)
RETURNS VOID AS $$
DECLARE
    v_estado estado_reservacion;
BEGIN
    SELECT estado INTO v_estado
      FROM reservacion
     WHERE id = p_reservacion
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La reservacion % no existe', p_reservacion
            USING ERRCODE = 'P0001';
    END IF;

    IF v_estado <> 'confirmada' THEN
        RAISE EXCEPTION 'Solo una reservacion confirmada admite check-in (estado actual: %)',
            v_estado
            USING ERRCODE = 'P0001';
    END IF;

    UPDATE reservacion
       SET estado        = 'en_curso',
           check_in_real = now(),
           empleado_id   = p_empleado
     WHERE id = p_reservacion;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION hacer_check_out(
    p_reservacion INT,
    p_empleado    INT
)
RETURNS VOID AS $$
DECLARE
    v_estado estado_reservacion;
    v_total  NUMERIC(12,2);
    v_pagado NUMERIC(12,2);
BEGIN
    SELECT estado, total
      INTO v_estado, v_total
      FROM reservacion
     WHERE id = p_reservacion
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La reservacion % no existe', p_reservacion
            USING ERRCODE = 'P0001';
    END IF;

    IF v_estado <> 'en_curso' THEN
        RAISE EXCEPTION 'Solo una reservacion en curso admite check-out (estado actual: %)',
            v_estado
            USING ERRCODE = 'P0001';
    END IF;

    SELECT COALESCE(SUM(monto), 0)
      INTO v_pagado
      FROM pago
     WHERE reservacion_id = p_reservacion
       AND estado = 'completado';

    IF v_pagado < v_total THEN
        RAISE EXCEPTION 'La estancia tiene un saldo pendiente de % y no se puede cerrar',
            v_total - v_pagado
            USING ERRCODE = 'P0001';
    END IF;

    UPDATE reservacion
       SET estado         = 'finalizada',
           check_out_real = now(),
           empleado_id    = p_empleado
     WHERE id = p_reservacion;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION actualizar_tarifa(
    p_tarifa   INT,
    p_precio   NUMERIC,
    p_version  INT,
    p_empleado INT
)
RETURNS INT AS $$
DECLARE
    v_puesto  puesto_empleado;
    v_version INT;
BEGIN
    SELECT puesto INTO v_puesto FROM empleado WHERE id = p_empleado AND activo;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'El empleado % no existe o esta inactivo', p_empleado
            USING ERRCODE = 'P0001';
    END IF;

    IF v_puesto <> 'gerente' THEN
        RAISE EXCEPTION 'Solo un gerente puede modificar tarifas'
            USING ERRCODE = 'P0001';
    END IF;

    IF p_precio IS NULL OR p_precio <= 0 THEN
        RAISE EXCEPTION 'El precio debe ser mayor que cero'
            USING ERRCODE = 'P0001';
    END IF;

    UPDATE tarifa
       SET precio_noche = p_precio
     WHERE id = p_tarifa
       AND version = p_version
    RETURNING version INTO v_version;

    IF NOT FOUND THEN
        IF EXISTS (SELECT 1 FROM tarifa WHERE id = p_tarifa) THEN
            RAISE EXCEPTION 'La tarifa % fue modificada por otro usuario', p_tarifa
                USING ERRCODE = 'P0001',
                      HINT = 'Vuelva a leer la tarifa y reintente con la version actual.';
        ELSE
            RAISE EXCEPTION 'La tarifa % no existe', p_tarifa
                USING ERRCODE = 'P0001';
        END IF;
    END IF;

    RETURN v_version;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;

CREATE OR REPLACE FUNCTION programar_tarifa(
    p_tipo     INT,
    p_precio   NUMERIC,
    p_desde    DATE,
    p_empleado INT
)
RETURNS INT AS $$
DECLARE
    v_puesto puesto_empleado;
    v_id     INT;
BEGIN
    SELECT puesto INTO v_puesto FROM empleado WHERE id = p_empleado AND activo;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'El empleado % no existe o esta inactivo', p_empleado
            USING ERRCODE = 'P0001';
    END IF;

    IF v_puesto <> 'gerente' THEN
        RAISE EXCEPTION 'Solo un gerente puede registrar tarifas'
            USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO tarifa (tipo_id, precio_noche, vigente_desde)
    VALUES (p_tipo, p_precio, p_desde)
    RETURNING id INTO v_id;

    RETURN v_id;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp;
