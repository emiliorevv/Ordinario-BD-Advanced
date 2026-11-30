\if :{?clave_recepcion}
\else
  \set clave_recepcion ''
\endif

\if :{?clave_gerencia}
\else
  \set clave_gerencia ''
\endif

\if :{?clave_auditoria}
\else
  \set clave_auditoria ''
\endif

DO $$
DECLARE
    v_rol TEXT;
BEGIN
    FOR v_rol IN
        SELECT unnest(ARRAY['app_recepcion', 'app_gerencia', 'app_auditoria',
                            'rol_recepcionista', 'rol_gerente', 'rol_auditor'])
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_rol) THEN
            EXECUTE format('REASSIGN OWNED BY %I TO CURRENT_USER', v_rol);
            EXECUTE format('DROP OWNED BY %I', v_rol);
            EXECUTE format('DROP ROLE %I', v_rol);
        END IF;
    END LOOP;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hotel_owner') THEN
        CREATE ROLE hotel_owner NOLOGIN;
    END IF;
END $$;

GRANT hotel_owner TO CURRENT_USER;

GRANT USAGE, CREATE ON SCHEMA public TO hotel_owner;

DO $$
DECLARE
    v_obj TEXT;
BEGIN
    FOR v_obj IN
        SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO hotel_owner', v_obj);
    END LOOP;

    FOR v_obj IN
        SELECT p.oid::regprocedure::text
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.proname IN ('reservar', 'registrar_pago', 'cancelar_reservacion',
                             'hacer_check_in', 'hacer_check_out', 'actualizar_tarifa',
                             'programar_tarifa', 'habitaciones_disponibles',
                             'fn_precio_vigente', 'fn_reservacion_marca_actualizacion',
                             'fn_valida_capacidad_habitacion', 'fn_valida_habitacion_operativa',
                             'fn_tarifa_incrementa_version')
    LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO hotel_owner', v_obj);
    END LOOP;
END $$;

CREATE ROLE rol_recepcionista NOLOGIN;
CREATE ROLE rol_gerente       NOLOGIN;
CREATE ROLE rol_auditor       NOLOGIN;

\o /dev/null
SELECT set_config('hotel.clave_recepcion', :'clave_recepcion', false),
       set_config('hotel.clave_gerencia',  :'clave_gerencia',  false),
       set_config('hotel.clave_auditoria', :'clave_auditoria', false);
\o

DO $$
DECLARE
    v_sin_clave TEXT[] := '{}';
    v_clave     TEXT;
BEGIN
    v_clave := NULLIF(current_setting('hotel.clave_recepcion', true), '');
    IF v_clave IS NULL THEN
        v_clave := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
        v_sin_clave := array_append(v_sin_clave, 'app_recepcion');
    END IF;
    EXECUTE format('CREATE ROLE app_recepcion LOGIN PASSWORD %L IN ROLE rol_recepcionista', v_clave);

    v_clave := NULLIF(current_setting('hotel.clave_gerencia', true), '');
    IF v_clave IS NULL THEN
        v_clave := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
        v_sin_clave := array_append(v_sin_clave, 'app_gerencia');
    END IF;
    EXECUTE format('CREATE ROLE app_gerencia LOGIN PASSWORD %L IN ROLE rol_gerente', v_clave);

    v_clave := NULLIF(current_setting('hotel.clave_auditoria', true), '');
    IF v_clave IS NULL THEN
        v_clave := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
        v_sin_clave := array_append(v_sin_clave, 'app_auditoria');
    END IF;
    EXECUTE format('CREATE ROLE app_auditoria LOGIN PASSWORD %L IN ROLE rol_auditor', v_clave);

    IF array_length(v_sin_clave, 1) > 0 THEN
        RAISE WARNING 'sin clave en el .env: %', array_to_string(v_sin_clave, ', ');
        RAISE WARNING 'se les asigno una clave aleatoria irrecuperable; no podran conectarse hasta que se les ponga una con ALTER ROLE';
    END IF;
END $$;

GRANT rol_recepcionista TO rol_gerente;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO hotel_owner;
GRANT USAGE ON SCHEMA public TO rol_recepcionista, rol_gerente, rol_auditor;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;

REVOKE ALL ON FUNCTION reservar(INT, INT, DATE, DATE, NUMERIC, TEXT, INT, VARCHAR, SMALLINT) FROM PUBLIC;
REVOKE ALL ON FUNCTION registrar_pago(INT, NUMERIC, TEXT, VARCHAR) FROM PUBLIC;
REVOKE ALL ON FUNCTION cancelar_reservacion(INT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION hacer_check_in(INT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION hacer_check_out(INT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION actualizar_tarifa(INT, NUMERIC, INT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION programar_tarifa(INT, NUMERIC, DATE, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION habitaciones_disponibles(DATE, DATE, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION fn_precio_vigente(INT, DATE) FROM PUBLIC;

GRANT SELECT ON tipo_habitacion, habitacion, tarifa, huesped, empleado, reservacion, pago
    TO rol_recepcionista;

GRANT INSERT, UPDATE ON huesped TO rol_recepcionista;
GRANT INSERT ON pendientes_mongo TO rol_recepcionista;

GRANT EXECUTE ON FUNCTION habitaciones_disponibles(DATE, DATE, INT) TO rol_recepcionista;
GRANT EXECUTE ON FUNCTION fn_precio_vigente(INT, DATE)              TO rol_recepcionista;
GRANT EXECUTE ON FUNCTION reservar(INT, INT, DATE, DATE, NUMERIC, TEXT, INT, VARCHAR, SMALLINT)
    TO rol_recepcionista;
GRANT EXECUTE ON FUNCTION registrar_pago(INT, NUMERIC, TEXT, VARCHAR) TO rol_recepcionista;
GRANT EXECUTE ON FUNCTION hacer_check_in(INT, INT)                    TO rol_recepcionista;
GRANT EXECUTE ON FUNCTION hacer_check_out(INT, INT)                   TO rol_recepcionista;

GRANT UPDATE (estado, notas) ON habitacion TO rol_gerente;
GRANT INSERT, UPDATE ON empleado           TO rol_gerente;
GRANT SELECT, UPDATE ON pendientes_mongo   TO rol_gerente;

GRANT EXECUTE ON FUNCTION cancelar_reservacion(INT, INT)             TO rol_gerente;
GRANT EXECUTE ON FUNCTION actualizar_tarifa(INT, NUMERIC, INT, INT)  TO rol_gerente;
GRANT EXECUTE ON FUNCTION programar_tarifa(INT, NUMERIC, DATE, INT)  TO rol_gerente;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO rol_auditor;
GRANT EXECUTE ON FUNCTION habitaciones_disponibles(DATE, DATE, INT) TO rol_auditor;
GRANT EXECUTE ON FUNCTION fn_precio_vigente(INT, DATE)              TO rol_auditor;

ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO rol_auditor;
