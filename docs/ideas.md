# Ideas and Later Work

Things to come back to. Move an item to "Done" (or delete it) when it's finished.

## Warnings
- [ ] **Time in warning:** show how long a unit has been off and out of range (hours/days). Needs a "gaps and islands" query.
- [ ] **4°F delta rule:** room more than 4°F from its active setpoint while heating or cooling. Decide how to treat auto mode and add a time threshold.
- [ ] **Equipment status:** flag units reporting `state` 3 (Lockout) or 4 (Error).
- [ ] **Selectable limits:** turn 60, 78, and 4 into dashboard variables (slide 7, "selectable warning limits").
- [ ] **Away setting:** check how often `away = 1` appears in real data before using it in any rule.
- [ ] **Real alerts:** notifications (email, etc.) once the warning rules are settled.

## Trends
- [ ] Units off for a long stretch.
- [ ] Units that run consistently warmer or colder than similar units while still within limits.
- [ ] Later: anomaly detection or ML once there is enough history.

## Efficiency
- [ ] Ranking of most and least efficient units.
- [ ] Scatter plot with a trendline (e.g., outdoor temp vs. daily runtime). Needs outdoor data.
- [ ] Decide what "efficient" means in numbers; ask General Services.

## Map
- [ ] Building floor plan with unit status (Grafana Canvas panel). Waiting on floor plans.

## Reports and exports
- [ ] Raw readings table for a selected unit and date range, for Excel (CSV) export.
- [ ] Monthly sustainability report: runtime, estimated kWh, cost, CO₂. Needs unit capacity, electricity rate, and emissions factor from General Services.

## Data and schema
- [ ] Store actual humidity (`hum`) and `hum_active`; they're in the API but not the schema.
- [ ] Filter and service alerts (slide 6 filter warning).
- [ ] Runtime data (Venstar runtime endpoint) for efficiency and filter tracking.
- [ ] Outdoor temperature from Sanborn Field (lookup only, per slide 2).
- [ ] Data retention: keep raw readings 12 months, keep hourly/daily summaries long-term.

## Setup
- [ ] Switch dashboard timezone from UTC to Central.
- [ ] Mac fix: `02-grafana-reader.sh` fails with "Permission denied" on Mac Docker. Have compose run it with `bash` instead of executing the file directly.
