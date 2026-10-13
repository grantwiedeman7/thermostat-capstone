# Dashboard Definitions

Plain-language explanations of what the dashboard shows, written for General Services staff. Add a section here whenever a new panel or warning is added.

## Warnings

### Unit off, temperature out of range
**Status:** Built (Home > Warnings)
**Query:** `queries/warning_off_out_of_range.sql`

The thermostat is turned off, and the room is colder than 60°F or warmer than 78°F. Check the apartment, since an off unit at these temperatures can mean an uncomfortable room or a risk like frozen pipes.

### Room far from setpoint (4°F delta)
**Status:** Not built yet

The thermostat is heating or cooling, but the room is more than 4°F away from the temperature it is set to. This can mean the equipment is struggling to keep up. Open questions: how to handle auto mode, and how long the gap must last before it counts (a gap right after someone changes the setpoint is normal).

## Thermostat fields

Code meanings come from Venstar's local API documentation.

| Field | Meaning | Values |
|---|---|---|
| Room temperature (`spacetemp`) | Actual temperature in the room, °F | |
| Heating setpoint (`heattemp`) | Temperature the unit heats to | |
| Cooling setpoint (`cooltemp`) | Temperature the unit cools to | |
| Mode (`mode`) | What the user set the thermostat to | 0 Off, 1 Heat, 2 Cool, 3 Auto |
| State (`state`) | What the unit is doing right now | 0 Idle, 1 Heating, 2 Cooling, 3 Lockout, 4 Error |
| Fan (`fan`) | Fan setting | 0 Auto, 1 On |
| Fan state (`fanstate`) | Whether the fan is running | 0 Off, 1 On |
| Away (`away`) | Home/away setting | 0 Home, 1 Away |
| Available modes (`availablemodes`) | Modes the unit supports | 0 All, 1 Heat/Cool only, 2 Heat only, 3 Cool only |

Mode and state are different: mode is what someone selected, state is what the equipment is doing.

## Data basics

- Temperatures are in Fahrenheit.
- Each row is one reading from one thermostat at one moment.
- Reading frequency: to be decided (1–2 minutes discussed).
- Times currently display in UTC. To do: switch the dashboard to Central time.
