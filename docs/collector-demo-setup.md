# Viewing the dashboards on the collector demo

The collector demo simulates 216 thermostats and collects a reading from each one every minute. Grafana in this repo connects to it as a second data source, **Collector Demo**, so the Home and Unit Detail dashboards show live readings.

## One-time setup

1. **Start the collector demo** (its own folder, outside this repo). From that folder:
   ```
   docker compose up -d --build --wait
   ```
   On a Mac, if the database fails to start with "Permission denied," run `chmod a+rx database/init/02-writer.sh` and start it again.

2. **Pick a password for Grafana's read-only login.** In `databases & schema/dummy_data/dummyDB-compose/.env`, add:
   ```
   DEMO_GRAFANA_DB_PASSWORD=choose_a_password
   COLLECTOR_DEMO_DB_PORT=5434
   ```
   Use the demo's `DEMO_DB_PORT` if you changed it.

3. **Prepare the demo database.** From this repo's root:
   ```
   bash scripts/setup-collector-demo-db.sh /path/to/thermostat-capstone-collector-demo
   ```
   This creates the `grafana_reader` login, the `outdoor_temps` table, and the `recovery_events` view in the demo database. It is safe to run again.

4. **Start or restart Grafana:**
   ```
   cd "databases & schema/dummy_data/dummyDB-compose"
   docker compose up -d
   ```

5. Open http://localhost:3000. **Home** and **Unit Detail** now read the Collector Demo. Unit Detail's **Data source** drop-down switches between the demo and the dummy database.

## Notes

- The outdoor temperature panels on Home still read the dummy database, where the weather service writes.
- If the demo isn't running, panels using Collector Demo show a connection error. The dummy data source keeps working.
- Fault testing: set `MOCK_FLEET_FAULTS=edge-cases` in the demo's `.env`, then run `docker compose up -d --force-recreate --wait mock-fleet collector` from the demo folder. Set it back to `none` the same way.
