-- =============================================================
-- Thermostat capstone database schema
-- Target: PostgreSQL 18
--
-- Two tables:
--   thermostats          one row per device (who/where it is)
--   thermostat_readings  one row per pull from a device's /query/info
--
-- WARNING: the two DROP lines below delete both tables AND their data.
-- Fine for rebuilding a local dev database with dummy data.
-- Never run this file against a database holding real data.
-- =============================================================

DROP TABLE IF EXISTS thermostat_readings;
DROP TABLE IF EXISTS thermostats;


-- -------------------------------------------------------------
-- Devices. Filled in by the team (from a config list) plus the
-- thermostat's root endpoint: http://<ip>/
-- -------------------------------------------------------------
CREATE TABLE thermostats (
    thermostat_id  text PRIMARY KEY,      -- our own ID, e.g. 'T01'
    name           text NOT NULL,         -- from /query/info "name", e.g. '105 Tara'
    building       text NOT NULL,         -- from our config, not the device
    ip_address     inet UNIQUE,           -- e.g. 192.168.236.47 (inet validates the format)
    model          text,                  -- from / "model", e.g. 'T2000'
    firmware       text,                  -- from / "firmware", e.g. '5.65'
    api_ver        integer,               -- from / "api_ver", e.g. 7
    device_type    text                   -- from / "type", e.g. 'residential'
);


-- -------------------------------------------------------------
-- Readings. One row each time the collector queries
-- http://<ip>/query/info. Column names match the JSON keys so
-- the collector can map them directly. Codes are stored raw;
-- see readings_key.md for what each number means.
-- -------------------------------------------------------------
CREATE TABLE thermostat_readings (
    thermostat_id   text NOT NULL REFERENCES thermostats (thermostat_id),
    recorded_at     timestamptz NOT NULL DEFAULT now(),  -- set by the collector, not the device

    -- current conditions
    spacetemp       numeric,   -- actual room temperature
    heattemp        numeric,   -- heating setpoint
    cooltemp        numeric,   -- cooling setpoint

    -- what the system is doing
    mode            integer,   -- e.g. 2
    state           integer,
    activestage     integer,
    fan             integer,
    fanstate        integer,
    away            integer,
    schedule        integer,
    schedulepart    integer,

    -- settings (can change, so captured with each reading)
    tempunits       integer,   -- likely 0 = Fahrenheit; confirm in API docs
    hum_setpoint    integer,
    dehum_setpoint  integer,
    cooltempmin     numeric,
    cooltempmax     numeric,
    heattempmin     numeric,
    heattempmax     numeric,
    setpointdelta   numeric,
    availablemodes  integer,

    -- one reading per thermostat per moment
    PRIMARY KEY (thermostat_id, recorded_at)
);
