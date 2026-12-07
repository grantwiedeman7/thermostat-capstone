#!/bin/sh
set -eu
if [ -z "$READINGS_DELETE_PASSWORD" ]; then exit 0; fi
psql -v ON_ERROR_STOP=1 -v role_password="$READINGS_DELETE_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE readings_maintainer LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'readings_maintainer') \gexec
SELECT format('ALTER ROLE readings_maintainer PASSWORD %L', :'role_password') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO readings_maintainer', current_database()) \gexec
GRANT USAGE ON SCHEMA public TO readings_maintainer;
GRANT SELECT, DELETE ON TABLE public.thermostat_readings TO readings_maintainer;
GRANT SELECT, DELETE ON TABLE public.collector_poll_attempts, public.collector_status TO readings_maintainer;
SQL
