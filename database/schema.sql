-- Table: public.thermostat_readings

-- DROP TABLE IF EXISTS public.thermostat_readings;

CREATE TABLE IF NOT EXISTS public.thermostat_readings
(
    "timestamp" timestamp with time zone,
    thermostat_id text COLLATE pg_catalog."default",
    building text COLLATE pg_catalog."default",
    name text COLLATE pg_catalog."default",
    mode integer,
    state integer,
    spacetemp numeric,
    heattemp numeric,
    cooltemp numeric,
    air_filter_alert boolean,
    service_alert boolean
)

TABLESPACE pg_default;

ALTER TABLE IF EXISTS public.thermostat_readings
    OWNER to postgres;