-- ============================================================
-- Raw readings
-- Dashboard: Unit Detail > Raw readings
--
-- Every reading for the thermostat selected in the dropdown,
-- within the selected time range, newest first. Used for
-- viewing and exporting to Excel (Inspect > Data > Download CSV).
-- ============================================================

SELECT
  t.name         AS "Thermostat",
  r.recorded_at  AS "Time",
  r.spacetemp    AS "Room °F",
  r.heattemp     AS "Heat setpoint",
  r.cooltemp     AS "Cool setpoint",
  r.mode         AS "Mode",
  r.state        AS "State",
  r.fan          AS "Fan setting",
  r.fanstate     AS "Fan running"
FROM thermostat_readings AS r
JOIN thermostats AS t ON t.thermostat_id = r.thermostat_id
WHERE $__timeFilter(r.recorded_at)
  AND r.thermostat_id IN (${thermostat:sqlstring})
ORDER BY r.recorded_at DESC;