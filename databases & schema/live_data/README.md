# Live thermostat collector

This project is for collecting approved Venstar T2000 `GET /query/info` responses from a laptop about once per minute. It stores readings in PostgreSQL and keeps a local disk queue if database writes are temporarily unavailable. The example inventory is fictional and **cannot start polling**. No mock thermostat is included.

**Full pipeline (branch `grant-full-pipeline`):** this folder now also starts the KCOU weather service and Grafana (Home and Unit Detail at http://localhost:3000). The thermostat list can be General Services' Excel sheet `inventory/thermostats.xlsx`, which the collector re-reads every 30 seconds; `devices.json` still works when no sheet is present. Start with:

- `docs/collector-explained.md`: what the collector does, in one page
- `docs/general-services-guide.md`: adding and changing thermostats in the sheet
- `docs/lab-day-runbook.md`: step-by-step setup on the lab computer

After cloning the repository, open PowerShell in this folder (the one containing `compose.yaml`). Run the commands below from there; the folder's location on your laptop may differ. Docker Desktop supplies Python and PostgreSQL inside containers; neither needs a separate laptop installation.

## What to upload to GitHub

Upload this folder with its subfolders and the files listed below. Keep `.env.example`, `inventory/devices.example.json`, `.gitignore`, and `.dockerignore` included. Do **not** upload `.env`, `inventory/devices.json`, local SQLite files, or database data. Those two private configuration files are created separately on each laptop. Git respects `.gitignore` when adding files normally, but a manual upload in GitHub's website requires you to check the selected files yourself.

## What is in this folder

| Path | Purpose |
| --- | --- |
| `compose.yaml` | Runs the collector and a PostgreSQL database on this laptop. PostgreSQL is exposed only to this laptop. |
| `manage-live-collector.ps1` | Menu for starting collection or testing one approved thermostat before collection starts. |
| `.env.example` | Names the local settings and contains password placeholders. Copy it to the ignored `.env`. |
| `.gitignore` | Keeps local passwords, approved inventory, and generated files out of Git. |
| `.dockerignore` | Keeps those local files out of the Docker build context. |
| `inventory/devices.example.json` | Shows the inventory format with a documentation-only address. Copy and replace it with approved devices in ignored `inventory/devices.json`. |
| `collector/reliability.py` | Polls devices with bounded concurrency and timeouts; writes events to a persistent SQLite queue; replays them into PostgreSQL. |
| `collector/start.py` | Blocks startup until the inventory and environment are explicitly enabled and validated. It also lists and selects approved active devices for the menu. |
| `collector/check_connection.py` | Makes one approved `/query/info` request from inside the collector container when asked. |
| `collector/Dockerfile` and `collector/requirements.txt` | Build the Python collector container with its Python dependencies. |
| `collector/tests/test_live.py` | Checks inventory approval and polls a temporary local HTTP fixture into the SQLite queue. |
| `collector/tests/test_menu.py` and `test_menu.ps1` | Check device selection and menu commands without contacting thermostats or running Docker services. |
| `database/schema.sql` | Creates the two core tables on a **new empty database only**. It has `DROP TABLE` statements. |
| `database/migration.sql` | Adds collection status, poll attempts, and one-reading-per-device-per-slot protection. |
| `database/init/02-writer.sh` | Creates a restricted writer login when a new local database volume initializes. |

## How data moves

The approved inventory gives each device a stable `thermostat_id`, building, unit, IP address, and `/query/info` URL. The thermostat API supplies its reported name, temperatures, setpoints, mode, state, and other response fields. The collector adds scheduled and observed times, outcomes, latency, and parser version. A completed poll is committed to the persistent SQLite queue first. The replay worker then inserts it into PostgreSQL. The API does not provide the exact time its sensor measured the room; `recorded_at` is the collector's observation time.

PostgreSQL has `thermostats`, `thermostat_readings`, `collector_poll_attempts`, and `collector_status`. A failed poll produces an attempt and status update, not a fabricated temperature. Devices are spread across each minute with at most 24 simultaneous requests by default. A response has a four-second total request deadline and at most one retry for a transient error while time remains.

## Optional offline tests

From this directory, use the collector image so the declared Python dependencies are installed:

```powershell
docker compose --env-file .env.example build collector
docker compose --env-file .env.example run --rm --no-deps --entrypoint python collector -B -m unittest discover -s /app/tests -v
powershell -NoProfile -ExecutionPolicy Bypass -File .\collector\tests\test_menu.ps1
```

`--no-deps` keeps PostgreSQL stopped, and the test command replaces the collector startup command. The Python tests use a temporary localhost HTTP fixture; the PowerShell tests replace Docker commands with local test functions. Neither test contacts real thermostats or starts continuous polling. The placeholder passwords in `.env.example` are used only to satisfy Compose configuration for this offline test.

## Before the first real-device test

You need Docker Desktop running with its Linux container engine, approved thermostat IP addresses and stable IDs, and a network route from this laptop to each device's HTTP API (normally TCP port 80). Confirm the laptop's approved static IP and firewall rule with the network team. Docker Desktop's container traffic must also be able to reach those addresses. Start with one approved thermostat before adding the full inventory. DBeaver is optional; it is a separate database viewer.

In PowerShell, check that Docker is ready:

```powershell
docker info
docker compose version
```

If `docker info` cannot connect, start Docker Desktop and wait for its engine to finish starting. These commands do not start this project.

### 1. Create private settings and inventory

Open PowerShell in this folder and run:

```powershell
Copy-Item .env.example .env
Copy-Item inventory/devices.example.json inventory/devices.json
notepad .env
notepad inventory/devices.json
```

Replace both local database password placeholders in `.env` with different strong passwords. Leave `ENABLE_REAL_POLLING=NO` until the inventory is reviewed. The `.env` and `inventory/devices.json` files are ignored by Git; do not send them to GitHub.

Replace the example entry with approved devices. Each device needs a unique stable `thermostat_id`, `building`, `unit`, `url`, and `ip_address`. The IP in `url` must match `ip_address`. Set `active` to `true` for devices you want polled. For one approved device, the format is:

```json
{
  "approved_for_polling": false,
  "interval_seconds": 60,
  "max_workers": 24,
  "request_timeout_seconds": 4,
  "connect_timeout_seconds": 2,
  "devices": [
    {
      "thermostat_id": "T001",
      "building": "Approved building",
      "unit": "Approved unit",
      "url": "http://<approved-device-IP>/query/info",
      "ip_address": "<approved-device-IP>",
      "active": true
    }
  ]
}
```

Replace both angle-bracket placeholders with the **same approved IP address** and replace `T001` with the approved stable ID for that physical device. Add the remaining devices only after the one-device pilot works. Do not use the documentation address `192.0.2.10`; startup rejects it and example IDs. Keep `approved_for_polling` false until the list is reviewed. Then set it to `true` and set `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST` in `.env`. Both are required. A missing inventory, unapproved inventory, or unchanged example prevents collection. Save both files before using the menu.

### 2. Test one thermostat before starting collection

From this directory, open the menu:

```powershell
.\manage-live-collector.ps1
```

If Windows blocks the script, use `powershell -NoProfile -ExecutionPolicy Bypass -File .\manage-live-collector.ps1` for that launch. This does not permanently change the system execution policy.

Choose **Test one thermostat connection** to see the approved active devices, then select one by number or `thermostat_id`. The menu first checks Docker Desktop, `.env`, the approved inventory, and both approval gates. It then runs the existing connection checker in a one-off collector container. This makes exactly one read-only real `GET /query/info` request. It does not start the continuous collector, start PostgreSQL, change thermostat settings, or store a reading. Docker Desktop must be running, and the collector container needs an HTTP route to that thermostat.

The menu's **Start collection** option validates the same settings, then runs `docker compose up -d --build --wait`. **Exit** closes the menu. Set `approved_for_polling` to `true` and `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST` before using either active option. These settings permit a one-device connection check without starting collection; they do not start the collector on their own.

To run the one-device check manually without the menu, first build the collector image, then replace `T001` with an approved active ID:

```powershell
docker compose build collector
docker compose run -T --rm --no-deps --entrypoint python collector /app/check_connection.py T001
```

### 3. Start with PostgreSQL on this laptop

```powershell
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
docker compose logs --tail 50 collector
```

The menu's **Start collection** option runs the `docker compose up -d --build --wait` command above for you. Use either method. `docker compose ps` should show `db` healthy and `collector` running. If the collector is restarting, read its logs; the startup gate prints the reason. Polling begins at the next minute boundary, so wait at least a minute before checking for a reading. The database and SQLite queue use separate named Docker volumes. Restarting containers preserves them.

### 4. Inspect readings on this laptop

In DBeaver, create a PostgreSQL connection with host `localhost`, port `5435` (or `LOCAL_DB_PORT` in `.env`), database `thermostat_live` (or `POSTGRES_DB`), user `database_owner` (or `POSTGRES_USER`), and the `POSTGRES_PASSWORD` from your local `.env`. The collector uses its separate `COLLECTOR_WRITER_USER` account. Under **Schemas > public > Tables**, inspect the four tables named above.

Useful SQL queries:

```sql
SELECT count(*) AS devices FROM thermostats;

SELECT date_trunc('minute', scheduled_at) AS minute,
       count(*) AS readings, count(DISTINCT thermostat_id) AS devices
FROM thermostat_readings
GROUP BY 1 ORDER BY 1 DESC LIMIT 10;

SELECT thermostat_id, scheduled_at, outcome, error_text
FROM collector_poll_attempts
WHERE outcome <> 'success'
ORDER BY scheduled_at DESC LIMIT 25;

SELECT thermostat_id, last_success_at,
       now() - last_success_at AS reading_age, last_outcome, consecutive_failures
FROM collector_status
ORDER BY last_success_at NULLS FIRST;
```

For queue and replay health, run `docker compose logs --tail 100 collector` and look for `queue_health pending=...`. A growing pending count or old `last_success_at` needs investigation. The database can be healthy while individual thermostat polls fail.

For the first pilot, confirm that the selected device appears in `thermostats`, then run this query in DBeaver. It should return a recent row with a room temperature after a successful poll and replay:

```sql
SELECT thermostat_id, recorded_at, scheduled_at, spacetemp
FROM thermostat_readings
ORDER BY recorded_at DESC
LIMIT 10;
```

If DBeaver is unavailable, use the PostgreSQL command-line client inside the database container. It reads the local `.env` values through the container, so there is no password in the command:

```powershell
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

At the `psql` prompt, paste the SQL query above, then type `\q` to exit.

### Pause, resume, stop, and restart

```powershell
docker compose stop collector
docker compose start collector
docker compose down
docker compose up -d --build --wait
```

Run each command separately as needed. `stop collector` pauses polling while PostgreSQL keeps running. `down` stops and removes containers but preserves both named volumes. The next `up` resumes using the existing database and queued records. Do not run a second collector against the same inventory and database at the same time.

**Destructive reset:** `docker compose down -v` deletes this project's locally stored PostgreSQL readings **and** the queued records. Only use it if you intend to discard both. `database/schema.sql` also contains `DROP TABLE` statements; it is mounted for initialization of a fresh local volume, and must not be rerun against a populated database.

## Common setup problems

| Symptom | Check |
| --- | --- |
| Docker command cannot connect | Start Docker Desktop and confirm `docker info` succeeds with Linux containers. |
| Menu says a file or approval is missing | Create `.env` and `inventory/devices.json`, replace example values, then explicitly set both approval flags after reviewing the device list. |
| Connection test times out or reports a network error | Confirm the device IP is current, its Local API is enabled, and the laptop **and collector container** have an approved route to its HTTP port. Do not infer container access from a browser test alone. |
| Connection test reports HTTP or invalid JSON | Review the status/error shown by the menu and the device's actual `/query/info` response with the network/device team. Do not change the collector's expected fields without checking the device response. |
| Collector is restarting | Run `docker compose logs --tail 100 collector` and check the inventory, `.env`, and approval flags. |
| Database is healthy but no reading appears | Wait for the next minute, inspect `collector_poll_attempts`, `collector_status`, and collector logs; check for a growing queue. |
| DBeaver cannot connect | Check `docker compose ps`, use `localhost` and `LOCAL_DB_PORT` from `.env`, and accept DBeaver's PostgreSQL driver download prompt if offered. |
| Port is already in use | Choose an unused `LOCAL_DB_PORT` in `.env`, then recreate the stack with `docker compose up -d --build --wait`. |

## What this setup proves

Local HTTP fixture tests and the mock project can verify scheduling, response parsing, queueing, and SQL writes. They cannot establish that campus firewall rules permit the laptop to reach a Venstar device or that every device's firmware returns the same fields. Confirm those points with an approved one-device pilot, then expand gradually while watching failure and freshness data.


