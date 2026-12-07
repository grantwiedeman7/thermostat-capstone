# Collector tests

These tests cover approval, device selection, read-only API checks, address changes, and queue replay. Most use local or simulated devices. The optional PostgreSQL checks and the outage scenario belong in a disposable test environment.

## Files

| File | Purpose |
| --- | --- |
| [test_live.py](test_live.py) | Checks startup approval guards, numeric API names, and whether a local HTTP thermostat fixture produces a queued observation. |
| [test_menu.py](test_menu.py) | Checks the approved-device list, selection by unit ID or displayed number, and error handling for the one-device connection check. Verifies that listing and selection do not launch polling. |
| [test_verify_candidates.py](test_verify_candidates.py) | Checks discovery reports using mocked responses, including shared access point names, nonresponses, unit names outside the accepted format, duplicate or conflicting identities, and new IPs for an existing MAC. |
| [test_addresses.py](test_addresses.py) | Exercises feed validation, name matching, address changes and retries, missing devices, freshness, replay, and queue limits. Optional PostgreSQL integration cases verify outage replay, event and reading deduplication, and atomic address swaps. |
| [fixture_scenario.py](fixture_scenario.py) | Standalone Docker scenario that serves a synthetic feed and thermostat, tests a failed address change and recovery, and uses host marker files under `/tmp` to coordinate a disposable PostgreSQL outage. It checks that the queue drains after recovery and that scheduled slots remain unique. This scenario is not discovered by `unittest`. |

## Run the standard tests

From the project root, install the collector requirements in your Python environment and run:

```powershell
python -m pip install -r collector/requirements.txt
python -m unittest discover -s collector/tests -p 'test_*.py'
```

The PostgreSQL cases in `test_addresses.py` are skipped unless `RUN_ADDRESS_INTEGRATION=1` is set. Run those cases only with the `PG*` connection variables pointed at a disposable PostgreSQL database initialized with the project schema and migrations. The tests create fixture inventory and address records and write readings. The standalone outage scenario also needs a test harness that stops and restores that database and supplies its marker files.
