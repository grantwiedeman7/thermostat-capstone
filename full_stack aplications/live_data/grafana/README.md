# Grafana dashboard

Grafana displays thermostat readings, recent collector status, and outdoor temperatures in the **Thermostat Data** dashboard. Compose publishes the service on loopback only, defaulting to [port 3004](http://127.0.0.1:3004/). It reads the thermostat and weather PostgreSQL databases through reader accounts. The operator UI and collector own polling and approvals.

| File or directory | What it does |
|---|---|
| [Dockerfile](Dockerfile) | Builds the customized Grafana 13.2.1 image, obtains the pinned ExcelJS 4.4.0 package, and injects versioned scripts into Grafana’s HTML. Grafana runs as its own non-root user. |
| [prepare-reader.sh](prepare-reader.sh) | Runs in the `live-reader` and `weather-reader` one-shot services. Creates or updates the reader role and grants table access in the selected database. On the weather path, it also creates the outdoor observations table if needed. |
| [thermostat-home.js](thermostat-home.js) | Redirects Grafana’s file-based home route to the actual provisioned dashboard, preserving the URL’s other components. |
| [thermostat-zoom.js](thermostat-zoom.js) | Adds zoom controls to applicable chart headers by invoking Grafana’s shared time range controls. |
| [thermostat-export.js](thermostat-export.js) | Uses Grafana’s authenticated PostgreSQL query API and ExcelJS to export raw readings for the selected unit or group and time range. It creates a readings sheet and a selection metadata sheet. |
| [thermostat-groups.js](thermostat-groups.js) | Adds dashboard filters, group and warning editors, browser-local settings, and the branded monitor header and gold panel outlines. Group and warning selections synchronize with dashboard URL variables used by the queries. |
| [dashboards/](dashboards/) | Contains the dashboard definition, including its layout, queries, variables and thresholds. |
| [provisioning/](provisioning/) | Contains Grafana’s dashboard provider and PostgreSQL data source definitions. |

From the project root, use `docker compose logs --tail 50 grafana` to check provisioning errors. With Grafana dependencies already running, use `docker compose up -d --build --no-deps grafana` to rebuild this service after changes to its image. A fresh build needs access to the image registry and the npm registry for ExcelJS. The two styling scripts are also mounted from the project by Compose. If the browser keeps showing old assets, refresh with Ctrl+F5. For image changes, check the script cache versions in the Dockerfile.

The `grafana_data` volume stores Grafana’s users and settings across ordinary container recreation. Browser-local saved groups or warnings belong to that browser and do not transfer with this volume. See [the database guide](../database/) for what the PostgreSQL tables measure.
