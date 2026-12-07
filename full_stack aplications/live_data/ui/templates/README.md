# Collector Center templates

The Flask server renders these Jinja templates. It supplies state, status and request tokens to the HTML; layout and interactions are defined in [the static assets](../static/).

| File | What it does |
|---|---|
| [index.html](index.html) | Renders the MUFO header, readiness and verification tiles, thermostat roster, individual unit query and name editor, approval selections, collection controls, and link to Grafana. Includes the CSRF token in state-changing forms and uses `url_for` when linking to Flask routes and static assets. |
| [approval.html](approval.html) | Shows the reviewed units, addresses, MACs, and proposed actions. Submits the signed preview token and CSRF token with the explicit `APPROVE` confirmation. Shows save errors and offers a return to the operator view. |
| [delete_readings.html](delete_readings.html) | Shows reading, poll attempt, and affected status summary counts and the selected date range. Submits the signed preview with `DELETE` confirmation, or returns to the selected dates on cancellation. |

From the project root, `docker compose -f compose.yaml -f compose.dev.yaml up -d --no-deps ui` mounts these templates read-only into the UI container and enables template reload. Refresh the browser after editing. Run `python -m unittest ui.test_ui` with the project dependencies installed for fixture checks of both routes.
