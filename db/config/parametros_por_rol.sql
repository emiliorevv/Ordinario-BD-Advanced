ALTER ROLE app_recepcion SET statement_timeout = '30s';
ALTER ROLE app_recepcion SET lock_timeout = '5s';
ALTER ROLE app_recepcion SET idle_in_transaction_session_timeout = '60s';

ALTER ROLE app_gerencia SET statement_timeout = '120s';
ALTER ROLE app_gerencia SET lock_timeout = '10s';
ALTER ROLE app_gerencia SET idle_in_transaction_session_timeout = '120s';

ALTER ROLE app_auditoria SET statement_timeout = '300s';
ALTER ROLE app_auditoria SET default_transaction_read_only = on;
