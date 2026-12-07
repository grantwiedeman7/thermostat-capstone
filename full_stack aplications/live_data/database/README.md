# V3 database guide

## Where data lives

| Storage | What it contains | Who writes or reads it |
|---|---|---|
| PostgreSQL `thermostat_live` (the default name), service `db` | Device inventory mirrored from the approved local file, readings, poll history, and address history and status | Collector writes it, Grafana and Collector Center read it |
| PostgreSQL `weather`, service `weather-db` | Outdoor weather station temperatures | Weather service writes it, Grafana reads it |
| SQLite spool in the `collector_spool` volume | Pending poll events, address state, and address events awaiting delivery | Collector writes and replays it |
| Local inventory and control files | Known MAC-to-unit roster, saved verification, approved polling inventory, and control state | Operator UI and collector use different files for different purposes |

Tom's address feed associates a MAC with an IP and access point at a point in time. An access point label is network context. The private roster can still show a unit and MAC when a device is offline. Verification is a separate check of the API response. Approval writes `inventory/devices.json`, and the collector mirrors the approved inventory to PostgreSQL when it synchronizes. Approving a device does not itself create readings.

## Files and initialization

| File | Purpose |
|---|---|
| [schema.sql](schema.sql) | Base definitions for `thermostats` and `thermostat_readings`. The opening `DROP TABLE` statements are destructive. Use this script for a fresh or disposable database. |
| [migration.sql](migration.sql) | Additive core migration. Adds inventory fields and scheduled/ingestion timestamps and creates the attempts and status tables and indexes. |
| [address-migration.sql](address-migration.sql) | Adds the MAC column and creates the address history and status tables. |
| [migrate-address.sh](migrate-address.sh) | Compose's one-shot migration applies the address schema, grants writer privileges, and runs the optional readings maintenance setup. |
| [prepare-readings-maintainer.sh](prepare-readings-maintainer.sh) | If configured, provisions a dedicated account with `SELECT` and `DELETE` on `thermostat_readings`, `collector_poll_attempts`, and `collector_status`. The Grafana reader keeps its existing read-only access. |

| [init/02-writer.sh](init/02-writer.sh) | Creates the collector writer role on a fresh volume and grants access to the four core tables. See [init](init/README.md). |
| [README.md](README.md) | This database reference. |

### Delete Readings in Collector Center

To enable deletion, set a distinct `READINGS_DELETE_PASSWORD` in the project's private `.env`. From the project root with PostgreSQL running, provision the account and rebuild the UI and collector:

```powershell
docker compose run --rm --no-deps address-migrate
docker compose up -d --build --no-deps ui collector
```

Pause collection before applying the update if the collector is running. In **Collection Controls → Delete Readings**, pick both dates (inclusive in America/Chicago) or all readings, preview the exact row count, and type `DELETE` to confirm. Cancel returns to your selection. The UI blocks deletion until the supervisor confirms the worker is stopped. If the queue contains a reading or poll event in the selection or cannot be inspected, the UI blocks the operation. Let replay finish, pause again, and make a fresh preview. Queued events outside the range stay in the queue.

Deletion removes selected readings and poll attempts. Attempts are selected by scheduled time. A date range clears the status summary of devices with matching attempts, last scheduled polls, or last successes. Delete all clears every summary. Polling creates new summaries when collection resumes. Charts and lists that read `thermostat_readings` can show gaps or no recent readings. The displayed storage size includes indexes and may remain similar after deletion because PostgreSQL retains allocated space for reuse.

On a fresh `db` volume, PostgreSQL's entrypoint runs the mounted base schema, core migration, address migration, and writer setup in filename order. On an existing volume, the initialization directory does not run again. Compose's separate `address-migrate` service applies the address migration and grants the writer access. A database from before the core migration still needs that additive migration and its role grants. A database dump may also have fewer tables or columns depending on when it was made.

The default host connection for `thermostat_live` is `127.0.0.1:5438`, unless `LOCAL_DB_PORT` changes it. Enter the local database name and credentials in DBeaver. The weather service has no published host port in the default Compose file and is reachable by its container hostname within Compose.

## Thermostat database tables

In the column references below, **required** means the SQL column is non-null. `timestamptz` represents an instant. DBeaver can display the same instant in a different time zone. A nullable numeric zero is a recorded value, whereas SQL `NULL` means no value was stored.

### `thermostats` — device inventory

