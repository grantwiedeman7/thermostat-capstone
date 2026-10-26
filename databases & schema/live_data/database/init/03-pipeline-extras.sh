#!/bin/sh
# Adds what the dashboards and weather service need on top of Ted's collector tables.
# Runs automatically on a NEW database volume (after 00-schema, 01-migration, 02-writer).
# Safe to run again on an existing database (everything is IF NOT EXISTS / OR REPLACE):
#   docker compose exec db sh /docker-entrypoint-initdb.d/03-pipeline-extras.sh
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v writer_user="$COLLECTOR_WRITER_USER" \
  -v grafana_password="$GRAFANA_DB_PASSWORD" <<'SQL'
-- 1. Grafana's read-only login.
SELECT format('CREATE ROLE grafana_reader LOGIN PASSWORD %L', :'grafana_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grafana_reader') \gexec
SELECT format('ALTER ROLE grafana_reader WITH LOGIN PASSWORD %L', :'grafana_password') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO grafana_reader', current_database()) \gexec

-- 2. Inventory columns filled from General Services' sheet (the collector writes them when present).
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS status text;       -- active / pending / retired / removed
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS mac_address text;

-- 3. History of every inventory change, so anyone can see adds, IP moves and retirements in Grafana.
CREATE TABLE IF NOT EXISTS thermostat_changes (
    change_id     bigserial PRIMARY KEY,
    changed_at    timestamptz NOT NULL DEFAULT now(),
    thermostat_id text NOT NULL,
    change        text NOT NULL
);
CREATE INDEX IF NOT EXISTS thermostat_changes_time ON thermostat_changes (changed_at DESC);

CREATE OR REPLACE FUNCTION log_thermostat_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    parts text[] := '{}';
    old_status text := to_jsonb(OLD) ->> 'status';
    new_status text := to_jsonb(NEW) ->> 'status';
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO thermostat_changes (thermostat_id, change) VALUES (NEW.thermostat_id,
            format('Added: %s room %s, IP %s, %s', NEW.building, coalesce(NEW.unit, '-'),
                   coalesce(host(NEW.ip_address), 'none'),
                   coalesce(new_status, CASE WHEN NEW.active THEN 'active' ELSE 'not active' END)));
        RETURN NEW;
    END IF;
    IF new_status IS DISTINCT FROM old_status AND old_status IS NOT NULL AND new_status IS NOT NULL THEN
        parts := parts || format('status %s -> %s', coalesce(old_status, '-'), new_status);
    ELSIF NEW.active IS DISTINCT FROM OLD.active AND new_status IS NULL THEN  -- no status column/value: say it plainly
        parts := parts || CASE WHEN NEW.active THEN 'now active' ELSE 'no longer active' END;
    END IF;
    IF NEW.ip_address IS DISTINCT FROM OLD.ip_address THEN
        parts := parts || format('IP %s -> %s', coalesce(host(OLD.ip_address), 'none'), coalesce(host(NEW.ip_address), 'none'));
    END IF;
    IF NEW.building IS DISTINCT FROM OLD.building OR NEW.unit IS DISTINCT FROM OLD.unit THEN
        parts := parts || format('location %s %s -> %s %s', OLD.building, coalesce(OLD.unit, '-'), NEW.building, coalesce(NEW.unit, '-'));
    END IF;
    IF NEW.firmware IS DISTINCT FROM OLD.firmware AND OLD.firmware IS NOT NULL THEN
        parts := parts || format('firmware %s -> %s', OLD.firmware, NEW.firmware);
    END IF;
    IF array_length(parts, 1) > 0 THEN
        INSERT INTO thermostat_changes (thermostat_id, change) VALUES (NEW.thermostat_id, array_to_string(parts, '; '));
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS thermostat_change_log ON thermostats;
CREATE TRIGGER thermostat_change_log AFTER INSERT OR UPDATE ON thermostats
    FOR EACH ROW EXECUTE FUNCTION log_thermostat_change();

-- 4. Outdoor temperature table and the recovery_events (efficiency) view.
--    Same file the dummy database uses, so both stay identical.
\i /pipeline-sql/03-outdoor-and-efficiency.sql

-- 5. Permissions: Grafana reads everything; the weather service (using the writer login) adds outdoor temps.
GRANT USAGE ON SCHEMA public TO grafana_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO grafana_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO grafana_reader;
SELECT format('GRANT SELECT, INSERT ON outdoor_temps TO %I', :'writer_user') \gexec
SQL
