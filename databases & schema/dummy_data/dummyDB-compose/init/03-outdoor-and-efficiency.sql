CREATE TABLE IF NOT EXISTS outdoor_temps (
    station_id  TEXT        NOT NULL DEFAULT 'KCOU',
    observed_at TIMESTAMPTZ NOT NULL,
    temp_c      NUMERIC(5,1),
    temp_f      NUMERIC(5,1),
    PRIMARY KEY (station_id, observed_at)
);

CREATE OR REPLACE VIEW recovery_events AS
WITH ordered AS (
    SELECT
        thermostat_id, recorded_at, spacetemp, heattemp, cooltemp, state,
        CASE WHEN state IS DISTINCT FROM
                  LAG(state) OVER (PARTITION BY thermostat_id ORDER BY recorded_at)
             THEN 1 ELSE 0 END AS changed
    FROM thermostat_readings
),
runs AS (
    SELECT *,
           SUM(changed) OVER (PARTITION BY thermostat_id ORDER BY recorded_at) AS run_id
    FROM ordered
),
active AS (
    SELECT * FROM runs WHERE state IN (1, 2)
),
summary AS (
    SELECT
        thermostat_id, run_id,
        MIN(state) AS state,
        MIN(recorded_at) AS start_time,
        MAX(recorded_at) AS last_time,
        (ARRAY_AGG(spacetemp ORDER BY recorded_at))[1] AS start_temp,
        (ARRAY_AGG(CASE WHEN state = 1 THEN heattemp ELSE cooltemp END
                   ORDER BY recorded_at))[1] AS setpoint
    FROM active
    GROUP BY thermostat_id, run_id
),
reached AS (
    SELECT s.thermostat_id, s.run_id, MIN(a.recorded_at) AS reached_time
    FROM summary s
    JOIN active a USING (thermostat_id, run_id)
    WHERE (s.state = 1 AND a.spacetemp >= s.setpoint)
       OR (s.state = 2 AND a.spacetemp <= s.setpoint)
    GROUP BY s.thermostat_id, s.run_id
)
SELECT
    s.thermostat_id,
    CASE s.state WHEN 1 THEN 'Heating' ELSE 'Cooling' END AS mode,
    s.start_time,
    s.start_temp,
    s.setpoint,
    ABS(s.setpoint - s.start_temp) AS degrees_needed,
    CASE
        WHEN ABS(s.setpoint - s.start_temp) < 4 THEN 'Small'
        WHEN ABS(s.setpoint - s.start_temp) < 7 THEN 'Medium'
        ELSE 'Large'
    END AS size_band,
    r.reached_time IS NOT NULL AS reached,
    ROUND((EXTRACT(EPOCH FROM COALESCE(r.reached_time, s.last_time) - s.start_time) / 60)::numeric, 1)
        AS minutes,
    CASE WHEN r.reached_time > s.start_time THEN
        ROUND((ABS(s.setpoint - s.start_temp)
               / (EXTRACT(EPOCH FROM r.reached_time - s.start_time) / 3600))::numeric, 2)
    END AS rate_f_per_hr
FROM summary s
LEFT JOIN reached r USING (thermostat_id, run_id)
WHERE (s.state = 1 AND s.setpoint - s.start_temp >= 1)
   OR (s.state = 2 AND s.start_temp - s.setpoint >= 1);

GRANT SELECT ON outdoor_temps TO grafana_reader;
GRANT SELECT ON recovery_events TO grafana_reader;