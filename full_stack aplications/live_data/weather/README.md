# Weather ingestion

The separate `weather` Compose service polls the National Weather Service for station **KCOU** (Columbia Regional Airport). Grafana reads the resulting outdoor temperature history from the separate `weather` PostgreSQL database.

| File | What it does |
|---|---|
| [Dockerfile](Dockerfile) | Uses Python 3.12, installs the weather requirements, and runs the fetch script as the container command. |
| [fetch_outdoor_temp.py](fetch_outdoor_temp.py) | Requests recent station observations, skips records with missing temperatures, converts Celsius to Fahrenheit rounded to one decimal place, and inserts rows into `outdoor_temps`. Conflicting station/timestamp rows are skipped. Reads database connection settings and scheduling from the environment. Runs continuously by default or once with `--once`. |
| [requirements.txt](requirements.txt) | Declares Requests for HTTP and psycopg2-binary for PostgreSQL. |

The Compose service starts after `weather-reader`, which creates the table and grants read access. By default the service requests the last 24 hours of observations every 15 minutes, so observations can overlap between requests. The database key prevents duplicate observations from inflating counts.

From the project root, use `docker compose logs --tail 50 weather` to troubleshoot missing outdoor values. With the weather database configured and running, `docker compose run --rm --no-deps weather python fetch_outdoor_temp.py --once` fetches and writes observations once. This command contacts the weather API and writes to the weather database.
