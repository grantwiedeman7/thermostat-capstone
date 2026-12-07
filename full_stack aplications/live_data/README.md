# Thermostat collector 

V3 is a separate local project. It collects approved Venstar `/query/info` readings into PostgreSQL, queues them in SQLite if PostgreSQL is unavailable, and shows data in Grafana. Its web UI shows known thermostats and manages address checks, approval, and collection. An API name can suggest a unit ID; it does **not** prove the physical room.

## Files and data flow

| Item | Purpose |
| --- | --- |
| `compose.yaml` | Starts V3 services with separate named volumes. |
| `.env.example` | Safe template for ignored `.env`; replace all password placeholders. |
| `inventory/devices.example.json` | Empty, unapproved template for ignored `inventory/devices.json`. |
| [collector/](collector/README.md) | Parser, candidate verifier, MAC/IP updater, SQLite queue, PostgreSQL replay, and paused supervisor. |
| [ui/](ui/README.md) | Local browser controls using an inventory bind mount and a persistent control volume. No Docker socket. |
| [database/](database/README.md) | Schema, migrations, and writer account. |
| [grafana/](grafana/README.md) | Dashboard and read-only database account. |
| [weather/](weather/README.md) | Separate weather collector and database. |
| [inventory/](inventory/README.md) | Approved inventory template and private roster instructions. |
| [launcher/](launcher/README.md) | Ready-to-run Windows launcher and usage instructions. |
| `compose.dev.yaml` | Optional UI development overlay for template and static file mounts. |
| `.gitignore`, `.dockerignore` | Exclude private runtime state and generated files from Git or Docker builds. |
| `.gitattributes` | Uses Unix line endings for shell scripts and SQL files. |
| `README.md` | Project map, setup and operational quick reference. |

The UI follows a familiar HTML/CSS/JavaScript layout. Edit `ui/templates/index.html` for the main page, `ui/templates/approval.html` for the approval preview, `ui/static/style.css` for the appearance, and `ui/static/main.js` for search and the feed check spinner. `ui/app.py` is the Flask server that fills in live values and checks protected actions; `ui/logic.py` handles inventory and control files. The HTML templates need Flask to render their `{{ ... }}` values, so view them through the running UI rather than opening the files directly.

### Edit the UI in VS Code while Docker runs

The normal Compose setup copies UI files into its image. For quicker HTML, CSS, and JavaScript editing, switch **only the UI service** to the optional development mount once:

```powershell
docker compose -f compose.yaml -f compose.dev.yaml up -d --no-deps --build ui
```

Keep that terminal in the V3 folder. Edit the files under `ui/templates/` and `ui/static/` in VS Code, then refresh `http://127.0.0.1:8088` in your browser. Use Ctrl+F5 if the browser shows cached CSS or JavaScript. The development file [compose.dev.yaml](compose.dev.yaml) mounts only those UI files and enables template reload; it does not restart the collector or database. Python changes in `ui/app.py` or `ui/logic.py` still need `docker compose -f compose.yaml -f compose.dev.yaml up -d --no-deps --build ui` again. To return to the normal image-based UI, run `docker compose up -d --no-deps ui`.

The approved inventory supplies the stable thermostat ID and expected API name. The collector requests `/query/info`, timestamps its observation, saves the result in its SQLite queue, then writes it to PostgreSQL. Grafana reads PostgreSQL. Tom's feed supplies MAC-to-IP snapshots. The existing discovery CLI can still request candidate endpoints and propose an ID from the API name. A name of `603`, JSON number `603`, or `603 Tara` proposes the same ID, `T603`; the actual reported name is saved as text in PostgreSQL. Other response fields, including room temperature, are still required. You must explicitly approve the MAC-to-ID pairing before collection can include it.

## First startup in PowerShell

Start Docker Desktop in Linux-container mode. On a new installation, run the setup below. Once configured, you can start the project with the [MUFO desktop launcher](launcher/README.md).

```powershell
Set-Location 'C:\path\to\live_data'
Copy-Item .env.example .env
Copy-Item inventory\devices.example.json inventory\devices.json
notepad .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
```

Set distinct strong passwords in `.env` before `up`. Keep `ENABLE_REAL_POLLING=NO` for first startup. The collector starts paused and the inventory contains no approved devices. V3 defaults are **UI 8088**, **Grafana 3004**, and **PostgreSQL 5438**, bound to `127.0.0.1`. An isolated Docker test used different ports; resolve any conflict with these defaults in `.env` on the laptop and rerun Compose.

