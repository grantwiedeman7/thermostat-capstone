BEGIN;
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS mac_address macaddr;
CREATE UNIQUE INDEX IF NOT EXISTS thermostats_mac_unique ON thermostats(mac_address) WHERE mac_address IS NOT NULL;
CREATE TABLE IF NOT EXISTS thermostat_address_events (
 event_id uuid PRIMARY KEY, thermostat_id text REFERENCES thermostats(thermostat_id),
 mac_address macaddr, old_ip inet, candidate_ip inet, observed_at timestamptz NOT NULL,
 source_at timestamptz, outcome text NOT NULL, error_text varchar(256));
CREATE INDEX IF NOT EXISTS address_events_device_time ON thermostat_address_events(thermostat_id,observed_at DESC);
CREATE TABLE IF NOT EXISTS thermostat_address_status (
 thermostat_id text PRIMARY KEY, version_at timestamptz NOT NULL, payload jsonb NOT NULL);
CREATE INDEX IF NOT EXISTS address_events_time ON thermostat_address_events(observed_at DESC);
COMMIT;
