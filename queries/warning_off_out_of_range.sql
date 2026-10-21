-- ============================================================
-- Warning: Unit off, temperature out of range
-- Dashboard: Home > Warnings
--
-- Rule (plain English):
--   The thermostat is turned off (mode = 0) and the room is
--   colder than 60°F or warmer than 78°F, based on each
--   unit's latest reading in the selected time range.
--
-- Source: advisor slide 6, "Warn at hi/low temps when not
--   commanded by user: 60 cold, 78 hot"
--
-- How it works:
--   1. Inner query: newest reading per thermostat
--      (DISTINCT ON + ORDER BY recorded_at DESC).
--   2. JOIN thermostats for name and building.
--   3. Outer WHERE applies the rule AFTER picking the latest
--      reading, so it means "out of range right now."
--
-- Testing: dummy data has no units with mode = 0. To confirm
--   the query works, temporarily use mode = 2 and > 73,
--   check that rows appear, then change it back.
--
-- Later: replace 60/78 with dashboard variables; add how long
--   the unit has been in this state (see docs/ideas.md).
-- ============================================================

SELECT
  t.name             AS "Thermostat",
  t.building         AS "Building",
  latest.spacetemp   AS "Room Fahrenheit",
  CASE WHEN latest.spacetemp < 60 THEN 'Too cold' ELSE 'Too hot' END AS "Warning",
  latest.recorded_at AS "Last Reading"
FROM (
  SELECT DISTINCT ON (thermostat_id)
    thermostat_id, recorded_at, spacetemp, mode
  FROM thermostat_readings
  WHERE $__timeFilter(recorded_at)
  ORDER BY thermostat_id, recorded_at DESC
) AS latest
JOIN thermostats AS t ON t.thermostat_id = latest.thermostat_id
WHERE latest.mode = 0
  AND (latest.spacetemp < 60 OR latest.spacetemp > 78)
ORDER BY latest.spacetemp DESC;
