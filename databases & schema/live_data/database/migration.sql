-- Additive collector migration. Never use schema.sql to upgrade a populated DB.
BEGIN;
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS unit text;
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true;
ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS name_observed_at timestamptz;
ALTER TABLE thermostat_readings ADD COLUMN IF NOT EXISTS scheduled_at timestamptz;
ALTER TABLE thermostat_readings ADD COLUMN IF NOT EXISTS ingested_at timestamptz NOT NULL DEFAULT now();
CREATE UNIQUE INDEX IF NOT EXISTS thermostat_readings_one_slot
    ON thermostat_readings(thermostat_id, scheduled_at)
    WHERE scheduled_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS collector_poll_attempts (
    attempt_id uuid PRIMARY KEY,
    thermostat_id text NOT NULL REFERENCES thermostats(thermostat_id),
    scheduled_at timestamptz NOT NULL,
    attempted_at timestamptz NOT NULL,
    completed_at timestamptz NOT NULL,
    outcome text NOT NULL,
    latency_ms integer NOT NULL CHECK (latency_ms >= 0),
    error_text text,
    ingested_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS collector_poll_attempts_device_time
    ON collector_poll_attempts(thermostat_id, scheduled_at DESC);
CREATE TABLE IF NOT EXISTS collector_status (
    thermostat_id text PRIMARY KEY REFERENCES thermostats(thermostat_id),
    last_scheduled_at timestamptz,
    last_attempt_at timestamptz,
    last_success_at timestamptz,
    consecutive_failures integer NOT NULL DEFAULT 0,
    last_outcome text,
    last_error text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
