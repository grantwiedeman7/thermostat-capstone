# Efficiency: Recovery Events

## Overview
Measures how quickly each thermostat's HVAC brings a room to its setpoint, so apartments
can be compared and slow or struggling units can be spotted.

## Definitions

### Recovery event
One stretch where a thermostat's HVAC actively heats or cools toward its setpoint.
- **Starts:** `state` changes from idle (0) to heating (1) or cooling (2).
- **Ends:** `spacetemp` reaches the setpoint (`heattemp` for heating, `cooltemp` for cooling),
  or `state` returns to idle.
- **Built by:** the `recovery_events` view (one row per event).

### Venstar state codes
| state | Meaning |
|---|---|
| 0 | Idle |
| 1 | Heating |
| 2 | Cooling |

`mode` is what the thermostat is *set to* (off/heat/cool/auto).
`state` is what it is *doing right now*.

### Fields per event
- **Degrees needed:** distance between starting room temp and setpoint.
- **Minutes:** time from start until the setpoint was reached.
- **Rate (°F/hour):** degrees needed ÷ hours to reach setpoint. Higher = faster.
- **Reached:** whether the room hit the setpoint before the system went idle.

### Size bands
Recovery speed depends on how far the room has to move, so events are only compared
within a band.

| Band | Degrees needed |
|---|---|
| Small | 2–3°F |
| Medium | 4–6°F |
| Large | 7°F+ |

**Minimum change:** events under 2°F are excluded as normal cycling, not recovery.

> ⚠️ **TEMPORARY:** the view is set to `>= 1` for testing with dummy data
> (dummy data only produced 2 events at 2°F+). Change back to `>= 2` when real data arrives.

### Efficiency score
Each event's rate ÷ the typical (median) rate for all apartments in the same mode and size band.
- 1.00 = typical, 1.25 = 25% faster, 0.70 = 30% slower
- An apartment's score = median of its event scores.
- Because it's a ratio, heating and cooling can be combined ("Both" filter).
- An apartment needs at least **5 events** in the selected filters to be ranked in top/bottom 5.
- Median is used instead of average so one unusual event (e.g., door left open) doesn't skew it.

### Didn't reach setpoint
Events where the system went idle before reaching the setpoint. Counted separately, not
included in rates. A high count may mean a unit can't keep up.

## Dashboard

### Filters
| Filter | Grafana variable | Values | Default |
|---|---|---|---|
| Time range | time picker | any range | last 30 days |
| Mode | `mode` (Custom) | `Heating,Cooling,Both` | Cooling (dummy data has no heating) |
| Size band | `band` (Custom) | `Small,Medium,Large` | Medium |

An event counts if it **started** inside the selected time range.

### Panels
- **Top 5 most efficient:** bar chart, highest score.
- **Bottom 5 least efficient:** bar chart, lowest score.
- **All apartments:** sortable table with events, didn't reach, average minutes,
  median °F/hr, and score.

## SQL

### View: `recovery_events`
Turns raw readings into one row per event. Run once in the database, then grant access.

```sql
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
-- TEMPORARY: >= 1 for dummy-data testing. Change both back to >= 2 for real data.
WHERE (s.state = 1 AND s.setpoint - s.start_temp >= 1)
   OR (s.state = 2 AND s.start_temp - s.setpoint >= 1);

GRANT SELECT ON recovery_events TO grafana_reader;
```

**How it works:**
1. `LAG` compares each reading to the previous one for the same thermostat and flags where
   `state` changed.
2. A running total of those flags numbers each continuous stretch (a "run") of the same state.
3. For each heating or cooling run: start time, starting temperature, and target setpoint.
4. Finds the first reading where the room hit the target; if never, `reached` is false.
5. Calculates minutes, degrees needed, size band, and rate.

### Panel query: All apartments (Grafana, Format: Table)

```sql
WITH ev AS (
    SELECT e.*, th.name AS apartment
    FROM recovery_events e
    JOIN thermostats th ON th.thermostat_id = e.thermostat_id
    WHERE $__timeFilter(e.start_time)
      AND e.size_band = '$band'
      AND ('$mode' = 'Both' OR e.mode = '$mode')
),
typical AS (
    SELECT mode,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rate_f_per_hr) AS typical_rate
    FROM ev
    WHERE reached
    GROUP BY mode
)
SELECT
    ev.apartment AS "Apartment",
    COUNT(*) FILTER (WHERE ev.reached) AS "Events",
    COUNT(*) FILTER (WHERE NOT ev.reached) AS "Didn't reach",
    ROUND(AVG(ev.minutes) FILTER (WHERE ev.reached), 1) AS "Avg minutes",
    ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY ev.rate_f_per_hr)
           FILTER (WHERE ev.reached))::numeric, 1) AS "Median °F/hr",
    ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY ev.rate_f_per_hr / ty.typical_rate)
           FILTER (WHERE ev.reached))::numeric, 2) AS "Score"
FROM ev
JOIN typical ty USING (mode)
GROUP BY ev.apartment
ORDER BY "Score" DESC NULLS LAST;
```

### Panel queries: Top 5 / Bottom 5
Same query as above, but replace the last two lines with:

**Top 5 most efficient**
```sql
GROUP BY ev.apartment
HAVING COUNT(*) FILTER (WHERE ev.reached) >= 5
ORDER BY "Score" DESC
LIMIT 5;
```

**Bottom 5 least efficient**
```sql
GROUP BY ev.apartment
HAVING COUNT(*) FILTER (WHERE ev.reached) >= 5
ORDER BY "Score" ASC
LIMIT 5;
```

## Known limits
- **BTU/h not calculated:** would need apartment volume and equipment ratings, and air-only
  estimates undercount heat absorbed by walls and furniture.
- **Dummy data is cooling only** (no heating), so heating panels are empty until real data.
- **Precision depends on reading frequency:** with one reading per 1–2 minutes, event times
  are accurate to about that interval.

## Idea: Cycling (next step)
Small (~1°F) trips are the system's normal on/off rhythm. Possible metrics:
- **Average cycle length:** minutes per 1°F cycle. Much longer than peers may mean a dirty
  filter, low refrigerant, or a leaky unit.
- **Cycles per hour:** frequent on/off ("short cycling") can mean oversized or failing equipment.
- **Duty cycle:** % of time running, graphed against outdoor temperature.

Plan: add a "Tiny (1°F)" band instead of discarding these events.