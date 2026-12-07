# Dashboard definitions

| File | What it does |
|---|---|
| [unit-detail.json](unit-detail.json) | Grafana dashboard resource for **Thermostat Data**, dashboard name `unit-detail`. Defines layout, group and unit filters, time range, status thresholds, live summary cards, unit status, temperature and equipment activity charts, connection details, and raw readings. The SQL queries use both the thermostat and weather data source IDs from provisioning. |

Compose mounts this directory at `/var/lib/grafana/dashboards`. The file provider reloads definitions on its configured interval. Treat the JSON as the source for dashboard edits because the provider disables saving UI edits to the provisioned dashboard. After changing an export, validate the JSON syntax, then verify the filters, queries and exported reading selection in Grafana.
