CREATE EXTENSION IF NOT EXISTS btree_gist;

DROP TABLE IF EXISTS pendientes_mongo CASCADE;
DROP TABLE IF EXISTS pago             CASCADE;
DROP TABLE IF EXISTS reservacion      CASCADE;
DROP TABLE IF EXISTS tarifa           CASCADE;
DROP TABLE IF EXISTS habitacion       CASCADE;
DROP TABLE IF EXISTS tipo_habitacion  CASCADE;
DROP TABLE IF EXISTS empleado         CASCADE;
DROP TABLE IF EXISTS huesped          CASCADE;

DROP TYPE IF EXISTS estado_outbox      CASCADE;
DROP TYPE IF EXISTS estado_pago        CASCADE;
DROP TYPE IF EXISTS metodo_pago        CASCADE;
DROP TYPE IF EXISTS estado_reservacion CASCADE;
DROP TYPE IF EXISTS estado_habitacion  CASCADE;
DROP TYPE IF EXISTS puesto_empleado    CASCADE;

CREATE TYPE puesto_empleado AS ENUM (
    'recepcionista',
    'gerente',
    'auditor'
);

CREATE TYPE estado_habitacion AS ENUM (
    'activa',
    'mantenimiento',
    'fuera_servicio'
);

CREATE TYPE estado_reservacion AS ENUM (
    'pendiente',
    'confirmada',
    'en_curso',
    'finalizada',
    'cancelada',
    'no_show'
);

CREATE TYPE metodo_pago AS ENUM (
    'efectivo',
    'tarjeta_credito',
    'tarjeta_debito',
    'transferencia'
);

CREATE TYPE estado_pago AS ENUM (
    'pendiente',
    'completado',
    'fallido',
    'reembolsado'
);

CREATE TYPE estado_outbox AS ENUM (
    'pendiente',
    'enviado',
    'fallido'
);

CREATE TABLE tipo_habitacion (
    id               INT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre           VARCHAR(50)  NOT NULL,
    descripcion      TEXT,
    capacidad_max    SMALLINT     NOT NULL,
    num_camas        SMALLINT     NOT NULL DEFAULT 1,
    metros_cuadrados NUMERIC(5,2),

    CONSTRAINT uq_tipo_habitacion_nombre
        UNIQUE (nombre),
    CONSTRAINT ck_tipo_capacidad_positiva
        CHECK (capacidad_max BETWEEN 1 AND 10),
    CONSTRAINT ck_tipo_camas_positivas
        CHECK (num_camas BETWEEN 1 AND 6),
    CONSTRAINT ck_tipo_metros_positivos
        CHECK (metros_cuadrados IS NULL OR metros_cuadrados > 0)
);

