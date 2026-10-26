"""Offline checks for the Excel inventory, hot reload, and inventory sync.

The database test runs only when TEST_DATABASE_URL points at a disposable
PostgreSQL database (it creates and drops its own tables).
"""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

import httpx
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reliability
from inventory import InventoryError, find_inventory, read_inventory
from reliability import Poller, Spool, inventory_watch_loop
import start

HEADERS = ["thermostat_id", "building", "room", "status", "ip_address", "notes", "Client MAC Address"]


def write_sheet(path, rows, headers=HEADERS):
    book = Workbook()
    sheet = book.active
    sheet.title = "Thermostats"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    book.save(path)


class ExcelRowRules(unittest.TestCase):
    def test_statuses_bad_rows_and_untracked_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "thermostats.xlsx"
            write_sheet(path, [
                ["TARA-1308", "Tara", 1308, "active", "10.44.0.11", "", "00:23:a7:aa:bb:01"],
                ["TARA-1309", "Tara", "1309", "Pending", "10.44.0.12"],
                ["TARA-1200", "Tara", "1200", "retired", "10.44.0.13"],
                ["TARA-1310", "Tara", "1310", "active", "10.44.0.11"],      # IP already used
                ["TARA-1308", "Tara", "1308", "pending", "10.44.0.20"],     # duplicate ID
                ["TARA 1311", "Tara", "1311", "active", "10.44.0.21"],      # space in ID
                ["TARA-1312", "Tara", "1312", "on", "10.44.0.22"],          # unknown status
                ["TARA-1313", "Tara", "1313", "active", "10.44.0"],         # bad IP
                ["TARA-1314", "Tara", "1314", "active", "192.0.2.10"],      # documentation IP
                ["TARA-1315", "Tara", "", "active", "10.44.0.23"],          # no room
                ["TARA-1316", "Tara", "1316", "active", ""],                # active needs IP
                ["EXAMPLE-1", "Tara", "1", "active", "10.44.0.24"],         # sample row, ignored
                ["", "", "", "", "10.44.0.99", "", "3c:22:fb:00:00:09"],   # IT row, untracked
                [None] * 7,                                                 # blank
            ])
            config, problems = read_inventory(path)
        by_id = {d["thermostat_id"]: d for d in config["devices"]}
        self.assertEqual(sorted(by_id), ["TARA-1200", "TARA-1308", "TARA-1309"])
        self.assertEqual(by_id["TARA-1308"]["unit"], "1308")  # not 1308.0
        self.assertEqual(by_id["TARA-1308"]["url"], "http://10.44.0.11/query/info")
        self.assertEqual(by_id["TARA-1308"]["mac_address"], "00:23:a7:aa:bb:01")
        self.assertTrue(by_id["TARA-1308"]["active"])
        self.assertFalse(by_id["TARA-1309"]["active"])
        self.assertEqual(by_id["TARA-1309"]["status"], "pending")
        self.assertIsNone(by_id["TARA-1200"]["ip_address"])  # retired rows release their IP
        self.assertEqual(config["counts"], {"active": 1, "pending": 1, "retired": 1,
                                            "untracked": 2, "skipped": 8})
        self.assertEqual(len(problems), 8)
        self.assertTrue(any("already used by TARA-1308" in p for p in problems))
        self.assertTrue(all(p.startswith("row ") for p in problems))

    def test_it_export_headers_are_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "thermostats.xlsx"
            write_sheet(path, [["T1", "Tara", "101", "active", "10.1.1.1"]],
                        headers=["Thermostat ID", "Building", "Unit", "Status", "IPv4 Address"])
            config, problems = read_inventory(path)
        self.assertEqual(problems, [])
        self.assertEqual(config["devices"][0]["ip_address"], "10.1.1.1")

    def test_unusable_files_raise_so_the_last_good_list_is_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "thermostats.xlsx"
            path.write_bytes(b"PK\x03\x04 half-saved file")
            with self.assertRaises(InventoryError):
                read_inventory(path)
            write_sheet(path, [["T1", "Tara", "101", "active"]], headers=["thermostat_id", "building", "room", "status"])
            with self.assertRaisesRegex(InventoryError, "ip_address"):
                read_inventory(path)

    def test_excel_wins_over_json_and_gate_still_applies(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "devices.json").write_text("{}", encoding="utf-8")
            self.assertEqual(find_inventory(folder).name, "devices.json")
            write_sheet(folder / "thermostats.xlsx", [["T1", "Tara", "101", "active", "10.1.1.1"]])
            self.assertEqual(find_inventory(folder).name, "thermostats.xlsx")
            env = {"ENABLE_REAL_POLLING": start.APPROVAL_VALUE, "PGHOST": "db", "PGDATABASE": "d",
                   "PGUSER": "u", "PGPASSWORD": "p"}
            self.assertEqual(len(start.validate_live_inventory(folder / "thermostats.xlsx", env)["devices"]), 1)
            with self.assertRaises(ValueError):
                start.validate_live_inventory(folder / "thermostats.xlsx", {**env, "ENABLE_REAL_POLLING": "NO"})
            report = start.inventory_report(folder / "thermostats.xlsx", env)
            self.assertIn("ACTIVE (1)", report)
            self.assertIn("No problems found.", report)


