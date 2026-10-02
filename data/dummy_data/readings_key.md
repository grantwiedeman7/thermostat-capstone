9/30/2026
Author: Grant Wiedeman
Updated: 10/2/2026

//Description: key to the current database fields and the existing dummy data used for the dashboard demo

//Tables:

thermostats: one row per device (who and where it is)
thermostat_readings: one row per /query/info pull from a device

thermostats.thermostat_id: stable ID from the collector's approved inventory, e.g. T01; not returned by the API
thermostats.building: from the team's inventory/config, not the device
thermostats.ip_address: from the team's inventory/config, not /query/info
thermostats.name: from /query/info "name", e.g. '105 Tara'

thermostat_readings.thermostat_id: same inventory ID; links the reading to thermostats
thermostat_readings.recorded_at: time the collector records the reading; PostgreSQL uses now() if the collector omits it

//Metrics:
GET /

model: stored in thermostats.model
firmware: stored in thermostats.firmware
api_ver: stored in thermostats.api_ver
type: stored in thermostats.device_type

GET /query/info

name: stored in thermostats.name, not in each thermostat_readings row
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

activestage: current active stage code
fan: fan setting code
fanstate: current fan state code
away: away setting code
schedule: schedule setting code
schedulepart: current schedule part code

spacetemp: actual room temperature
heattemp: heating setpoint
cooltemp: cooling setpoint

tempunits: temperature unit code (the captured response reports 0)
hum_setpoint: humidity setpoint
dehum_setpoint: dehumidification setpoint
cooltempmin: reported cooling setpoint minimum
cooltempmax: reported cooling setpoint maximum
heattempmin: reported heating setpoint minimum
heattempmax: reported heating setpoint maximum
setpointdelta: reported setpoint delta
availablemodes: available modes code

All /query/info fields above except name are stored with the same field names in thermostat_readings. The numeric codes are stored as reported by the device.

GET /query/alerts
name:
active: t/f
Alerts are not stored in either table of the current schema. The alert flags below belong to the existing dummy CSV only.


The dummy CSV's timestamp is made up. The current schema calls the collection time recorded_at and stores building/name in thermostats rather than each reading.


Data Key (existing dummy CSV and Grafana demo; still uses the previous schema layout):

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