CREATE TABLE habitacion (
    id      INT               GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    numero  VARCHAR(10)       NOT NULL,
    tipo_id INT               NOT NULL,
    piso    SMALLINT          NOT NULL,
    estado  estado_habitacion NOT NULL DEFAULT 'activa',
    notas   TEXT,

    CONSTRAINT uq_habitacion_numero
        UNIQUE (numero),
    CONSTRAINT fk_habitacion_tipo
        FOREIGN KEY (tipo_id) REFERENCES tipo_habitacion (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_habitacion_piso
        CHECK (piso BETWEEN 0 AND 50)
);

CREATE TABLE tarifa (
    id            INT           GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo_id       INT           NOT NULL,
    precio_noche  NUMERIC(10,2) NOT NULL,
    vigente_desde DATE          NOT NULL,
    version       INT           NOT NULL DEFAULT 1,
    creada_en     TIMESTAMPTZ   NOT NULL DEFAULT now(),

    CONSTRAINT fk_tarifa_tipo
        FOREIGN KEY (tipo_id) REFERENCES tipo_habitacion (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_tarifa_tipo_vigencia
        UNIQUE (tipo_id, vigente_desde),
    CONSTRAINT ck_tarifa_precio_positivo
        CHECK (precio_noche > 0),
    CONSTRAINT ck_tarifa_version_positiva
        CHECK (version > 0)
);

CREATE TABLE huesped (
    id                  INT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre              VARCHAR(80)  NOT NULL,
    apellido            VARCHAR(80)  NOT NULL,
    email               VARCHAR(120) NOT NULL,
    telefono            VARCHAR(25)  NOT NULL,
    documento_identidad VARCHAR(30)  NOT NULL,
    fecha_nacimiento    DATE,
    nacionalidad        VARCHAR(60),
    registrado_en       TIMESTAMPTZ  NOT NULL DEFAULT now(),

    CONSTRAINT uq_huesped_email
        UNIQUE (email),
    CONSTRAINT uq_huesped_documento
        UNIQUE (documento_identidad),
    CONSTRAINT ck_huesped_email_formato
        CHECK (email ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'),
    CONSTRAINT ck_huesped_mayor_edad
        CHECK (fecha_nacimiento IS NULL
               OR fecha_nacimiento <= CURRENT_DATE - INTERVAL '18 years'),
    CONSTRAINT ck_huesped_nombre_no_vacio
        CHECK (length(trim(nombre)) > 0 AND length(trim(apellido)) > 0)
);

CREATE TABLE empleado (
    id            INT             GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre        VARCHAR(80)     NOT NULL,
    apellido      VARCHAR(80)     NOT NULL,
    email         VARCHAR(120)    NOT NULL,
    puesto        puesto_empleado NOT NULL,
    usuario_bd    VARCHAR(63),
    activo        BOOLEAN         NOT NULL DEFAULT TRUE,
    contratado_en DATE            NOT NULL DEFAULT CURRENT_DATE,

    CONSTRAINT uq_empleado_email
        UNIQUE (email),
    CONSTRAINT uq_empleado_usuario_bd
        UNIQUE (usuario_bd),
    CONSTRAINT ck_empleado_email_formato
        CHECK (email ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'),
    CONSTRAINT ck_empleado_nombre_no_vacio
        CHECK (length(trim(nombre)) > 0 AND length(trim(apellido)) > 0)
);

CREATE TABLE reservacion (
    id             INT                GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    huesped_id     INT                NOT NULL,
    habitacion_id  INT                NOT NULL,
    empleado_id    INT                NOT NULL,
    check_in       DATE               NOT NULL,
    check_out      DATE               NOT NULL,
    precio_noche   NUMERIC(10,2)      NOT NULL,
    num_huespedes  SMALLINT           NOT NULL DEFAULT 1,
    estado         estado_reservacion NOT NULL DEFAULT 'pendiente',
    creada_en      TIMESTAMPTZ        NOT NULL DEFAULT now(),
    actualizada_en TIMESTAMPTZ        NOT NULL DEFAULT now(),
    check_in_real  TIMESTAMPTZ,
    check_out_real TIMESTAMPTZ,
    noches         INT           GENERATED ALWAYS AS (check_out - check_in) STORED,
    total          NUMERIC(12,2) GENERATED ALWAYS AS
                       (precio_noche * (check_out - check_in)) STORED,

    CONSTRAINT fk_reservacion_huesped
        FOREIGN KEY (huesped_id) REFERENCES huesped (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_reservacion_habitacion
        FOREIGN KEY (habitacion_id) REFERENCES habitacion (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_reservacion_empleado
        FOREIGN KEY (empleado_id) REFERENCES empleado (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_reservacion_fechas
        CHECK (check_out > check_in),
    CONSTRAINT ck_reservacion_estancia_maxima
        CHECK (check_out - check_in <= 365),
    CONSTRAINT ck_reservacion_precio_positivo
        CHECK (precio_noche > 0),
    CONSTRAINT ck_reservacion_num_huespedes
        CHECK (num_huespedes BETWEEN 1 AND 10),
    CONSTRAINT ck_reservacion_checkout_despues_checkin
        CHECK (check_out_real IS NULL
               OR check_in_real IS NULL
               OR check_out_real >= check_in_real),
    CONSTRAINT ck_reservacion_checkout_requiere_checkin
        CHECK (check_out_real IS NULL OR check_in_real IS NOT NULL)
);

CREATE TABLE pago (
    id             INT           GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reservacion_id INT           NOT NULL,
    monto          NUMERIC(12,2) NOT NULL,
    metodo         metodo_pago   NOT NULL,
    estado         estado_pago   NOT NULL DEFAULT 'completado',
    referencia     VARCHAR(80),
    pagado_en      TIMESTAMPTZ   NOT NULL DEFAULT now(),

    CONSTRAINT fk_pago_reservacion
        FOREIGN KEY (reservacion_id) REFERENCES reservacion (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_pago_referencia
        UNIQUE (referencia),
    CONSTRAINT ck_pago_monto_positivo
        CHECK (monto > 0),
    CONSTRAINT ck_pago_referencia_electronica
        CHECK (metodo = 'efectivo' OR referencia IS NOT NULL)
);

CREATE TABLE pendientes_mongo (
    id                BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    coleccion_destino VARCHAR(40)   NOT NULL,
    operacion         VARCHAR(20)   NOT NULL,
    payload           JSONB         NOT NULL,
    estado            estado_outbox NOT NULL DEFAULT 'pendiente',
    intentos          SMALLINT      NOT NULL DEFAULT 0,
    ultimo_error      TEXT,
    creado_en         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    procesado_en      TIMESTAMPTZ,

    CONSTRAINT ck_outbox_coleccion
        CHECK (coleccion_destino IN ('resenas', 'perfiles_huesped', 'bitacora')),
    CONSTRAINT ck_outbox_operacion
        CHECK (operacion IN ('insert', 'update', 'delete')),
    CONSTRAINT ck_outbox_intentos
        CHECK (intentos >= 0),
    CONSTRAINT ck_outbox_procesado_coherente
        CHECK ((estado = 'enviado') = (procesado_en IS NOT NULL))
);
