# Run the dummy database on your computer

This guide starts a PostgreSQL database containing **simulated** readings from five fictional thermostats: `100 Tara` through `104 Tara`. Each has 2,016 readings taken at five-minute intervals over seven days, for **10,080 readings total**. The database is a fixed snapshot; it does not contact real thermostats or collect new readings.

## 1. Get the files and start Docker

Install Docker Desktop and start it. Wait until Docker Desktop says its engine is running. DBeaver is optional but useful for browsing the tables.

Clone the repository if you do not already have it:

```powershell
git clone https://github.com/grantwiedeman7/thermostat-capstone.git
```

The repository contains these files:

```text
thermostat-capstone/
└── databases & schema/
    ├── schema.sql
    └── dummy_data/
        ├── run-dummyDB-instructions.md
        └── dummyDB-compose/
            ├── compose.yaml
            ├── .env.example
            ├── .gitignore
            └── init/01-seed.sql
```

The Compose file reads the schema from `databases & schema/schema.sql` and the simulated rows from `databases & schema/dummy_data/dummyDB-compose/init/01-seed.sql`. Check that those files and `compose.yaml` are present before continuing.

## 2. Set your local database password

Open PowerShell in `thermostat-capstone/databases & schema/dummy_data/dummyDB-compose`, the folder containing `compose.yaml`. Create your own `.env` file:

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace `replace_with_a_local_password` with a password you choose, then save the file. Keep `.env` on your computer; the Compose folder's `.gitignore` excludes it. The example settings are:

```text
DUMMY_DB_NAME=thermostat_capstone_dummy
DUMMY_DB_USER=capstone_dummy
DUMMY_DB_PASSWORD=replace_with_a_local_password
DUMMY_DB_PORT=5433
```

Keep the database name and user as shown for the commands below. Port `5433` lets this database run alongside another PostgreSQL server using port `5432`. If port `5433` is occupied, change `DUMMY_DB_PORT` to another free port and use that port in DBeaver. If `.env` already exists, edit or use its current values instead of replacing it.

## 3. Start PostgreSQL

From the folder containing `compose.yaml`, run:

```powershell
docker compose up -d --wait
```

Docker downloads the `postgres:18` image if necessary. On a new database volume, PostgreSQL runs `databases & schema/schema.sql` to create the two tables and then imports `init/01-seed.sql`. This can take a little time. The `--wait` option returns when the database health check passes. To check later, run:

```powershell
docker compose ps
```

The `db` service should show as running and healthy. The database is available to programs on your computer at `127.0.0.1:5433` with the example settings. Inside this Compose project, a future Grafana service can use `db:5432`.

## 4. Connect with DBeaver

In DBeaver, choose **New Database Connection**, select **PostgreSQL**, and enter:

| Field | Value with the example settings |
| --- | --- |
| Host | `127.0.0.1` |
| Port | `5433` |
| Database | `thermostat_capstone_dummy` |
| Username | `capstone_dummy` |
| Password | Your `DUMMY_DB_PASSWORD` value in the local `.env` file |

Use your own `.env` values if you changed the port, database name, or user. Click **Test Connection**. DBeaver may ask to download its PostgreSQL driver; allow that download, then test again and click **Finish**.

In DBeaver's connection tree, expand the database, then **Schemas → public → Tables**. You should see `thermostats` (the five devices) and `thermostat_readings` (their time-stamped readings). Right-click a table and choose **View Data** to browse it.

To confirm the counts, open a SQL editor for this connection and run:

```sql
SELECT COUNT(*) AS thermostats FROM thermostats;
SELECT COUNT(*) AS readings FROM thermostat_readings;
SELECT thermostat_id, COUNT(*) AS readings
FROM thermostat_readings
GROUP BY thermostat_id
ORDER BY thermostat_id;
```

Expect **5** thermostats, **10,080** readings, and **2,016** readings for each ID from `T100` to `T104`.

## 5. Stop, restart, or rebuild

Run these commands from the folder containing `compose.yaml`:

```powershell
docker compose down           # stop and remove the container; keep the database volume
docker compose up -d --wait   # start again with the saved data
```

Compose stores the database in its named `dummy_pgdata` volume. Stopping or restarting does not reload the schema or seed when that volume already contains a database.

To **reset** this dummy database to the original simulated snapshot:

```powershell
docker compose down -v
docker compose up -d --wait
```

`down -v` **permanently deletes the data in this Compose database's volume**, including any changes you made to its rows. The next `up` creates a fresh volume, runs the schema, and imports the five devices and 10,080 readings again. The schema includes `DROP TABLE` statements, so do not run it against a database whose data you need to preserve.

## If something does not work

| Symptom | What to check |
| --- | --- |
| Docker command cannot connect to the daemon | Start Docker Desktop and wait for its engine to finish starting. Then retry `docker compose up -d --wait`. |
| Port `5433` is already allocated | Choose an unused `DUMMY_DB_PORT` in `.env`, start Compose again, and enter that same port in DBeaver. |
| Compose reports that the schema or seed file cannot be mounted | Confirm `schema.sql` is two folders above `dummyDB-compose` and that `init/01-seed.sql` is inside it, as shown in step 1. |
| Compose says `DUMMY_DB_PASSWORD` is missing | Create `.env` beside `compose.yaml` and set `DUMMY_DB_PASSWORD` to a nonempty value. |
| DBeaver cannot connect | Check `docker compose ps` for a healthy `db` service, then compare DBeaver's host, port, database, username, and password with `.env`. |
| DBeaver asks for a driver | Allow the PostgreSQL driver download and repeat **Test Connection**. |
| You changed the password in `.env`, but the old password still applies | The password is set when a new database volume is initialized. Restore the original password in `.env`, or reset the disposable database with `docker compose down -v` and start again. |

The repository's legacy CSV and Grafana dashboard use an older data layout and are not part of this Compose setup.