class FakeThermostats:
    """Local HTTP server answering like a Venstar T2000 on any path."""
    def __init__(self):
        self.hits = []
        hits = self.hits

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                body = ({"api_ver": 7, "type": "residential", "model": "T2000", "firmware": "5.65"}
                        if self.path == "/" else
                        {"name": "Fixture", "spacetemp": 72.5, "heattemp": 68, "cooltemp": 74, "mode": 2, "state": 0})
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class HotReload(unittest.TestCase):
    def test_reload_adds_removes_and_keeps_last_good(self):
        fake = FakeThermostats()
        try:
            with tempfile.TemporaryDirectory() as directory:
                folder = Path(directory)
                sheet = folder / "thermostats.xlsx"
                url = lambda: f"http://127.0.0.1:{fake.port}/query/info"
                write_sheet(sheet, [["T1", "Tara", "101", "active", "127.0.0.1"]])
                config, _ = read_inventory(sheet, allow_local=True)
                config["devices"][0]["url"] = url()
                config["interval_seconds"] = 1.0
                spool = Spool(folder / "spool.sqlite3")
                logs = []

                async def scenario():
                    stop = asyncio.Event()
                    async with httpx.AsyncClient(trust_env=False) as client:
                        poller = Poller(client, asyncio.Semaphore(4), spool, config, stop,
                                        time.monotonic(), time.time(), False)
                        poller.start()
                        self.assertEqual(sorted(poller.tasks), ["T1"])

                        # Reload: T1 pending, T2 active. read_inventory is patched so the
                        # local test address is allowed and the URL points at the fixture port.
                        def fake_read(path):
                            c, p = read_inventory(path, allow_local=True)
                            for d in c["devices"]:
                                if d.get("url"):
                                    d["url"] = url()
                            return c, p
                        original = reliability.__dict__.get("read_inventory")
                        import inventory as inv
                        saved = inv.read_inventory
                        inv.read_inventory = fake_read
                        try:
                            watcher = asyncio.create_task(inventory_watch_loop(folder, config, poller, stop, 0.05))
                            await asyncio.sleep(0.2)
                            write_sheet(sheet, [["T1", "Tara", "101", "pending", "127.0.0.1"],
                                                ["T2", "Tara", "102", "active", "127.0.0.2"]])
                            await asyncio.sleep(0.4)
                            self.assertEqual(sorted(poller.tasks), ["T2"])
                            self.assertTrue(config.get("sync_now"))
                            # A broken save keeps the last good list.
                            sheet.write_bytes(b"not a workbook")
                            await asyncio.sleep(0.3)
                            self.assertEqual(sorted(poller.tasks), ["T2"])
                            await asyncio.sleep(1.3)
                        finally:
                            inv.read_inventory = saved
                        stop.set()
                        await poller.shutdown(3)
                        await watcher

                with self.assertLogs("thermostat_collector", "INFO") as captured:
                    asyncio.run(scenario())
                text = "\n".join(captured.output)
                self.assertIn("inventory_change added=T2 removed=T1", text)
                self.assertIn("inventory_reload_failed", text)
                polled_ids = {json.loads(r[2])["thermostat_id"] for r in spool.peek(100)}
                self.assertIn("T2", polled_ids)
                spool.close()
        finally:
            fake.close()


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "set TEST_DATABASE_URL to a disposable database")
class InventorySyncDatabase(unittest.TestCase):
    def test_sync_moves_ips_marks_removed_and_fills_model(self):
        import psycopg
        here = Path(__file__).resolve().parents[2] / "database"
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as conn:
            conn.execute((here / "schema.sql").read_text())
            conn.execute((here / "migration.sql").read_text())
            conn.execute("ALTER TABLE thermostats ADD COLUMN IF NOT EXISTS status text, "
                         "ADD COLUMN IF NOT EXISTS mac_address text")
            devices = lambda *rows: [{"thermostat_id": i, "building": "Tara", "unit": u, "ip_address": ip,
                                      "active": s == "active", "status": s, "mac_address": None,
                                      "inventory_name": f"Tara {u}"} for i, u, ip, s in rows]
            with conn.cursor() as cur:
                reliability.sync_inventory(cur, devices(("OLD", "101", "10.0.0.5", "active"),
                                                        ("X", "102", "10.0.0.6", "active")))
                # OLD is replaced: retired (no IP); NEW takes its IP; X disappears from the sheet.
                reliability.DEVICE_INFO["NEW"] = {"model": "T2000", "firmware": "5.65", "api_ver": 7,
                                                  "device_type": "residential", "_url": "x"}
                reliability.sync_inventory(cur, devices(("OLD", "101", None, "retired"),
                                                        ("NEW", "101", "10.0.0.5", "active")))
                rows = {r[0]: r[1:] for r in conn.execute(
                    "SELECT thermostat_id, host(ip_address), active, status, model FROM thermostats")}
            self.assertEqual(rows["OLD"], (None, False, "retired", None))
            self.assertEqual(rows["NEW"], ("10.0.0.5", True, "active", "T2000"))
            self.assertEqual(rows["X"], ("10.0.0.6", False, "removed", None))
            reliability.DEVICE_INFO.clear()


if __name__ == "__main__":
    unittest.main()