One row represents a stable project identity, such as `T999`. Look here to relate readings and events to a unit or MAC. The collector preserves device rows that have existing history when it marks them inactive.

| Column | Type | Meaning and source |
|---|---|---|
| `thermostat_id` | text, primary key | Stable project ID from the approved inventory. Other per-device tables join on it. |
| `name` | text, required | Initially the inventory label or ID, later the latest accepted API-reported name. |
| `building` | text, required | Building label from the approved inventory. |
| `ip_address` | inet, unique | Configured static or currently resolved dynamic IP when the collector synchronizes. Can be null for retired or unresolved devices. |
| `model` | text | Optional model metadata. Available from the thermostat's `GET /`, but the normal collector write path leaves it unpopulated. |
| `firmware` | text | Optional firmware version. The normal collector does not populate it. |
| `api_ver` | integer | Optional API version. The normal collector does not populate it. |
| `device_type` | text | Optional API device type. The normal collector does not populate it. |
| `unit` | text | Unit label from inventory, if supplied. Stored as text. |
| `active` | boolean, required | Whether the inventory row is active. It is not a reachability measurement. |
| `name_observed_at` | timestamptz | Time of the accepted API name observation. Null before a successful observation is saved. Older replayed readings do not replace a newer name. |
| `mac_address` | macaddr | Inventory MAC, when available. A partial unique index prevents duplicate non-null MACs. |

### `thermostat_readings` — successful observations

One row represents an accepted poll result. Look here for temperature, setpoints, operating mode, or historical plots. The composite key is `(thermostat_id, recorded_at)`. The device ID references `thermostats`. A partial unique index also enforces one reading per thermostat and populated `scheduled_at` slot, which protects against duplicate replay.

| Column | Type | Meaning and source |
|---|---|---|
| `thermostat_id` | text, required | Device ID used by the collector for the poll. |
| `scheduled_at` | timestamptz | Intended time slot. Older rows may lack it. |
| `recorded_at` | timestamptz, required | Collector observation time from the event. The database default is `now()` only if the insert omits it. |
| `ingested_at` | timestamptz, required | Time assigned by PostgreSQL's insert transaction. |
| `spacetemp` | numeric | Measured room temperature. A valid value is required by the current response parser. The SQL column permits null in historical or other data. |
| `heattemp` | numeric | Heating setpoint, in the device's temperature units. |
| `cooltemp` | numeric | Cooling setpoint, in the device's temperature units. |
| `mode` | integer | Configured operating mode. V3's dashboard labels 0 Off, 1 Heat, 2 Cool, and 3 Auto. |
| `state` | integer | What the equipment is doing. V3 recognizes 0 idle, 1 heating, 2 cooling, 3 lockout, and 4 equipment error. |
| `activestage` | integer | Active equipment stage code reported by the device. Interpretation can depend on model and configuration. |
| `fan` | integer | Fan mode setting code. |
| `fanstate` | integer | Actual fan state code. |
| `away` | integer | Device's away flag or code. |
| `schedule` | integer | Device's schedule setting or flag. |
| `schedulepart` | integer | Reported part of the active schedule. |
| `tempunits` | integer | Temperature scale code. V3's dashboard interprets 0 as Fahrenheit and 1 as Celsius. |
| `hum_setpoint` | integer | Humidification setpoint reported by the device. |
| `dehum_setpoint` | integer | Dehumidification setpoint reported by the device. |
| `cooltempmin` | numeric | Minimum allowed cooling setpoint. |
| `cooltempmax` | numeric | Maximum allowed cooling setpoint. |
| `heattempmin` | numeric | Minimum allowed heating setpoint. |
| `heattempmax` | numeric | Maximum allowed heating setpoint. |
| `setpointdelta` | numeric | Device-reported setpoint delta in its temperature scale. |
| `availablemodes` | integer | Raw supported-modes code. Consult model-specific API documentation before decoding it. |

