# Approved inventory and known roster

| File | What it does |
| --- | --- |
| [devices.example.json](devices.example.json) | Starting configuration. It has no devices, disables real inventory approval and dynamic updates, and sets the polling, timeout, retry, and SQLite queue defaults. The address update section sets the feed URL, permitted IP ranges, freshness and retry limits, and event history limits. |
| This README | Explains the private runtime files and what to prepare on a new machine. |

From the project root, create `inventory/devices.json` from the example during first setup only. Keep an existing approved inventory when updating an installation.

- **`known-thermostats.json`** is the private roster for Known Thermostats. It keeps the unit ID, reported API name and MAC visible while a unit is offline. It can also show unresolved MAC entries with no unit ID. Maintain or transfer this private file separately.
- **`devices.json`** is the collector's polling inventory. Approval writes selected verified devices here after preview and explicit confirmation. The file also supplies collection settings. Startup separately requires the real polling setting in `.env`. With dynamic updates enabled, the updater checks the name at a MAC's candidate IP before adopting it.
- **`devices.json.backup.*`** are pre-approval inventory copies. **`verification-report.json`** can come from the standalone discovery tool. The current web UI stores its address snapshot and verification results in the Compose control volume.

Keep runtime inventory, roster, backups, and reports out of Git and Docker build contexts. See the [operator UI guide](../ui/README.md) and the [project setup](../README.md).
