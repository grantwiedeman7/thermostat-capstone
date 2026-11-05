# Lab day runbook

Goal: real thermostats flow sheet → collector → database → Grafana on the lab computer, and keep flowing 24/7.

Branch: `grant-full-pipeline`. Folder for every command: `databases & schema/live_data`. On the lab computer, open PowerShell there.

## Before you go (on the Mac)

- [ ] Check that the branch runs on the Mac (see "Mac dry run" at the bottom).
- [ ] Get IT's client export (`clients_2026_9_24...xlsx`) and build the sheet (step 3). You can do this on the Mac and carry the file over on a USB stick or by email. **Don't commit it.**
- [ ] Bring: a USB stick with the sheet, this page, and the three passwords you'll put in `.env`.

## 1. Look first (changes nothing)

```powershell
docker compose ps                         # what is running now (Ted's db + collector?)
docker compose logs --tail 30 collector   # is it collecting? any errors?
type inventory\devices.json               # WRITE DOWN each thermostat_id and IP
git status                                # which branch, any local edits
```

Then count what's already in the database:

```powershell
docker compose exec db psql -U database_owner -d thermostat_live -c "SELECT thermostat_id, count(*), max(recorded_at) FROM thermostat_readings GROUP BY 1;"
```

The IDs you write down matter. To keep the existing history on the same line, reuse those exact IDs in the sheet (step 3).

Then test one thermostat by hand. These requests are read-only:

```powershell
curl.exe http://<ip>/                 # model/firmware: {"api_ver":7,"type":"residential","model":"T2000",...}
curl.exe http://<ip>/query/info       # the live reading
```

## 2. Switch to the full-pipeline branch

```powershell
git fetch
git checkout grant-full-pipeline
git pull
```

`.env` and `inventory/devices.json` are ignored by git, so they stay as they are.

Add **three new lines** to `.env` in Notepad (`notepad .env`). Each password must differ from the others:

```
GRAFANA_DB_PASSWORD=<new password, Grafana's read-only login>
GRAFANA_ADMIN_PASSWORD=<new password, for signing in at localhost:3000>
GRAFANA_PORT=3000
```

## 3. Put the sheet in place

The sheet must be at `inventory\thermostats.xlsx`. When that file exists, the collector uses it instead of `devices.json`.

To build it from IT's export, copy IT's file into `inventory\` first. This command never overwrites an existing sheet:

```powershell
docker compose build collector
docker compose run --rm --no-deps -v "${PWD}/inventory:/work" --entrypoint python collector /app/make_inventory.py /work/thermostats.xlsx --from "/work/<IT file name>.xlsx"
```

Open it in Excel. For each lab thermostat, fill in:

- `thermostat_id`: the ID from `devices.json`, to keep history, or a new one like `TARA-1308`
- `building`
- `room`
- `status` = `pending`

Save. Then **delete IT's original export from `inventory\`** so only the sheet stays there.

Check the sheet. This contacts nothing:

```powershell
docker compose run --rm --no-deps --entrypoint python collector /app/start.py --check
```

Test each one (or use menu option 3):

```powershell
docker compose run --rm --no-deps --entrypoint python collector /app/check_connection.py --ip <ip>
```

When every test says **OK**, change those rows to `active` and save.

## 4. Start everything

```powershell
docker compose up -d --build
```

Or run `.\manage-live-collector.ps1` and choose 1.

The database **already exists**. Its first-time setup scripts don't run again, so add the new parts once:

```powershell
docker compose exec db sh /docker-entrypoint-initdb.d/03-pipeline-extras.sh
```

This adds the weather table, the efficiency view, the change history, and Grafana's login. It is safe to run twice.

Then restart weather and Grafana so they connect to the new tables:

```powershell
docker compose restart weather grafana
```

## 5. Check that it's flowing

| Check | Expect |
| --- | --- |
| `docker compose ps` | db, collector, weather, grafana all `Up` (db and grafana `healthy`) |
| `docker compose logs --tail 30 collector` | `inventory_loaded … N active`. Within a minute: `device_info … model=T2000`. Then `queue_health pending=0` |
| `docker compose logs --tail 10 weather` | `Checked N readings, saved M new` |
| http://localhost:3000 → Home | Reporting now = number of active thermostats; outdoor temp shows |
| Home → open the **Inventory** row | each thermostat: status active, model T2000, last reading < 1 min ago |
| Unit Detail → pick a thermostat | room temp and setpoint lines growing every minute |

Then try a live change, like General Services would. Set one row to `pending` and save. Within 30 s the log shows `inventory_change … removed=…`, and Home → Recent inventory changes shows it. Set it back to `active`.

## 6. Leave it running 24/7

- **Windows Settings → Power → Sleep: Never** (screen-off is fine).
- **Docker Desktop → Settings → General → "Start Docker Desktop when you sign in"**: on.
- **Windows Update → Active hours** set so it doesn't reboot during collection. After a reboot, everything restarts by itself (`restart: unless-stopped`).

## If something's wrong

| Symptom | Fix |
| --- | --- |
| collector keeps restarting, log says `approval check failed` | `.env` must have `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST`. Read the rest of the message |
| `/bin/sh^M: bad interpreter` from db | Line-ending problem. Run `git checkout -- .` then `git pull` (`.gitattributes` fixes this for new checkouts) |
| Grafana panels say `relation "outdoor_temps" does not exist` | Step 4's `03-pipeline-extras.sh` wasn't run |
| Grafana says `password authentication failed for user "grafana_reader"` | Re-run `03-pipeline-extras.sh` (it resets that password from `.env`), then `docker compose restart grafana` |
| a thermostat shows `network_error` | Power, Wi-Fi, IP, or the firewall rule. `curl.exe http://<ip>/query/info` from the lab computer |
| port 3000 already in use | Set `GRAFANA_PORT=3001` in `.env` and use http://localhost:3001 |

**Roll back** to Ted's version: `git checkout Ted-collector`, then `docker compose up -d --build collector`. The extra tables and columns don't bother his code.

**Never** run `docker compose down -v`. It deletes the database.

## Mac dry run (before the lab)

This proves Grafana, weather, and the database setup work, without any thermostat.

1. Stop the dummy stack's Grafana, or use port 3001.
2. In `live_data`:
   - Copy `.env.example` to `.env`.
   - Set the four passwords, `ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST`, and `GRAFANA_PORT=3001`.
   - Copy `inventory/thermostats.example.xlsx` to `inventory/thermostats.xlsx`.
3. Run `docker compose up -d --build`.
4. Open http://localhost:3001 and sign in with admin and your `GRAFANA_ADMIN_PASSWORD`.
5. Expect:
   - Home loads. Outdoor temp appears within a minute. Fleet tiles show 0, since the example row is never polled.
   - Unit Detail loads with no thermostats.
6. Stop it with `docker compose stop`. Don't use `down -v`.