Optional API fields may be null when a model omits them. V3 stores raw device codes. See [Venstar's Local API documentation](https://developer.venstar.com/documentation/) for API field descriptions and model caveats.

Example in one time zone: a poll scheduled for 10:00 answers at 10:00:02. If PostgreSQL is unavailable, SQLite holds the event until replay at 10:18. The saved values are `scheduled_at` 10:00, `recorded_at` 10:00:02, and approximately 10:18 for `ingested_at`.

### `collector_poll_attempts` — attempt history

One row represents one recorded request attempt or a scheduler-generated `skipped` record. A timeout followed by a successful retry gives two attempt rows in a single scheduled slot and one reading. The ID references `thermostats`, and an index on device and descending scheduled time supports recent history queries.

| Column | Type | Meaning and source |
|---|---|---|
| `attempt_id` | uuid, primary key | Collector-generated unique ID. Replay ignores duplicate IDs. |
| `thermostat_id` | text, required | Device that the attempt targeted. |
| `scheduled_at` | timestamptz, required | Slot shared by the original request and any retries. |
| `attempted_at` | timestamptz, required | When the attempt started, or the intended missed time for a synthetic skipped row. |
| `completed_at` | timestamptz, required | When the attempt completed, or when the scheduler recorded a skipped slot. |
| `outcome` | text, required | Result such as `success`, `timeout`, `network_error`, `parse_error`, `http_503`, or `skipped`. |
| `latency_ms` | integer, required | Nonnegative elapsed attempt time in milliseconds, measured with a monotonic clock. A skipped row uses 0. |
| `error_text` | text | Optional failure detail. |
| `ingested_at` | timestamptz, required | PostgreSQL insertion transaction time. |

### `collector_status` — latest polling summary

One row summarizes the newest ingested scheduled slot for a device. Look here for the last success or failure streak. The summary only updates from a later slot, so an old replay does not overwrite it. A recorded failure can arrive late, and a device may still show an old success if collection stopped.

| Column | Type | Meaning and source |
|---|---|---|
| `thermostat_id` | text, primary key | Device ID referencing `thermostats`. |
| `last_scheduled_at` | timestamptz | Latest ingested scheduled slot reflected in this row. |
| `last_attempt_at` | timestamptz | Start time of the final recorded attempt in the slot, or null when the event has no attempts. |
| `last_success_at` | timestamptz | Last accepted observation time. A later failed slot preserves the previous success. Null if none has been stored. |
| `consecutive_failures` | integer, required | Consecutive newer unsuccessful slots ingested into the summary. A successful slot resets it to 0. Individual retries do not each increase it. |
| `last_outcome` | text | Final result code for the slot. |
| `last_error` | text | Optional final error detail. |
| `updated_at` | timestamptz, required | Initialized with `now()`. The current collector upsert does not set it on conflict. Use `last_scheduled_at` for summary recency. |

If the collector is stopped, a missing reading can have no matching attempt record. A dashboard can infer missing readings from expected time slots, while the attempts table records what the collector actually logged.

### `thermostat_address_events` — address history

One row represents a recorded address or feed event. For example, `candidate` can be followed by `name_mismatch` and later `verified`. History is trimmed periodically using configurable age and row limits, which default to 30 days and 50,000 rows. Indexes support queries by device and event time or by event time alone.

| Column | Type | Meaning and source |
|---|---|---|
| `event_id` | uuid, primary key | Unique event identifier from the updater. |
| `thermostat_id` | text, foreign key | Device that the event concerns. Null on feed-level events, such as `feed_failed`. |
| `mac_address` | macaddr | Approved MAC when tied to a device. Feed-wide events can omit it. |
| `old_ip` | inet | Previous address carried by the event, when available. |
| `candidate_ip` | inet | Proposed address for the event, when relevant. |
| `observed_at` | timestamptz, required | When the updater created the event. |
| `source_at` | timestamptz | Original feed timestamp when the event carries one. |
| `outcome` | text, required | Event type or result, such as `candidate`, `verified`, `missing`, `network_not_approved`, `feed_stale`, `feed_failed`, `name_mismatch`, or an HTTP failure. |
| `error_text` | varchar(256) | Optional diagnostic detail limited to 256 characters. |

### `thermostat_address_status` — latest address snapshot

One row per device key or published group key. This snapshot reflects what was replayed to PostgreSQL. SQLite can hold newer state while the database is unavailable. `thermostat_id` is intentionally not a foreign key, so `__feed__` can represent feed-wide status.

| Column | Type | Meaning and source |
|---|---|---|
| `thermostat_id` | text, primary key | Device ID or the special key `__feed__`. |
| `version_at` | timestamptz, required | Time the local state version was saved. Upserts keep a newer stored version over an older incoming one. |
| `payload` | jsonb, required | Snapshot fields below. Keys can be absent depending on which path has populated the record. |

| Payload key | Type or units | Meaning |
|---|---|---|
| `identity` | array of two strings or null entries | Inventory MAC and expected API name used to associate saved state with an approved identity. |
| `dynamic` | boolean | Whether runtime address resolution applies to the unit. |
| `accepted_ip` | IP text or null | Address accepted by the updater. An accepted address stored in the state can still be too old to use when feed evidence expires. |
| `candidate_ip` | IP text or null | Feed address waiting for a successful identity check or retry. |
| `previous_ip` | IP text or null | Former accepted address associated with the change. |
| `last_seen`, `source_at` | Unix seconds | Latest eligible feed observation used for the unit. For `__feed__`, `source_at` is the accepted snapshot version. |
| `verified_at` | Unix seconds | When a candidate passed the identity check. |
| `generation` | integer | Changes when the candidate context changes, so results from an older request can be ignored. |
| `failures`, `next_retry` | integer, Unix seconds | Candidate failure count and earliest next retry time. |
| `outcome`, `error` | text or null | Latest state and any error. Status values include `static`, `unverified`, `pending`, `verified`, and error codes. |
| `reported_name` | text | Returned name for the current recorded mismatch, when captured. |
| `last_fetch`, `last_attempt` | Unix seconds | Feed-wide fields for last accepted fetch and last failed attempt, when recorded. |
| `event_capacity_reached`, `unrecorded_events` | boolean, integer | Feed-wide indicators that the local address-event outbox rejected an event. |
| `version_at` | timestamp string | Copy of the local state version used to populate the SQL column. |

The updater's local SQLite keys `__discovered__` and `__control__` are not replayed to this PostgreSQL table. For a changed endpoint, the feed match creates a candidate and polling waits for a matching `/query/info` name. A mismatch keeps the candidate pending retry and records an error. A match promotes the candidate to accepted unless another device already uses the IP or the address-event queue cannot record the verification.

## Weather database

One row of `weather.public.outdoor_temps` represents a station observation with a usable temperature. The primary key combines station and observation time to deduplicate overlapping lookback fetches.

| Column | Type | Meaning and source |
|---|---|---|
| `station_id` | text, required | The weather service uses station `KCOU`. |
| `observed_at` | timestamptz, required | Timestamp from the weather API observation. |
| `temp_c` | numeric | Original Celsius value. The current writer skips observations without a temperature. |
| `temp_f` | numeric | Celsius converted to Fahrenheit, rounded to one decimal. |

[Weather code](../weather/fetch_outdoor_temp.py) fetches recent observations, normally every 15 minutes with a 24-hour lookback, and inserts rows with duplicate conflicts ignored. The [reader setup script](../grafana/prepare-reader.sh) creates the table in the weather database and grants read access to Grafana.

## SQLite spool and replay

The [collector](../collector/reliability.py) opens its spool in WAL mode with full synchronization and a process lock. A PostgreSQL outage leaves collected events in this local database. After PostgreSQL returns, the replayer validates and writes in order, then removes acknowledged events after a successful PostgreSQL transaction. The updater applies the same commit-before-acknowledge rule to address history.

| SQLite table | Fields and purpose |
|---|---|
| `pending` | Local `id`, device `thermostat_id`, observation `recorded_at`, JSON `payload`, unique `event_id`, `payload_bytes`, and `blocked` flag. The collector upgrades missing columns on an older spool. |
| `quarantine` | Local `id`, unique `event_id`, `reason`, `parser_version`, raw `payload`, `payload_bytes`, and `created_at`. Holds invalid queued events for diagnosis. If quarantine is full, the pending row is marked blocked. |
| `counters` | `key` and integer `value`. The `dropped` counter tracks rejected enqueues when capacity is reached. |
| `address_state` | `key` and JSON `payload`. Holds device snapshots and the updater's feed and control keys. |
| `address_outbox` | `event_id`, JSON `payload`, and byte `size`. Holds address events until replay acknowledges them. |

Capacity settings limit queued row counts and serialized payload bytes. Those totals do not represent all SQLite disk overhead. Events that could not be queued are unavailable for later replay. The spool cannot backfill observations that the collector never made.

## Read-only queries for DBeaver

Run these first examples on `thermostat_live`. Replace fictional `T999` and the example timestamp with your own values.

```sql
-- Latest reading and the difference between observation and database ingestion.
SELECT thermostat_id, scheduled_at, recorded_at, ingested_at,
       ingested_at - recorded_at AS ingest_delay, spacetemp, tempunits
FROM public.thermostat_readings
WHERE thermostat_id = 'T999'
ORDER BY recorded_at DESC
LIMIT 1;

-- Latest failed request. The query leaves scheduler skip records out.
SELECT scheduled_at, attempted_at, outcome, latency_ms, error_text
FROM public.collector_poll_attempts
WHERE thermostat_id = 'T999' AND outcome NOT IN ('success', 'skipped')
ORDER BY attempted_at DESC
LIMIT 1;

-- Compare the summary with the latest attempt, including retries.
SELECT s.thermostat_id, s.last_success_at, s.consecutive_failures,
       s.last_outcome, a.attempted_at, a.outcome AS attempt_outcome
FROM public.collector_status AS s
LEFT JOIN LATERAL (
    SELECT attempted_at, outcome
    FROM public.collector_poll_attempts
    WHERE thermostat_id = s.thermostat_id
    ORDER BY scheduled_at DESC, attempted_at DESC
    LIMIT 1
) AS a ON true
WHERE s.thermostat_id = 'T999';

-- Determine what records exist for a given expected slot.
WITH slot (id, at) AS (VALUES ('T999', TIMESTAMPTZ '2026-01-01 10:00:00+00'))
SELECT CASE
    WHEN EXISTS (SELECT 1 FROM public.thermostat_readings r
                 WHERE r.thermostat_id = slot.id AND r.scheduled_at = slot.at)
        THEN 'Successful reading'
    WHEN EXISTS (SELECT 1 FROM public.collector_poll_attempts a
                 WHERE a.thermostat_id = slot.id AND a.scheduled_at = slot.at
                   AND a.outcome NOT IN ('success', 'skipped'))
        THEN 'Failed attempt recorded'
    WHEN EXISTS (SELECT 1 FROM public.collector_poll_attempts a
                 WHERE a.thermostat_id = slot.id AND a.scheduled_at = slot.at AND a.outcome = 'success')
        THEN 'Success attempt recorded, reading absent'
    WHEN EXISTS (SELECT 1 FROM public.collector_poll_attempts a
                 WHERE a.thermostat_id = slot.id AND a.scheduled_at = slot.at AND a.outcome = 'skipped')
        THEN 'No request, scheduler recorded a skip'
    ELSE 'No attempt recorded'
END AS slot_result
FROM slot;

-- Address timeline and latest saved JSON fields.
SELECT observed_at, source_at, old_ip, candidate_ip, outcome, error_text
FROM public.thermostat_address_events
WHERE thermostat_id = 'T999'
ORDER BY observed_at DESC
LIMIT 20;

SELECT thermostat_id, version_at, payload->>'accepted_ip' AS accepted_ip,
       payload->>'candidate_ip' AS candidate_ip, payload->>'outcome' AS outcome,
       payload->>'reported_name' AS reported_name
FROM public.thermostat_address_status
WHERE thermostat_id IN ('T999', '__feed__');
```

Run this one on `weather`. It returns the most recent outdoor temperature observation from the configured station.

```sql
SELECT station_id, observed_at, temp_c, temp_f
FROM public.outdoor_temps
WHERE station_id = 'KCOU'
ORDER BY observed_at DESC
LIMIT 1;
```

## Backups and first place to look

A PostgreSQL dump covers the database it was made from. Use `pg_restore -l backup.dump` on a PostgreSQL custom archive to inspect its contents and `pg_restore --schema-only --file - backup.dump` to review its schema without restoring. A thermostat database dump does not include the separate weather database, unsent SQLite events, or private roster, inventory, and control files. Restore a dump into a separate database for inspection rather than running the destructive base schema on a populated system.

| Question | Look first |
|---|---|
| Which unit is paired with this MAC even when it is offline? | Known roster in Collector Center |
| Has this unit been approved for collection? | `inventory/devices.json` and Collector Center |
| When did it last report a reading? | `thermostat_readings` or `collector_status.last_success_at` |
| Did the request time out or get retried? | `collector_poll_attempts` |
| Why is an IP change still waiting? | `thermostat_address_status` and `thermostat_address_events` |
| What was the outside temperature? | `weather.public.outdoor_temps` |
| Could data still be waiting to upload? | Collector spool and replay logs |

**Glossary.** A **slot** is a scheduled poll time. A **poll attempt** is an individual request or an explicit scheduler skip record. **Replay** delivers previously queued results. **Ingestion** is acceptance into PostgreSQL. A **candidate IP** is an address awaiting verification. A **foreign key** links one table's device ID to a device row. A **partial unique index** requires uniqueness for the subset of rows specified by its condition.
