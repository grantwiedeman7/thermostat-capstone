#!/bin/sh
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v writer_user="$COLLECTOR_WRITER_USER" \
  -v writer_password="$COLLECTOR_WRITER_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'writer_user', :'writer_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'writer_user') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), :'writer_user') \gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'writer_user') \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE ON thermostats TO %I', :'writer_user') \gexec
SELECT format('GRANT SELECT, INSERT ON thermostat_readings TO %I', :'writer_user') \gexec
SELECT format('GRANT SELECT, INSERT ON collector_poll_attempts TO %I', :'writer_user') \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE ON collector_status TO %I', :'writer_user') \gexec
SQL