Open [the operator UI](http://127.0.0.1:8088). Place the private roster in `inventory/known-thermostats.json` to display the known unit IDs, exact API names, and MACs immediately. The lab copy needs this private file separately from the Git checkout. An incomplete API name appears in the roster but cannot be selected for approval.

**Check Addresses** fetches only Tom’s feed and looks up known MACs. A proposed address stays in **Candidate IP** until the collector verifies the reported name for the approved device. Refresh the UI to see the latest updater results published to PostgreSQL. If the feed fails, the previous successful snapshot and timestamp stay visible.

To enroll roster devices, pause collection, click **Check Addresses** in Readiness, then run **Verify Thermostats**. Select verified rows in **Known Thermostats** or open a bulk approval preview. Review the verified names and IPs, type `APPROVE`, and click **Confirm approval**. This backs up and updates `inventory/devices.json`. The saved verification results support approval for up to one hour even if the feed later becomes unavailable.

After approval, set `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST` in `.env`, then apply it:

```powershell
docker compose up -d --force-recreate collector ui
```

Click **Start or resume** in the UI. The collector rechecks both the `.env` and inventory approval gates before polling approved active devices. **Pause** stops new polls without stopping PostgreSQL. The desired state survives restart; the gates are rechecked before resumed polling. Click Pause before a restart if you want the next start paused.

For dynamic IP updates, set `ENABLE_ADDRESS_UPDATES=YES` in `.env` and `address_updates.enabled=true` in the inventory. After recreating the collector, it matches approved MACs to Tom's feed and checks the API name before using a changed IP. Failed checks leave that device unavailable. The AP name is diagnostic context, not a unit identifier.

## Readings and operations

Open [Grafana](http://127.0.0.1:3004) using `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD` from `.env`. For DBeaver use host `127.0.0.1`, port `5438`, database `thermostat_live`, user `database_owner`, and the owner password from `.env`, unless you changed those values.

```sql
SELECT count(*) FROM thermostats;
SELECT thermostat_id, max(recorded_at) AS last_reading FROM thermostat_readings GROUP BY thermostat_id ORDER BY thermostat_id;
SELECT thermostat_id, outcome, attempted_at FROM collector_poll_attempts ORDER BY attempted_at DESC LIMIT 30;
SELECT * FROM thermostat_address_status LIMIT 30;
```

Inspect services with `docker compose ps` and recent logs with `docker compose logs --tail=100 collector ui db`. A growing queue or old last reading deserves investigation.

`docker compose down` stops V3 while preserving its named volumes. `docker compose up -d --build --wait` starts it again. **`docker compose down -v` deletes V3's local readings, queued records, control state, weather data, and Grafana data.** V2 uses a different project name and volumes; always run commands from the intended folder.

## Delete Readings

Pause collection and open **Collection Controls > Delete Readings**. Choose a date range or all readings, preview the counts, then type `DELETE` to confirm. Both selected days are included in America/Chicago, accounting for daylight saving changes.

Deletion removes readings by observation time, poll attempts by scheduled time, and affected collector status summaries. Polling recreates summaries when resumed. Thermostat identities, approvals, the roster, address history, weather, and Grafana settings are preserved. Matching queued poll events block deletion until replay finishes and collection is paused again.

Set a distinct `READINGS_DELETE_PASSWORD` in the private `.env`. On an existing installation, update the `ui`, `collector`, and `database` folders and `compose.yaml`. Keep the existing private configuration and inventory. With PostgreSQL running, apply permissions and rebuild from the project root:

```powershell
docker compose run --rm --no-deps address-migrate
docker compose up -d --build --no-deps ui collector
```

The storage summary covers the readings table and indexes. PostgreSQL reuses freed space, so deleting rows may leave file size and laptop free space similar.

## Offline checks and limits

```powershell
python -m pip install -r collector\requirements.txt -r ui\requirements.txt
python -m unittest discover -s collector\tests -p 'test_*.py'
python -m unittest ui\test_ui.py
docker compose --env-file .env.example config --quiet
```

On November 17, 2026, an isolated Compose project with a local fake feed and fake thermostat verified UI approval, the disabled start gate, polling of only the approved fixture, pause and restart behavior, and SQLite replay after its test PostgreSQL service was stopped and restarted. Grafana provisioned the dashboard and both data sources reported healthy connections. The isolated test containers and fake-data volumes were removed afterward. These tests do not establish campus routing, real thermostat response behavior, unit-to-MAC physical identity, or every dashboard panel's behavior. The lab laptop still needs access to Tom's feed and the approved thermostats. Never upload `.env`, `inventory/devices.json`, reports, backups, SQLite files, or database dumps to Git.
