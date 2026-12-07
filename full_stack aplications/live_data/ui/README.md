# Collector Center web app

Collector Center is the local operator interface. It reads the thermostat roster and collector state, checks device addresses and reported identities, and records the operator’s approval and start or pause requests. It serves HTTP on container port 8080; Compose publishes it on loopback only, defaulting to [port 8088](http://127.0.0.1:8088/).

| File or directory | What it does |
|---|---|
| [Dockerfile](Dockerfile) | Builds the Python 3.12 UI image with the collector’s Python dependencies and shared addressing, validation, and thermostat read helpers. Copies in templates and static assets, then starts the Flask app. Build from the project root using Compose. |
| [requirements.txt](requirements.txt) | Declares Flask 3.x for the UI. The Dockerfile also installs [the collector requirements](../collector/requirements.txt). |
| [app.py](app.py) | Defines Flask routes, joins the roster and observed address data for display, checks feed freshness, verifies reported API names, runs single-unit diagnostics, signs approval previews, and validates collection controls. It requires loopback host headers and a session CSRF token on POSTs, with an origin check when the browser sends one. |
| [logic.py](logic.py) | Contains JSON file helpers, approval filtering and identity conflict checks, validated atomic inventory replacement and backups, and persisted desired collector state. |
| [readings.py](readings.py) | Reports reading storage, calculates Central Time date bounds, checks worker and queue state, and verifies and deletes the selected PostgreSQL rows. |
| [test_readings.py](test_readings.py) | Tests date boundaries and queue handling. Its PostgreSQL test requires a disposable database named with the prefix `v3_delete_test`. |
| [test_ui.py](test_ui.py) | Uses temporary files, fake feed responses, and Flask’s test client to exercise routing, verification and approval, bulk inventory writes, allowlisted queries, and supervisor start/pause behavior. |
| [templates/](templates/) | Flask/Jinja HTML for the operator home and approval preview. |
| [static/](static/) | Browser CSS and JavaScript for the operator interface. |
| `__pycache__/app.cpython-314.pyc`, `__pycache__/logic.cpython-314.pyc`, `__pycache__/test_ui.cpython-314.pyc` | Existing tracked Python bytecode for the corresponding modules. Python regenerates it at runtime. These are generated cache files with no independent source or configuration. |

## Operator workflow and storage

1. **Readiness → Check Addresses** fetches Tom’s feed and saves its latest successful MAC-to-IP observations and check status. On a feed failure the UI retains the previous snapshot for display.
2. **Verify Thermostats** checks the roster against the saved current addresses and queries the responding thermostats with read-only `GET /query/info`. It compares reported names with expected names. The verification progress endpoint reports completed checks.
3. **Known Thermostats** stays populated from the private `inventory/known-thermostats.json` roster even while devices are offline. Selecting one row opens diagnostic GET queries and the editor for its reported API name. Editing an unconfirmed row can pair that MAC with a unit after you identify it. The editor checks for duplicate pairings and conflicts with the approved inventory.
4. Select verified units, review the signed approval preview, pause collection if applicable, type `APPROVE`, and confirm. Approval validates the proposed inventory and saves it to `inventory/devices.json`. This is the inventory the collector uses; simply editing the roster or running diagnostics does not approve a unit.
5. **Collection Controls** updates the desired state after validating the inventory and environment for a start. The collector supervisor reads that state and manages the polling process.

Compose mounts the private inventory directory at `/inventory`. A separate shared volume at `/control` holds the generated signing secret, desired and observed collector status, feed snapshot, and verification results. The UI also reads the published address status from PostgreSQL through the configured read-only database account. Keep private inventory, state, and report files outside Git.

## Run or inspect

From the project root, with the rest of the stack configured and running:

```powershell
docker compose up -d --build --no-deps ui
docker compose logs --tail 50 ui
```

To pick up template and asset edits on refresh, start UI with the additional `compose.dev.yaml` file. Rebuild when Python code changes. From the root, with collector and UI requirements installed, run `python -m unittest ui.test_ui` for the offline suite. Keep the live network and inventory out of tests.

## Delete Readings

Collection Controls displays saved reading count, dates, and readings-table and index storage. The signed confirmation preview includes reading, poll attempt, and affected status summary counts. Type `DELETE` to confirm. Collection stays paused afterward.

The deletion module uses supervisor and worker locks, blocks matching queued successful or failed poll events, and deletes PostgreSQL rows in one transaction through the maintenance role. See the [database setup](../database/README.md#delete-readings-in-collector-center).

The date and queue tests require Linux because locking uses `fcntl`. The optional PostgreSQL test requires an empty disposable database with a name beginning `v3_delete_test`, all project schemas and migrations, and maintenance role permissions. Configure its `PG*` variables and `READINGS_DELETE_PASSWORD` and run `python -m unittest ui.test_readings` from the project root inside Linux. This test inserts and deletes fixture data.
