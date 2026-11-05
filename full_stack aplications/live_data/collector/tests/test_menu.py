"""Offline checks for the menu's approved-device list and connection result."""

import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_connection
import start
from start import APPROVAL_VALUE, approved_active_devices, select_device


def inventory():
    return {
        "approved_for_polling": True,
        "devices": [
            {"thermostat_id": "T101", "inventory_name": "Tara 101",
             "building": "Tara", "unit": "101", "ip_address": "10.20.30.41",
             "url": "http://10.20.30.41/query/info", "active": True},
            {"thermostat_id": "T105", "inventory_name": "Tara 105",
             "building": "Tara", "unit": "105", "ip_address": "10.20.30.45",
             "url": "http://10.20.30.45/query/info", "active": True},
            {"thermostat_id": "T106", "building": "Tara", "unit": "106",
             "ip_address": "10.20.30.46",
             "url": "http://10.20.30.46/query/info", "active": False},
        ],
    }


ENVIRONMENT = {
    "ENABLE_REAL_POLLING": APPROVAL_VALUE,
    "PGHOST": "db", "PGDATABASE": "test", "PGUSER": "writer",
    "PGPASSWORD": "test-password",
}


class ApprovedDeviceMenuTests(unittest.TestCase):
    def test_list_contains_only_approved_active_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            path.write_text(json.dumps(inventory()), encoding="utf-8")
            devices = approved_active_devices(path, ENVIRONMENT)
        self.assertEqual([item["thermostat_id"] for item in devices], ["T101", "T105"])
        self.assertEqual(devices[0]["inventory_name"], "Tara 101")
        self.assertEqual(devices[1]["ip_address"], "10.20.30.45")

    def test_missing_unapproved_disabled_malformed_and_example_inventory_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            with self.assertRaises(ValueError):
                approved_active_devices(path, ENVIRONMENT)
            for data, environment in (
                ({**inventory(), "approved_for_polling": False}, ENVIRONMENT),
                (inventory(), {**ENVIRONMENT, "ENABLE_REAL_POLLING": "NO"}),
                ({**inventory(), "devices": [{**inventory()["devices"][0],
                  "thermostat_id": "EXAMPLE_T101"}]}, ENVIRONMENT),
                ({**inventory(), "devices": [{**inventory()["devices"][0],
                  "ip_address": "192.0.2.10",
                  "url": "http://192.0.2.10/query/info"}]}, ENVIRONMENT),
            ):
                with self.subTest(data=data["devices"][0]["thermostat_id"], environment=environment):
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        approved_active_devices(path, environment)
            path.write_text("{invalid json", encoding="utf-8")
            with self.assertRaises(ValueError):
                approved_active_devices(path, ENVIRONMENT)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                approved_active_devices(path, ENVIRONMENT)

    def test_selection_by_number_or_exact_id(self):
        devices = [{"thermostat_id": "T101"}, {"thermostat_id": "T105"}]
        self.assertEqual(select_device(devices, "2")["thermostat_id"], "T105")
        self.assertEqual(select_device(devices, "T101")["thermostat_id"], "T101")
        for selection in ("0", "3", "T106", ""):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                select_device(devices, selection)

    def test_list_and_select_modes_never_start_collection(self):
        devices = [{"thermostat_id": "T101"}, {"thermostat_id": "T105"}]
        with patch.object(start, "approved_active_devices", return_value=devices), \
                patch.object(start.os, "execv") as execv:
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(start.main(["--list"]), 0)
            self.assertEqual(json.loads(output.getvalue())["devices"], devices)
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(start.main(["--select", "2"]), 0)
            self.assertEqual(output.getvalue().strip(), "T105")
            execv.assert_not_called()

    def test_connection_check_uses_one_fetch_without_database_access(self):
        config = {
            "devices": [{"thermostat_id": "T101", "active": True,
                         "url": "http://10.20.30.41/query/info"}],
            "request_timeout_seconds": 4, "connect_timeout_seconds": 2,
        }
        result = ("Fixture T2000", {"spacetemp": 72}, {"absent_fields": []})
        with patch.object(check_connection, "validate_live_inventory", return_value=config), \
                patch.object(check_connection, "fetch_info", new_callable=AsyncMock, return_value=result) as fetch:
            asyncio.run(check_connection.check("T101"))
        fetch.assert_awaited_once()
        self.assertEqual(fetch.await_args.args[1:],
                         ("http://10.20.30.41/query/info", 4, 2))

    def test_connection_failure_categories(self):
        self.assertIn("network", check_connection.describe_failure("network_error"))
        self.assertIn("timed out", check_connection.describe_failure("timeout"))
        self.assertIn("HTTP 404", check_connection.describe_failure("http_404"))
        self.assertIn("invalid JSON", check_connection.describe_failure("parse_error"))
        self.assertIn("API error", check_connection.describe_failure("api_error"))


if __name__ == "__main__":
    unittest.main()
