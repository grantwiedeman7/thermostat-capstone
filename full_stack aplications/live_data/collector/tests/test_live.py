"""Offline checks for the live inventory gate and one local HTTP poll."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reliability import Spool, ingest_event, load_config, poll_slot, utc_now
from start import APPROVAL_VALUE, validate_live_inventory


def inventory(address="10.20.30.40", identity="T001", approved=True):
    return {
        "approved_for_polling": approved,
        "interval_seconds": 60,
        "devices": [{
            "thermostat_id": identity,
            "building": "Approved test building",
            "unit": "101",
            "url": f"http://{address}/query/info",
            "ip_address": address,
            "active": True,
        }],
    }


class LiveInventoryTests(unittest.TestCase):
    def test_missing_file_and_disabled_flag_block_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            with self.assertRaises(ValueError):
                validate_live_inventory(path, {"ENABLE_REAL_POLLING": APPROVAL_VALUE})
            path.write_text(json.dumps(inventory()), encoding="utf-8")
            with self.assertRaises(ValueError):
                validate_live_inventory(path, {"ENABLE_REAL_POLLING": "NO"})

    def test_example_and_unapproved_inventory_block_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            env = {"ENABLE_REAL_POLLING": APPROVAL_VALUE, "PGHOST": "db",
                   "PGDATABASE": "test", "PGUSER": "writer", "PGPASSWORD": "test-password"}
            for data in (inventory(approved=False),
                         inventory(address="192.0.2.10", identity="EXAMPLE_T001"),
                         inventory(address="127.0.0.1")):
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    validate_live_inventory(path, env)

    def test_approved_inventory_is_accepted_without_contacting_device(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            path.write_text(json.dumps(inventory()), encoding="utf-8")
            env = {"ENABLE_REAL_POLLING": APPROVAL_VALUE, "PGHOST": "db",
                   "PGDATABASE": "test", "PGUSER": "writer", "PGPASSWORD": "test-password"}
            config = validate_live_inventory(path, env)
            self.assertEqual(config["devices"][0]["thermostat_id"], "T001")


class LocalHttpCollectionTests(unittest.TestCase):
    def test_numeric_api_name_keeps_stable_id_through_database_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            data = inventory(identity="T603")
            data["devices"][0]["expected_api_name"] = "603 Tara"
            path.write_text(json.dumps(data), encoding="utf-8")
            config = load_config(path)
            spool = Spool(Path(directory) / "spool.sqlite3")
            try:
                async def collect():
                    transport = httpx.MockTransport(lambda request: httpx.Response(
                        200, json={"name": 603, "spacetemp": 73.0, "mode": 2}))
                    async with httpx.AsyncClient(transport=transport) as client:
                        return await poll_slot(client, asyncio.Semaphore(1), spool, config,
                                               config["devices"][0], utc_now())
                self.assertEqual(asyncio.run(collect()), "success")
                event = json.loads(spool.peek(10)[0][2])
                self.assertEqual(event["thermostat_id"], "T603")
                self.assertEqual(event["name"], "603")

                class Cursor:
                    def __init__(self):
                        self.calls = []

                    def execute(self, query, params):
                        self.calls.append((query, params))

                cursor = Cursor()
                ingest_event(cursor, event)
                reading = next(params for sql, params in cursor.calls if "INSERT INTO thermostat_readings" in sql)
                name_update = next(params for sql, params in cursor.calls if "UPDATE thermostats SET name=" in sql)
                self.assertEqual(reading[0], "T603")
                self.assertEqual(name_update[0], "603")
                self.assertEqual(name_update[2], "T603")
            finally:
                spool.close()

    def test_file_inventory_polls_local_fixture_and_queues_reading(self):
        payload = {"name": "Fixture T2000", "spacetemp": 72.5, "mode": 2,
                   "state": 0, "cooltemp": 74.0, "heattemp": 68.0}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/query/info":
                    self.send_error(404)
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "devices.json"
                data = inventory(address="127.0.0.1")
                data["devices"][0]["url"] = f"http://127.0.0.1:{server.server_port}/query/info"
                path.write_text(json.dumps(data), encoding="utf-8")
                config = load_config(path)
                spool = Spool(Path(directory) / "spool.sqlite3")
                try:
                    async def collect():
                        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                            return await poll_slot(client, asyncio.Semaphore(1), spool, config,
                                                   config["devices"][0], utc_now())

                    self.assertEqual(asyncio.run(collect()), "success")
                    rows = spool.peek(10)
                    self.assertEqual(len(rows), 1)
                    event = json.loads(rows[0][2])
                    self.assertEqual(event["thermostat_id"], "T001")
                    self.assertEqual(event["values"]["spacetemp"], 72.5)
                finally:
                    spool.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()

