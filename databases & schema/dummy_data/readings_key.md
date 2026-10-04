# Dummy thermostat database

This document describes the **local demo database as inspected on October 2, 2026**. It contains simulated readings for five fictional Tara thermostats. No thermostat was polled to create these rows, and the readings do not update automatically. The database lets someone explore the current two-table schema and practice queries before live collection exists.

## At a glance

| Item | Value |
| --- | --- |
| Database | `thermostat_capstone_dummy` on PostgreSQL 18 |
| Tables | `thermostats` (devices) and `thermostat_readings` (measurements) |
| Devices | Five: `100 Tara` through `104 Tara` |
| Readings | 2,016 per device; **10,080 total** |
| Interval | One row per device every five minutes, with no gaps in this snapshot |
| Time span | September 25, 2026, 20:30 UTC through October 2, 2026, 20:25 UTC |
| Storage | A local Docker container and persistent Docker volume; this is not yet a Compose setup |

Times are given in UTC. DBeaver may display the same moments in your computer's local time zone. The seven-day dataset ends at the time shown above; it will become older unless new readings are added.

## How the tables fit together

`thermostats` has one row per device. Its primary key, `thermostat_id`, identifies that device. `thermostat_readings` has one row for each device at each collection time. Its `thermostat_id` references the device table, and the pair (`thermostat_id`, `recorded_at`) is its primary key. Thus, one device can have many readings, but cannot have two readings at the same recorded moment.

**Source labels below describe where a value would come from in a live system. Every value in this database is simulated.** In a live system, `GET /query/info` supplies the changing thermostat fields, `GET /` supplies device metadata, and the team's inventory or Python collector supplies IDs, locations, addresses, and collection times. The current demo rows were generated directly in PostgreSQL; no collector produced them.

### The five devices

| ID | Display name | Fictional address | Demo behavior |
| --- | --- | --- | --- |
| `T100` | 100 Tara | `192.0.2.100` | Ordinary temperature variation and cooling cycles |
| `T101` | 101 Tara | `192.0.2.101` | Becomes unusually warm while cooling continues |
| `T102` | 102 Tara | `192.0.2.102` | Switched off for the final day |
| `T103` | 103 Tara | `192.0.2.103` | Cooling setpoint lowered partway through the week |
| `T104` | 104 Tara | `192.0.2.104` | Scheduled operation, then away mode |

