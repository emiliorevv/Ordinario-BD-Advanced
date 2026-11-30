\if :{?habitaciones}
\else
  \set habitaciones 20
\endif

\if :{?huespedes}
\else
  \set huespedes 50
\endif

\if :{?reservas_por_habitacion}
\else
  \set reservas_por_habitacion 5
\endif

TRUNCATE pago, reservacion, pendientes_mongo, tarifa, habitacion,
         tipo_habitacion, huesped, empleado RESTART IDENTITY CASCADE;

INSERT INTO tipo_habitacion (nombre, descripcion, capacidad_max, num_camas, metros_cuadrados) VALUES
  ('Sencilla',      'Una cama individual, escritorio y bano completo',        1, 1, 18.00),
  ('Doble',         'Dos camas matrimoniales',                                4, 2, 28.00),
  ('Doble Deluxe',  'Dos camas matrimoniales con vista a la ciudad',          4, 2, 34.00),
  ('Suite Junior',  'Cama king size y sala de estar',                         3, 1, 45.00),
  ('Suite',         'Cama king size, sala, comedor y jacuzzi',                 4, 2, 62.00),
  ('Penthouse',     'Dos recamaras, terraza privada y cocina equipada',        6, 3, 95.00);

INSERT INTO tarifa (tipo_id, precio_noche, vigente_desde) VALUES
  (1,  950.00, '2020-01-01'),
  (2, 1450.00, '2020-01-01'),
  (3, 1800.00, '2020-01-01'),
  (4, 2600.00, '2020-01-01'),
  (5, 3900.00, '2020-01-01'),
  (6, 7200.00, '2020-01-01');

INSERT INTO tarifa (tipo_id, precio_noche, vigente_desde) VALUES
  (1, 1100.00, '2026-12-15'),
  (2, 1700.00, '2026-12-15'),
  (3, 2100.00, '2026-12-15'),
  (4, 3000.00, '2026-12-15'),
  (5, 4500.00, '2026-12-15'),
  (6, 8400.00, '2026-12-15');

INSERT INTO habitacion (numero, tipo_id, piso, estado)
SELECT ((1 + (g - 1) / 10) * 100 + ((g - 1) % 10 + 1))::text,
       1 + (g % 6),
       (1 + (g - 1) / 10)::smallint,
       CASE WHEN g % 17 = 0 THEN 'mantenimiento'::estado_habitacion
            ELSE 'activa'::estado_habitacion
       END
FROM generate_series(1, :habitaciones) g;

INSERT INTO huesped (nombre, apellido, email, telefono, documento_identidad,
                     fecha_nacimiento, nacionalidad)
SELECT (ARRAY['Ana','Beto','Carla','Diego','Elena','Fabrizio','Gabriela','Hugo',
              'Irene','Javier','Karla','Luis','Marina','Nestor','Olivia','Pablo',
              'Quetzal','Rosa','Sergio','Tania'])[1 + (g % 20)],
       (ARRAY['Lopez','Ruiz','Mora','Diaz','Vargas','Castro','Nunez','Reyes',
              'Soto','Vega','Herrera','Iniesta','Jimenez','Mendoza','Ortiz'])[1 + ((g / 20) % 15)],
       'huesped' || g || '@correo.com',
       '55' || lpad(g::text, 8, '0'),
       'DOC' || lpad(g::text, 10, '0'),
       (CURRENT_DATE - INTERVAL '18 years')::date - ((g * 137) % 18250),
       (ARRAY['Mexicana','Mexicana','Mexicana','Estadounidense','Canadiense',
              'Espanola','Argentina','Colombiana'])[1 + (g % 8)]
FROM generate_series(1, :huespedes) g;

INSERT INTO empleado (nombre, apellido, email, puesto, usuario_bd, contratado_en) VALUES
  ('Luis',   'Mora',    'luis.mora@hotel.com',    'recepcionista', 'app_recepcion', '2024-03-01'),
  ('Elena',  'Cruz',    'elena.cruz@hotel.com',   'recepcionista', 'app_recepcion', '2025-01-15'),
  ('Marco',  'Salas',   'marco.salas@hotel.com',  'recepcionista', 'app_recepcion', '2026-06-01'),
  ('Sofia',  'Diaz',    'sofia.diaz@hotel.com',   'gerente',       'app_gerencia',  '2022-09-12'),
  ('Ricardo','Aguilar', 'ricardo.ag@hotel.com',   'auditor',       'app_auditoria', '2023-11-20');

INSERT INTO reservacion (huesped_id, habitacion_id, empleado_id,
                         check_in, check_out, precio_noche, num_huespedes, estado)
SELECT 1 + ((h.id * 977 + k * 1031) % :huespedes),
       h.id,
       1 + (k % 3),
       d.ci,
       d.ci + 3,
       fn_precio_vigente(h.tipo_id, d.ci),
       LEAST(1 + ((h.id + k) % 2), t.capacidad_max)::smallint,
       CASE
         WHEN d.ci + 3 <= CURRENT_DATE THEN 'finalizada'::estado_reservacion
         WHEN d.ci     <= CURRENT_DATE THEN 'en_curso'::estado_reservacion
         ELSE 'confirmada'::estado_reservacion
       END
FROM habitacion h
JOIN tipo_habitacion t ON t.id = h.tipo_id
CROSS JOIN generate_series(0, :reservas_por_habitacion - 1) k
CROSS JOIN LATERAL (
    SELECT (CURRENT_DATE - (:reservas_por_habitacion * 2) + (k * 4))::date AS ci
) d
WHERE h.estado = 'activa';

INSERT INTO pago (reservacion_id, monto, metodo, estado, referencia, pagado_en)
SELECT r.id,
       r.total,
       (ARRAY['efectivo','tarjeta_credito','tarjeta_debito','transferencia'])[1 + (r.id % 4)]::metodo_pago,
       'completado',
       CASE WHEN r.id % 4 = 0 THEN NULL ELSE 'AUTH-' || lpad(r.id::text, 8, '0') END,
       (r.check_in - 5)::timestamptz
FROM reservacion r
WHERE r.estado <> 'confirmada' OR r.id % 5 <> 0;

UPDATE reservacion r
   SET estado = 'pendiente'
 WHERE r.estado = 'confirmada'
   AND NOT EXISTS (SELECT 1 FROM pago p WHERE p.reservacion_id = r.id);

UPDATE reservacion
   SET check_in_real = check_in::timestamptz + INTERVAL '15 hours'
 WHERE estado IN ('en_curso', 'finalizada');

UPDATE reservacion
   SET check_out_real = check_out::timestamptz + INTERVAL '12 hours'
 WHERE estado = 'finalizada';

VACUUM ANALYZE;

SELECT 'tipo_habitacion' AS tabla, count(*) FROM tipo_habitacion
UNION ALL SELECT 'habitacion',  count(*) FROM habitacion
UNION ALL SELECT 'tarifa',      count(*) FROM tarifa
UNION ALL SELECT 'huesped',     count(*) FROM huesped
UNION ALL SELECT 'empleado',    count(*) FROM empleado
UNION ALL SELECT 'reservacion', count(*) FROM reservacion
UNION ALL SELECT 'pago',        count(*) FROM pago;

SELECT estado, count(*) FROM reservacion GROUP BY estado ORDER BY estado;
