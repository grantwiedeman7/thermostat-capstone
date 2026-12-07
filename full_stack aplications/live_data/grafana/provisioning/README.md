# Grafana provisioning

Compose mounts this directory read-only at `/etc/grafana/provisioning`. Grafana loads the checked-in providers and data source definitions during service startup.

| Directory | What it does |
|---|---|
| [dashboards/](dashboards/) | Registers the provider that loads the thermostat dashboard JSON. |
| [datasources/](datasources/) | Registers the thermostat and weather PostgreSQL connections. |

If the dashboard loads but panels cannot query, check the Grafana logs, reader initialization services, and data source settings. The credentials are supplied through Compose and should stay in the local environment configuration.
