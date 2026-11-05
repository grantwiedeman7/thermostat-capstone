![alt text](image-1.png)

## Unit Detail — top controls

**Data source** — which database the thermostat readings come from.
Right now: Collector Demo (simulated thermostats). In production, this will be the live database. GS users should never need to change it.

**Weather data** — which database the outdoor temperature comes from.
Separate because, on the test setup, weather lives in a different database.
In production, both point to the same live database.

**Thermostat** — picks one unit (e.g. 002 Tara, T002). Only the per-unit
panels change when you switch it. The "All units" section stays the same.

**Time range (e.g. "Last 6 hours")** — how much history the panels show.
- Quick ranges: last 1 hour, 24 hours, 7 days, 30 days, etc.
- Custom range: pick exact From/To dates (e.g. one month ago to today).
- « » arrows: slide the same-size window back or forward in time.
- Zoom-out (magnifier): widen the window.
- Times are shown in Central time (CST).

**Refresh (e.g. "1m")** — how often the dashboard reloads new data on its own.
Can be set from off up to every few seconds. Thermostats report about once a
minute, so 1m is the useful setting; faster just reloads the same data.

**Dashboards** — jumps between the Home and Unit Detail dashboards.


![alt text](image-2.png)

**Units with issues (red)** — how many active thermostats need attention,
based on each unit's most recent reading. A unit is flagged if any of these
are true (checked in this order):

| Issue | Rule |
|---|---|
| No readings | Nothing received in the last 24 hours |
| Not reporting | Last reading is more than 5 minutes old |
| Equipment lockout | Thermostat reports a lockout |
| Equipment error | Thermostat reports an error |
| Unknown mode | Thermostat sends a mode code we don't recognize |
| Off and too cold | System is off and the room is below 60°F |
| Off and too hot | System is off and the room is above 78°F |
| Heating but falling behind | Heating, but room is more than 4°F below the heat setpoint |
| Cooling but falling behind | Cooling, but room is more than 4°F above the cool setpoint |

Anything else counts as **OK**. The exact reason for each unit is shown in the
Status column of the table below.


**Heating or cooling now (blue)** — how many units have their heat or AC
running at this moment, based on each unit's latest reading (the thermostat
reports state 1 = heating or 2 = cooling). This number moves up and down
throughout the day as systems cycle on and off.

**Average room temperature** — the average indoor temperature across all
active units, using each unit's most recent reading. A quick check on
whether buildings overall are running warm or cool.


**Unit status and alerts** -
One row per selected thermostat, from its latest reading. Problems are sorted to the top.

Rules, in priority order: no reading in 5 minutes; equipment lockout/error (state 3/4); unknown mode code; off (mode 0) and below 60°F or above 78°F; heating/cooling but more than 4°F from setpoint.

**Struggling units (top 10)** — units whose heat or AC ran but couldn't
get the room within 4°F of its setpoint for 5+ minutes straight, in the
last 24 hours. For each unit it shows how many times that happened, the
longest stretch, and the biggest temperature gap. Useful for spotting
equipment that may need maintenance.

![alt text](image-3.png)

**Room temperature and setpoints** — shows one apartment at a time. Pick
which one with the **Thermostat** dropdown at the top of the dashboard.
Room temperature (green) is shown against the heat setpoint (yellow) and
cool setpoint (blue) over time. A normal unit zigzags near the active
setpoint as the equipment cycles on and off. Gaps mean no readings were
received.


**Distance from active setpoint** — one apartment at a time (Thermostat
dropdown). While the heat or AC is running, shows how far the room is from
its target temperature. Near 0°F is normal. The yellow line marks 4°F; if
the gap stays above it for 5+ minutes straight, it's highlighted in blue as
a "struggling" episode — the same episodes counted in the Struggling units
table. Empty stretches mean the equipment was idle or no readings came in.

"Cooling" means the AC was running; "Fan on" means the blower was moving
air. The fan normally runs whenever the heat or AC does. If the fan percent
is higher than heating + cooling combined, the fan was also running on its
own (fan set to "On" instead of "Auto").


**Selected room versus KCOU outdoor temperature** — one apartment at a
time (Thermostat dropdown). Room temperature (green) against the outdoor
temperature at Columbia Regional Airport (KCOU, from the National Weather
Service, yellow). Shows how outdoor weather affects the unit — e.g., a unit
working harder on a cold morning is expected.

**KCOU age (min)** — minutes since the last outdoor temperature reading.
Outdoor data is fetched every 15 minutes, so this should stay low; turning
red means the weather feed has stopped updating. A system health check,
mainly for the project team.

**Issue history by unit** — for the selected time range, how many readings
each unit sent, how many were missed, and how many minutes it spent out of
range, far from its setpoint, or in lockout/error. Missed readings mean the
collector couldn't get data — the unit was offline, unreachable, or the
collector wasn't running.
