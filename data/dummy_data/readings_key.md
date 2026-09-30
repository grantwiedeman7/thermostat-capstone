9/30/2026
Author: Grant Wiedeman

//Description: list of dummy data to help build out the database and dashboard

//Metrics:
GET /query/info

name: 'Tara Apartment 201'
mode : (Current thermostat mode
0: Off
1: Heat
2: Cool
3: Auto)

state: (Current thermostat state
0: Idle
1: Heating
2: Cooling
3: Lockout
4: Error)

spacetemp: 

heattemp

cool temp



GET /query/alerts
name:
active: t/f


made up timestamp


Data Key:

Normal units: 101, 303, 404, 606, 707, 808

Mode: 3 (Auto) the whole time
Setpoints: heat 68, cool 74
Room temperature: 71–74°F, with no upward or downward trend. Evening readings run about 1° warmer than morning ones.
State: always 0 (Idle), because the room never leaves the 68–74 band
Alerts: none
On the dashboard: a flat, slightly wobbly line inside the setpoint band. Nothing should ever flag these.

202: Air Filter alert

Temperature and settings the same as the normal units
air_filter_alert turns true on Sept 24 at 8 AM and stays on through the end
Test: it should appear on a maintenance alert list, but not on any temperature alert

505: Cooling failure (the real problem)

Mode: 2 (Cool) the whole time, with cool setpoint 73
Temperature: normal (71–73) through Sept 23, then climbs steadily from 74 on Sept 23 evening to 85 by Sept 29
State: 2 (Cooling) once it goes above 73, meaning it's trying but failing, then 4 (Error) from Sept 28 at 8 AM
service_alert turns true on Sept 27 at 8 AM
Test: should trigger every temperature alert you build and show clearly as the worst unit

909: Switched off

Mode 0 (Off) from Sept 21 at 8 AM through Sept 24 at 8 AM, then back to Auto
Temperature drifts up from 74 to 77 while it's off, then returns to normal
State: stays 0 (Idle) throughout. Idle while off looks the same as idle while working, so mode is the only way to tell the difference.
Test: an "off" panel should show it for about 3 days. Can you calculate how long it was off?

1010: Setpoint raised (not a failure)

Cool setpoint changes from 74 to 78 on Sept 22 at 8 AM
Temperature rises from about 72 to 76–77 and stays there
State: stays 0 (Idle), because 77 is below the new setpoint of 78
Test: the key one. A simple "temperature above 75" alert would flag it, but it's behaving exactly as set. A better alert compares temperature to the setpoint and should leave 1010 alone while still catching 505.
