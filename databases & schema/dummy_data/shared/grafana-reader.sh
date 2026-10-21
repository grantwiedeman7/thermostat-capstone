#!/bin/bash
set -Eeuo pipefail

# Runs after schema and initial data on a fresh database volume.
# May also be run again to create or refresh Grafana's read-only login.
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=grafana_user="$GRAFANA_DB_USER" \
  --set=grafana_password="$GRAFANA_DB_PASSWORD" <<-'EOSQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'grafana_user', :'grafana_password')
WHERE NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'grafana_user'
) \gexec

SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'grafana_user', :'grafana_password') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), :'grafana_user') \gexec
SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'grafana_user') \gexec
SELECT format(
    'GRANT SELECT ON TABLE public.thermostats, public.thermostat_readings TO %I',
    :'grafana_user'
) \gexec
SELECT format('ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO %I', :'grafana_user') \gexec
EOSQL
