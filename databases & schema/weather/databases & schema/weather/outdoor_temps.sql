CREATE TABLE outdoor_temps (
    station_id  TEXT        NOT NULL DEFAULT 'KCOU',
    observed_at TIMESTAMPTZ NOT NULL,
    temp_c      NUMERIC(5,1),
    temp_f      NUMERIC(5,1),
    PRIMARY KEY (station_id, observed_at)
);

GRANT SELECT ON outdoor_temps TO grafana_reader;