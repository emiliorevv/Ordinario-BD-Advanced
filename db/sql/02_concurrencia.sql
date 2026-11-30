ALTER TABLE reservacion
    DROP CONSTRAINT IF EXISTS no_traslape;

ALTER TABLE reservacion
    ADD CONSTRAINT no_traslape
    EXCLUDE USING gist (
        habitacion_id WITH =,
        daterange(check_in, check_out, '[)') WITH &&
    ) WHERE (estado IN ('pendiente', 'confirmada', 'en_curso'));

CREATE OR REPLACE FUNCTION fn_reservacion_marca_actualizacion()
RETURNS TRIGGER AS $$
BEGIN
    NEW.actualizada_en := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_reservacion_actualizada_en ON reservacion;

CREATE TRIGGER tr_reservacion_actualizada_en
    BEFORE UPDATE ON reservacion
    FOR EACH ROW
    EXECUTE FUNCTION fn_reservacion_marca_actualizacion();

CREATE OR REPLACE FUNCTION fn_valida_capacidad_habitacion()
RETURNS TRIGGER AS $$
DECLARE
    v_capacidad SMALLINT;
BEGIN
    SELECT t.capacidad_max
      INTO v_capacidad
      FROM habitacion h
      JOIN tipo_habitacion t ON t.id = h.tipo_id
     WHERE h.id = NEW.habitacion_id;

    IF NEW.num_huespedes > v_capacidad THEN
        RAISE EXCEPTION
            'La habitacion % admite % huespedes y se solicitaron %',
            NEW.habitacion_id, v_capacidad, NEW.num_huespedes
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_reservacion_capacidad ON reservacion;

CREATE TRIGGER tr_reservacion_capacidad
    BEFORE INSERT OR UPDATE OF habitacion_id, num_huespedes ON reservacion
    FOR EACH ROW
    EXECUTE FUNCTION fn_valida_capacidad_habitacion();

CREATE OR REPLACE FUNCTION fn_valida_habitacion_operativa()
RETURNS TRIGGER AS $$
DECLARE
    v_estado estado_habitacion;
BEGIN
    SELECT estado
      INTO v_estado
      FROM habitacion
     WHERE id = NEW.habitacion_id;

    IF v_estado <> 'activa' THEN
        RAISE EXCEPTION
            'La habitacion % no esta disponible para reservar (estado: %)',
            NEW.habitacion_id, v_estado
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_reservacion_habitacion_operativa ON reservacion;

CREATE TRIGGER tr_reservacion_habitacion_operativa
    BEFORE INSERT ON reservacion
    FOR EACH ROW
    WHEN (NEW.estado IN ('pendiente', 'confirmada'))
    EXECUTE FUNCTION fn_valida_habitacion_operativa();

CREATE OR REPLACE FUNCTION fn_tarifa_incrementa_version()
RETURNS TRIGGER AS $$
BEGIN
    NEW.version := OLD.version + 1;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_tarifa_version ON tarifa;

CREATE TRIGGER tr_tarifa_version
    BEFORE UPDATE ON tarifa
    FOR EACH ROW
    EXECUTE FUNCTION fn_tarifa_incrementa_version();
