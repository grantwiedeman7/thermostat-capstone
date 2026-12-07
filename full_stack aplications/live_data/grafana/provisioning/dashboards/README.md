# Dashboard provider

| File | What it does |
|---|---|
| [dashboard.yaml](dashboard.yaml) | Registers the **Unit Detail** file provider. It reads JSON from `/var/lib/grafana/dashboards`, checks for changes every 30 seconds, and disables saving UI edits to the provisioned dashboard. |

The source dashboard definition is in [the dashboard directory](../../dashboards/). For initialization or reload errors, use `docker compose logs grafana` from the project root.
