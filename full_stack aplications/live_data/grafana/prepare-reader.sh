#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 -v reader_password="$READER_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE grafana_reader LOGIN PASSWORD %L', :'reader_password') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='grafana_reader') \gexec
SELECT format('ALTER ROLE grafana_reader PASSWORD %L', :'reader_password') \gexec
GRANT USAGE ON SCHEMA public TO grafana_reader;
SQL
if [ "$PGDATABASE" = weather ]; then
  psql -v ON_ERROR_STOP=1 -c 'CREATE TABLE IF NOT EXISTS outdoor_temps (station_id text NOT NULL, observed_at timestamptz NOT NULL, temp_c numeric, temp_f numeric, PRIMARY KEY(station_id,observed_at)); GRANT SELECT ON outdoor_temps TO grafana_reader;'
else
  psql -v ON_ERROR_STOP=1 -c 'GRANT SELECT ON thermostats, thermostat_readings, collector_poll_attempts, collector_status, thermostat_address_events, thermostat_address_status TO grafana_reader;'
fi
