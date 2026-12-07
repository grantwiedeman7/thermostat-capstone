# PostgreSQL data sources

| File | What it does |
|---|---|
| [postgres.yaml](postgres.yaml) | Provisions **Live Thermostats** with UID `thermostat-live` on the Compose `db` host, and **Weather** with UID `weather-postgres` on `weather-db`. Both connect on internal port 5432 as `grafana_reader`. The definitions load the database name and passwords from the environment and disable UI edits. |

The dashboard queries refer to the UIDs, so changing a UID requires updating those references. Run the reader initialization services when setting up a fresh database. Use the [Grafana overview](../../) for verification and the [database guide](../../../database/) for table details.