All five have `building = 'Tara Pilot'`, `model = 'T2000'`, `firmware = '5.65'`, `api_ver = 7`, and `device_type = 'residential'`. The model and version values imitate the separate sample API response; they are not readings from five actual devices. The `192.0.2.x` addresses are fictional examples from the [IANA documentation address block](https://www.iana.org/assignments/iana-ipv4-special-registry); they do not identify reachable thermostats.

## Column guide

PostgreSQL types used here: `text` is a string; `integer` is a whole number; `numeric` is a number that can include decimals; `inet` is an IP address; and `timestamptz` is a date and time representing a specific moment. Each coded field below lists **all codes documented by Venstar**, followed by which ones occur in this demo. Measurements and setpoints are numbers, not code lists; their displayed values or ranges describe this demo. In the schema, most API fields may be `NULL`, but every API field in this particular dummy dataset is populated.

### `thermostats`: one row per device

| Column | Type | Meaning and value in this demo | Intended live source |
| --- | --- | --- | --- |
| `thermostat_id` | `text` | Stable internal ID: `T100`–`T104`. Primary key. | Approved inventory; not returned by the API |
| `name` | `text` | Display label: `100 Tara`–`104 Tara`. | `/query/info` → `name` |
| `building` | `text` | Location label; `Tara Pilot` for all five. | Approved inventory |
| `ip_address` | `inet` | Unique fictional device address: `192.0.2.100`–`192.0.2.104`. | Approved inventory |
| `model` | `text` | Device model; `T2000` for all five. | `GET /` → `model` |
| `firmware` | `text` | Firmware version; `5.65` for all five. | `GET /` → `firmware` |
| `api_ver` | `integer` | Local API version; `7` for all five. | `GET /` → `api_ver` |
| `device_type` | `text` | Thermostat category: `residential` or `commercial`; all five demo devices use `residential`. | `GET /` → `type` |

### `thermostat_readings`: one row per device and time

Every row links to a device through `thermostat_id`. The source for every remaining field **except `recorded_at`** would be `/query/info` in a live system. Temperature values below are in degrees Fahrenheit because `tempunits = 0` throughout this demo.

| Column | Type | Meaning, documented options, and demo values | Intended live source |
| --- | --- | --- | --- |
| `thermostat_id` | `text` | Device ID (`T100`–`T104`); foreign key and part of the primary key. | Inventory/collector |
| `recorded_at` | `timestamptz` | Simulated time of collection; part of the primary key. The schema defaults to `now()` if omitted. | Collector or database clock |
| `spacetemp` | `numeric` | Measured room temperature; **70.0–79.7°F** across the demo. | `/query/info` |
| `heattemp` | `numeric` | Heating setpoint; **65, 66, or 68°F**. | `/query/info` |
| `cooltemp` | `numeric` | Cooling setpoint; **70, 74, or 78°F**. | `/query/info` |
| `mode` | `integer` | Selected operating mode: 0 Off, 1 Heat, 2 Cool, 3 Auto. **Demo uses 0 and 2.** | `/query/info` |
| `state` | `integer` | Current system activity: 0 Idle, 1 Heating, 2 Cooling, 3 Lockout, 4 Error. **Demo uses 0 and 2.** | `/query/info` |
| `activestage` | `integer` | Current heating/cooling demand stage. Venstar lists codes **0–4** and defines 0 as no active heating/cooling; it does not give a complete stage-by-stage mapping for 1–4. **Demo uses 0 when idle and 1 during simulated cooling.** | `/query/info` |
| `fan` | `integer` | Fan setting: 0 Auto, 1 On. **Demo uses 0 throughout.** | `/query/info` |
| `fanstate` | `integer` | Actual fan activity: 0 Off, 1 On. **Demo uses both.** | `/query/info` |
| `away` | `integer` | Residential away setting: 0 Home, 1 Away. **Demo uses both.** | `/query/info` |
| `schedule` | `integer` | Time-period scheduling: 0 Disabled, 1 Enabled. **Demo uses both.** | `/query/info` |
| `schedulepart` | `integer` | Schedule period: 0 Morning/occupied 1, 1 Day/occupied 2, 2 Evening/occupied 3, 3 Night/unoccupied, 255 Inactive. **Demo uses all five codes.** | `/query/info` |
| `tempunits` | `integer` | Temperature unit: 0 Fahrenheit, 1 Celsius. **Demo uses 0 throughout.** | `/query/info` |
| `hum_setpoint` | `integer` | Humidification target, not measured humidity. Venstar documents a setting range of 0–60%; **demo uses 25% throughout**. | `/query/info` |
| `dehum_setpoint` | `integer` | Dehumidification target, not measured humidity. Venstar documents a setting range of 25–99%; **demo uses 80% throughout**. | `/query/info` |
| `cooltempmin` | `numeric` | Reported minimum cooling setpoint; **68°F** throughout. | `/query/info` |
| `cooltempmax` | `numeric` | Reported maximum cooling setpoint; **85°F** throughout. | `/query/info` |
| `heattempmin` | `numeric` | Reported minimum heating setpoint; **50°F** throughout. | `/query/info` |
| `heattempmax` | `numeric` | Reported maximum heating setpoint; **76°F** throughout. | `/query/info` |
| `setpointdelta` | `numeric` | Minimum allowed gap between heat and cool setpoints; **2°F** throughout. It is distinct from the deadband that controls when equipment switches on. | `/query/info` |
| `availablemodes` | `integer` | Which modes the thermostat offers: 0 All modes, 1 Heat/Cool only, 2 Heat only, 3 Cool only. **Demo uses 1 throughout.** | `/query/info` |

The code meanings above come from [Venstar's Local API documentation](https://developer.venstar.com/documentation/). `mode` describes the selected setting; `state` describes present activity. For example, a unit can be in Cool mode (`2`) while idle (`0`). `fan` is the configured fan behavior; `fanstate` is whether the fan is actually running. The T2000 manual explains setpoints, the Auto fan setting, schedule periods, and deadband in everyday terms.

## What each device demonstrates

All five have a reading at each five-minute timestamp. Scenario changes below are given in UTC.

| Device | What happens |
| --- | --- |
| `T100` / 100 Tara | Baseline: 72.1–74.9°F around a 74°F cooling setpoint, with normal idle/cooling cycles. Heat setpoint stays at 68°F. |
| `T101` / 101 Tara | Baseline until **September 29 at 08:30**. Room temperature then jumps into the **77.3–79.7°F** range while the cooling setpoint remains 74°F and the simulated system continues cooling. This illustrates a warm space despite a cooling call; it is not a diagnosed equipment fault. |
| `T102` / 102 Tara | Baseline until **October 1 at 20:30**. Mode changes from Cool (`2`) to Off (`0`) for the final 288 readings (24 hours). The room temperature varies up to 76.5°F while off. |
| `T103` / 103 Tara | On **September 27 at 20:30**, the cooling setpoint drops from 74°F to 70°F and the heating setpoint from 68°F to 66°F. Room temperature falls toward the new target. More cooling after this change does not by itself indicate a fault. |
| `T104` / 104 Tara | Scheduling stays enabled all week. On **September 30 at 20:30**, Away changes from `0` to `1` for the final 576 readings (48 hours); heat/cool setpoints change from 68/74°F to 65/78°F. Temperatures up to 77°F remain below the new cooling target. |

For `T104`, simulated schedule periods follow the **America/Chicago local clock**: Night 22:00–05:59, Morning 06:00–08:59, Day 09:00–17:59, and Evening 18:00–21:59. The other four devices have scheduling disabled and use `schedulepart = 255`. These times are choices made for the demo, not a schedule read from a real thermostat.

There are no explicit scenario-label or alert columns. The warm-cooling situation is inferred by comparing `spacetemp`, `cooltemp`, `mode`, and `state`. Filter and service alerts are a separate `/query/alerts` API response and are **not** in these two tables.

## Inspect it in DBeaver

This snapshot currently runs in the local Docker container `thermostat-capstone-dummy-postgres`. Docker Desktop and that container must be running for DBeaver to connect. Add a **PostgreSQL** connection using:

| DBeaver field | Value |
| --- | --- |
| Host | `127.0.0.1` (this computer) |
| Port | `5432` |
| Database | `thermostat_capstone_dummy` |
| Username | `capstone_dummy` |
| Password | Use the password configured for this local database; it is intentionally not recorded here. |

Click **Test Connection**, allow the PostgreSQL driver download if prompted, then click **Finish**. Expand the connection's `public` schema to find both tables. To see names beside recent readings, open a SQL editor for this connection and run:

```sql
SELECT t.name, r.recorded_at, r.spacetemp, r.heattemp,
       r.cooltemp, r.mode, r.state
FROM thermostat_readings AS r
JOIN thermostats AS t USING (thermostat_id)
ORDER BY r.recorded_at DESC, t.name
LIMIT 20;
```

## Scope and cautions

- This is a fixed, local snapshot. The schema in GitHub does not contain the 10,080 rows, and no Compose or seed setup has been added to the repository yet.
- The existing dummy CSV and Grafana demo dashboard use an older column layout (`timestamp`, names in reading rows, and alert columns). They do not directly describe or query this database.
- The repository's `databases & schema/schema.sql` starts with `DROP TABLE` statements. Running it against a populated database **deletes both tables and their data**. It is intended for rebuilding a disposable database, never for preserving live readings.
- The repository's `QueryInfo.pdf` is a sample response for **105 Tara**, not one of these five fictional devices. It reports `schedule = 0` with `schedulepart = 1`, whereas Venstar's general API documentation calls `255` inactive. This demo uses `255` when scheduling is disabled. The sample also reports setpoint bounds that do not bracket its current setpoints. Confirm these behaviors on real T2000 firmware before applying strict validation rules to live data.

## Definition sources

- The repository's `databases & schema/schema.sql` supplies the exact table names, columns, types, and key relationships.
- The repository's `QueryInfo.pdf` supplies an example `GET /` and `GET /query/info` response for a T2000; its values are an example, not readings in this demo.
- The provided *T2000 Owner's Manual & Installation Instructions* explains user-facing concepts such as room temperature, setpoints, fan behavior, time periods, deadband, and mode restrictions.
- [Venstar Thermostat Local API documentation](https://developer.venstar.com/documentation/) supplies the API field descriptions and numeric code definitions.
