-- ============================================================
-- Efficiency by apartment
-- Dashboard: Home > Efficiency
--
-- Ranks units by how quickly they reach their setpoint, compared
-- with the typical unit in the same mode and size band.
-- Uses the recovery_events view (init/03-outdoor-and-efficiency.sql).
-- See docs/definitions.md > Efficiency for the full explanation.
--
-- Variables: $mode (Heating/Cooling/Both), $band (Small/Medium/Large)
--
-- Top 5 / Bottom 5: replace the last two lines with
--   GROUP BY ev.apartment
--   HAVING COUNT(*) FILTER (WHERE ev.reached) >= 5
--   ORDER BY "Score" DESC   (or ASC for bottom 5)
--   LIMIT 5;
-- ============================================================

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