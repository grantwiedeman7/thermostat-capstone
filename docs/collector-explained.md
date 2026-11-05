# The collector in one page

## What it does

Every minute, the collector asks each **active** thermostat "what are you doing right now?" and saves the answer in the database. Grafana reads that database to draw the dashboards.

```
General Services' sheet ──► collector ──► database ──► Grafana (Home, Unit Detail)
  inventory/thermostats.xlsx   asks each       PostgreSQL     http://localhost:3000
                               thermostat      (thermostat_live)
                               GET /query/info       ▲
                                                     │
                               weather service ──────┘  (KCOU outdoor temp every 15 min)
```

## The five things to know

1. **The sheet is the list.** `inventory/thermostats.xlsx` says which thermostats exist. Only rows with status `active` are polled. The collector re-reads the file about every 30 seconds, so a saved change goes live without a restart.
2. **One question per thermostat per minute.** It sends `GET http://<ip>/query/info` (read-only). Requests are spread across the minute, with at most 24 in flight at once. Each request has a 4-second limit and one retry.
3. **Nothing is lost if the database hiccups.** Each answer is saved first to a small file on disk (the "spool"). A second loop copies the spool into PostgreSQL. If the database is down, readings wait in the spool and catch up later.
4. **Failures are recorded, never invented.** A thermostat that doesn't answer gets a row in `collector_poll_attempts` and a failure count in `collector_status`. It never gets a fake temperature.
5. **Safety gates (Ted's design, kept).**
   - Nothing polls until `.env` says `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST`.
   - Only IPs in the sheet are ever contacted, including by the test command.
   - Example rows and documentation-only addresses are refused.

## What happens when the sheet changes

| Change in the sheet | What the collector does within ~30 s |
| --- | --- |
| New row, status `active` | Starts polling it. Saves it to `thermostats`. Reads its model and firmware once from `GET /`. |
| Status `pending` | Saved to the database, not polled. It can be tested by IP. |
| `active` → `retired` | Stops polling it. The database marks it inactive and keeps its history. |
| IP changed on the same row | Polls the new IP. History continues under the same ID. |
| Row deleted | Stops polling it. The database marks it `removed` and keeps its history. |
| A row has a mistake (duplicate ID or IP, bad IP, missing room) | That row alone is skipped and logged. Every other row keeps working. |
| File can't be read (half-saved, wrong columns) | Logged. The collector keeps using the last good version. |

Every change is also written to the `thermostat_changes` table. That table is the **Recent inventory changes** panel on the Home dashboard.

## Where the data goes

| Table | One row per | Written by |
| --- | --- | --- |
| `thermostats` | thermostat (ID, building, room, IP, status, model, firmware) | collector, from the sheet and `GET /` |
| `thermostat_readings` | successful reading (room temp, setpoints, mode, state, …) | collector |
| `collector_poll_attempts` | request, successful or not, with how long it took | collector |
| `collector_status` | thermostat: last success, failures in a row | collector |
| `thermostat_changes` | inventory change (added, IP moved, retired…) | database trigger |
| `outdoor_temps` | KCOU observation | weather service |
| `recovery_events` (view) | heating/cooling run, used for efficiency | computed by the database |

## The files

| File | What it is |
| --- | --- |
| `live_data/compose.yaml` | Starts all four parts: db, collector, weather, grafana |
| `live_data/collector/start.py` | Safety gate. Also `--check` (check the sheet) and `--list` |
| `live_data/collector/inventory.py` | Reads the sheet and applies the row rules above |
| `live_data/collector/reliability.py` | Polling, spool, replay into PostgreSQL, live reload |
| `live_data/collector/check_connection.py` | Test one thermostat by ID or IP |
| `live_data/collector/make_inventory.py` | Builds the sheet from IT's client export |
| `live_data/database/init/03-pipeline-extras.sh` | Weather table, efficiency view, change history, Grafana login |
| `live_data/manage-live-collector.ps1` | Menu for the lab Windows computer |

## Commands (run in the `live_data` folder)

```
docker compose up -d --build                     start or update everything
docker compose ps                                is everything running?
docker compose logs --tail 40 collector          what the collector is doing
docker compose run --rm --no-deps --entrypoint python collector /app/start.py --check
                                                 check the sheet for problems (contacts nothing)
docker compose run --rm --no-deps --entrypoint python collector /app/check_connection.py --ip 10.1.2.3
                                                 test one thermostat that is in the sheet
```

Never run `docker compose down -v`. The `-v` deletes the database.

## Reading the log

| Log line | Meaning |
| --- | --- |
| `inventory_loaded … 2 active, 1 pending` | Started and read the sheet |
| `inventory_change added=TARA-1312 removed=TARA-1313` | A sheet edit was applied |
| `inventory_row_skipped row 7 (TARA-1310): IP 10.44.0.11 is already used by TARA-1308` | Fix that row in the sheet |
| `inventory_reload_failed … keeping_last_good=2` | The file couldn't be read. Save it again or check the column names |
| `device_info device=… model=T2000 firmware=5.65` | Read the thermostat's model once |
| `queue_health pending=0` | Every reading has reached the database. A growing number means the database is unreachable |
| `replay_failed` | Database problem. Readings are safe in the spool until it's fixed |
