"""Independent per-device polling and durable, idempotent PostgreSQL replay."""
import argparse
import asyncio
from datetime import datetime, timezone
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import random
import signal
import sqlite3
import signal
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

LOG = logging.getLogger("thermostat_collector")
PARSER_VERSION = "info-2"
MAX_BODY = 16384
FIELDS = ("spacetemp", "heattemp", "cooltemp", "mode", "state", "activestage",
          "fan", "fanstate", "away", "schedule", "schedulepart", "tempunits",
          "hum_setpoint", "dehum_setpoint", "cooltempmin", "cooltempmax",
          "heattempmin", "heattempmax", "setpointdelta", "availablemodes")
DECIMALS = frozenset(("spacetemp", "heattemp", "cooltemp", "cooltempmin",
                      "cooltempmax", "heattempmin", "heattempmax", "setpointdelta"))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def load_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    devices = config.get("devices")
    if not isinstance(devices, list) or not devices:
        raise ValueError("devices must be a nonempty list")
    ids, urls, ips = set(), set(), set()
    for d in devices:
        if not isinstance(d, dict):
            raise ValueError("device must be an object")
        for key in ("thermostat_id", "building", "url"):
            if not isinstance(d.get(key), str) or not d[key].strip():
                raise ValueError(f"device needs {key}")
        if not isinstance(d.get("active", True), bool):
            raise ValueError("active must be boolean")
        if d.get("unit") is not None and not isinstance(d["unit"], str):
            raise ValueError("unit must be text or null")
        u = urlsplit(d["url"])
        if (u.scheme not in ("http", "https") or not u.hostname or
                u.path != "/query/info" or u.query or u.fragment or
                u.username or u.password):
            raise ValueError(f"invalid approved URL for {d['thermostat_id']}")
        if d["thermostat_id"] in ids or d["url"] in urls:
            raise ValueError("duplicate thermostat ID or endpoint")
        ids.add(d["thermostat_id"])
        urls.add(d["url"])
        ip = d.get("ip_address")
        if ip is not None:
            ipaddress.ip_address(ip)
            if ip in ips:
                raise ValueError("duplicate inventory IP")
            ips.add(ip)
    limits = {
        "interval_seconds": (60, 1, 3600),
        "max_workers": (24, 1, 216),
        "request_timeout_seconds": (4, 0.1, 60),
        "connect_timeout_seconds": (2, 0.1, 30),
        "retry_delay_seconds": (0.25, 0, 10),
        "spool_max_rows": (1200000, 1, 10000000),
        "spool_max_bytes": (2147483648, 1024, 100000000000),
        "quarantine_max_rows": (1000, 1, 100000),
        "quarantine_max_bytes": (16777216, 1024, 1000000000),
        "replay_batch_size": (100, 1, 1000),
        "replay_interval_seconds": (1, 0.1, 60),
    }
    for key, (default, low, high) in limits.items():
        v = config.get(key, default)
        if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
            raise ValueError(f"{key} must be in [{low}, {high}]")
        config[key] = int(v) if key.endswith(("_rows", "_bytes")) or key in ("max_workers", "replay_batch_size") else float(v)
    if config["connect_timeout_seconds"] > config["request_timeout_seconds"]:
        raise ValueError("connect timeout exceeds total request timeout")
    from addresses import settings
    settings(config)
    return config


def parse_info(body):
    if not isinstance(body, dict):
        raise ValueError("JSON root must be an object")
    if "error" in body or "errors" in body or body.get("success") is False:
        raise ValueError("API error response")
    name = body.get("name")
    if type(name) is int:
        name = str(name)
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        raise ValueError("invalid API name")
    if body.get("spacetemp") is None:
        raise ValueError("missing required spacetemp")
    values = {}
    for field in FIELDS:
        v = body.get(field)
        if v is not None:
            if field in DECIMALS:
                if type(v) not in (int, float) or not math.isfinite(v):
                    raise ValueError(f"invalid numeric {field}")
            elif type(v) is not int or not -2147483648 <= v <= 2147483647:
                raise ValueError(f"invalid integer {field}")
        values[field] = v
    return name, values, {
        "absent_fields": [f for f in FIELDS if f not in body],
        "null_fields": [f for f in FIELDS if f in body and body[f] is None],
        "unknown_fields": sorted(set(body) - set(FIELDS) - {"name"})[:32],
    }


class PollError(Exception):
    def __init__(self, outcome, retryable=False):
        super().__init__(outcome)
        self.outcome = outcome
        self.retryable = retryable


async def fetch_info(client, url, total, connect):
    try:
        async with asyncio.timeout(total):
            async with client.stream("GET", url, timeout=httpx.Timeout(connect=connect, read=total, write=total, pool=total)) as response:
                if response.status_code != 200:
                    raise PollError(f"http_{response.status_code}", response.status_code in (408, 429, 500, 502, 503, 504))
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > MAX_BODY:
                        raise PollError("response_too_large")
        try:
            decoded = json.loads(chunks)
            if isinstance(decoded, dict) and ("error" in decoded or "errors" in decoded or decoded.get("success") is False):
                raise PollError("api_error")
            return parse_info(decoded)
        except PollError:
            raise
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise PollError("parse_error") from exc
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise PollError("timeout", True) from exc
    except (httpx.NetworkError, httpx.RemoteProtocolError) as exc:
        raise PollError("network_error", True) from exc
    except httpx.TooManyRedirects as exc:
        raise PollError("redirect_error") from exc
    except httpx.HTTPError as exc:
        raise PollError("http_error") from exc


class Spool:
    """SQLite WAL queue; FULL sync before an event is acknowledged in memory."""
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock_file = open(str(path) + ".lock", "a+b")
        self.lock_file.seek(0)
        self.lock_file.write(b"0")
        self.lock_file.flush()
        self.lock_file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.lock_file.close()
            raise RuntimeError("another collector owns this spool") from exc
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=5)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY, thermostat_id TEXT NOT NULL, recorded_at TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(thermostat_id, recorded_at))")
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(pending)")}
        for name, definition in (("event_id", "TEXT"), ("payload_bytes", "INTEGER"), ("blocked", "INTEGER NOT NULL DEFAULT 0")):
            if name not in cols:
                self.db.execute(f"ALTER TABLE pending ADD COLUMN {name} {definition}")
        self.db.execute("UPDATE pending SET event_id = 'legacy-' || id WHERE event_id IS NULL")
        self.db.execute("UPDATE pending SET payload_bytes = length(CAST(payload AS BLOB)) WHERE payload_bytes IS NULL")
        for row_id, raw in self.db.execute("SELECT id,payload FROM pending WHERE event_id LIKE 'legacy-%'").fetchall():
            try:
                old = json.loads(raw)
                if "event_id" in old:
                    continue
                converted = {"event_id": str(uuid4()), "thermostat_id": old["thermostat_id"],
                             "scheduled_at": old["recorded_at"], "observed_at": old["recorded_at"],
                             "outcome": "success", "name": old["name"], "values": old["values"],
                             "attempts": [], "parser_version": "legacy-1"}
                new_raw = json.dumps(converted, separators=(",", ":"))
                self.db.execute("UPDATE pending SET payload=?,event_id=?,payload_bytes=? WHERE id=?",
                                (new_raw, converted["event_id"], len(new_raw.encode("utf-8")), row_id))
            except (ValueError, KeyError, TypeError):
                pass
        self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS pending_event_id ON pending(event_id)")
        self.db.execute("CREATE TABLE IF NOT EXISTS quarantine (id INTEGER PRIMARY KEY, event_id TEXT UNIQUE, reason TEXT NOT NULL, parser_version TEXT NOT NULL, payload TEXT NOT NULL, payload_bytes INTEGER NOT NULL, created_at TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS counters (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        self.db.commit()

    def stats(self):
        with self.lock:
            n, b, oldest = self.db.execute("SELECT count(*), coalesce(sum(payload_bytes),0), min(recorded_at) FROM pending").fetchone()
            dropped = self.db.execute("SELECT coalesce(value,0) FROM counters WHERE key='dropped'").fetchone()
            q = self.db.execute("SELECT count(*), coalesce(sum(payload_bytes),0) FROM quarantine").fetchone()
            return {"pending": n, "bytes": b, "oldest": oldest, "dropped": dropped[0] if dropped else 0, "quarantine": q[0], "quarantine_bytes": q[1]}

    def enqueue(self, event, max_rows, max_bytes):
        raw = json.dumps(event, separators=(",", ":"), allow_nan=False)
        size = len(raw.encode("utf-8"))
        with self.lock, self.db:
            n, b = self.db.execute("SELECT count(*), coalesce(sum(payload_bytes),0) FROM pending").fetchone()
            if n >= max_rows or b + size > max_bytes:
                self.db.execute("INSERT INTO counters VALUES('dropped',1) ON CONFLICT(key) DO UPDATE SET value=value+1")
                return False
            self.db.execute("INSERT OR IGNORE INTO pending(thermostat_id,recorded_at,payload,event_id,payload_bytes) VALUES(?,?,?,?,?)",
                            (event["thermostat_id"], event["observed_at"], raw, event["event_id"], size))
            return True

    def peek(self, limit):
        with self.lock:
            return self.db.execute("SELECT id,event_id,payload FROM pending WHERE blocked=0 ORDER BY id LIMIT ?", (limit,)).fetchall()

    def remove(self, row_id):
        with self.lock, self.db:
            self.db.execute("DELETE FROM pending WHERE id=?", (row_id,))

    def quarantine(self, row_id, event_id, raw, reason, max_rows, max_bytes):
        size = len(raw.encode("utf-8"))
        with self.lock, self.db:
            n, b = self.db.execute("SELECT count(*),coalesce(sum(payload_bytes),0) FROM quarantine").fetchone()
            if n >= max_rows or b + size > max_bytes:
                self.db.execute("UPDATE pending SET blocked=1 WHERE id=?", (row_id,))
                LOG.error("quarantine_full blocked_pending_id=%s", row_id)
                return
            self.db.execute("INSERT OR IGNORE INTO quarantine(event_id,reason,parser_version,payload,payload_bytes,created_at) VALUES(?,?,?,?,?,?)",
                            (event_id, reason[:256], PARSER_VERSION, raw, size, utc_now()))
            self.db.execute("DELETE FROM pending WHERE id=?", (row_id,))

    def close(self):
        with self.lock:
            self.db.close()
            if os.name == "nt":
                import msvcrt
                self.lock_file.seek(0)
                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_UN)
            self.lock_file.close()


def validate_event(e):
    if not isinstance(e, dict) or not isinstance(e.get("event_id"), str):
        raise ValueError("invalid event ID")
    for f in ("thermostat_id", "scheduled_at", "observed_at", "outcome"):
        if not isinstance(e.get(f), str) or not e[f]:
            raise ValueError(f"missing {f}")
    for f in ("scheduled_at", "observed_at"):
        if datetime.fromisoformat(e[f]).tzinfo is None:
            raise ValueError(f"naive {f}")
    if e["outcome"] not in ("success", "timeout", "network_error", "parse_error",
                             "api_error", "response_too_large", "redirect_error",
                             "http_error", "skipped") and not e["outcome"].startswith("http_"):
        raise ValueError("unknown outcome")
    attempts = e.get("attempts", [])
    if not isinstance(attempts, list) or len(attempts) > 2:
        raise ValueError("invalid attempts")
    for a in attempts:
        if not isinstance(a, dict):
            raise ValueError("invalid attempt")
        for f in ("attempt_id", "attempted_at", "completed_at", "outcome"):
            if not isinstance(a.get(f), str) or not a[f]:
                raise ValueError(f"missing attempt {f}")
        for f in ("attempted_at", "completed_at"):
            if datetime.fromisoformat(a[f]).tzinfo is None:
                raise ValueError(f"naive attempt {f}")
        if type(a.get("latency_ms")) is not int or not 0 <= a["latency_ms"] <= 2147483647:
            raise ValueError("invalid latency")
        if a.get("error") is not None and not isinstance(a["error"], str):
            raise ValueError("invalid attempt error")
    if e["outcome"] == "success":
        if not isinstance(e.get("values"), dict):
            raise ValueError("invalid values")
        name, values, _ = parse_info({"name": e.get("name"), **e["values"]})
        return name, values
    return None, None


def ingest_event(cursor, e):
    name, values = validate_event(e)
    for a in e.get("attempts", []):
        cursor.execute("""INSERT INTO collector_poll_attempts
            (attempt_id,thermostat_id,scheduled_at,attempted_at,completed_at,outcome,latency_ms,error_text)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (attempt_id) DO NOTHING""",
            (a["attempt_id"], e["thermostat_id"], e["scheduled_at"], a["attempted_at"],
             a["completed_at"], a["outcome"], a["latency_ms"], a.get("error")))
    if name:
        cols = ",".join(("thermostat_id", "recorded_at", "scheduled_at", *FIELDS))
        marks = ",".join(["%s"] * (3 + len(FIELDS)))
        cursor.execute(f"INSERT INTO thermostat_readings ({cols}) VALUES ({marks}) ON CONFLICT DO NOTHING",
                       (e["thermostat_id"], e["observed_at"], e["scheduled_at"], *(values[f] for f in FIELDS)))
        cursor.execute("""UPDATE thermostats SET name=%s, name_observed_at=%s
            WHERE thermostat_id=%s AND (name_observed_at IS NULL OR name_observed_at <= %s)
            AND (name IS DISTINCT FROM %s OR name_observed_at IS DISTINCT FROM %s)""",
            (name, e["observed_at"], e["thermostat_id"], e["observed_at"], name, e["observed_at"]))
    cursor.execute("""INSERT INTO collector_status
        (thermostat_id,last_scheduled_at,last_attempt_at,last_success_at,consecutive_failures,last_outcome,last_error)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (thermostat_id) DO UPDATE SET
          last_scheduled_at=EXCLUDED.last_scheduled_at,
          last_attempt_at=EXCLUDED.last_attempt_at,
          last_success_at=COALESCE(EXCLUDED.last_success_at,collector_status.last_success_at),
          consecutive_failures=CASE WHEN EXCLUDED.last_outcome='success' THEN 0 ELSE collector_status.consecutive_failures+1 END,
          last_outcome=EXCLUDED.last_outcome,last_error=EXCLUDED.last_error
        WHERE collector_status.last_scheduled_at IS NULL OR collector_status.last_scheduled_at < EXCLUDED.last_scheduled_at""",
        (e["thermostat_id"], e["scheduled_at"], e["attempts"][-1]["attempted_at"] if e.get("attempts") else None,
         e["observed_at"] if name else None, 0 if name else 1, e["outcome"], e.get("error")))


def sync_inventory(cursor, devices, manager=None):
    # Clear configured addresses atomically so address swaps satisfy unique constraints.
    ids = [d['thermostat_id'] for d in devices]
    cursor.execute('UPDATE thermostats SET active=false, ip_address=NULL WHERE active AND NOT (thermostat_id=ANY(%s))', (ids,))
    cursor.execute('UPDATE thermostats SET ip_address=NULL, mac_address=NULL WHERE thermostat_id=ANY(%s)', (ids,))
    for d in devices:
        target = manager.resolved(d) if manager and d['thermostat_id'] in manager.devices else d
        ip = target.get('ip_address') if target else None
        cursor.execute("""INSERT INTO thermostats(thermostat_id,name,building,unit,ip_address,active,mac_address)
          VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(thermostat_id) DO UPDATE SET
          building=excluded.building,unit=excluded.unit,ip_address=excluded.ip_address,
          active=excluded.active,mac_address=excluded.mac_address""",
          (d['thermostat_id'], d.get('inventory_name',d['thermostat_id']),d['building'],d.get('unit'),ip,d.get('active',True),d.get('mac_address')))


def replay_batch(spool, config, force_sync=False):
    import psycopg
    rows = spool.peek(config["replay_batch_size"])
    manager = getattr(spool, "addresses", None)
    if not rows and not force_sync and manager is None:
        return 0
    for key in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD"):
        if not os.getenv(key):
            raise ValueError(f"missing {key}")
    with psycopg.connect(host=os.environ["PGHOST"], port=int(os.getenv("PGPORT", "5432")),
                         dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
                         password=os.environ["PGPASSWORD"], connect_timeout=3,
                         options="-c statement_timeout=5000 -c lock_timeout=2000 -c transaction_timeout=10000 -c idle_in_transaction_session_timeout=8000") as conn:
        with conn.cursor() as cur:
            if manager:
                snapshot = manager.snapshot()
                revision = snapshot[3]
                if force_sync or manager.pg_revision != revision:
                    sync_inventory(cur, snapshot[1])
                ids = manager.replay(cur, snapshot)
                conn.commit()
                manager.pg_revision = revision
                manager.acknowledge(ids)
            elif force_sync:
                sync_inventory(cur, config['devices'])
                conn.commit()
            completed = 0
            deadline = time.monotonic() + 8
            for row_id, event_id, raw in rows:
                if time.monotonic() >= deadline:
                    break
                try:
                    e = json.loads(raw)
                    validate_event(e)
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    spool.quarantine(row_id, event_id, raw, str(exc), config["quarantine_max_rows"], config["quarantine_max_bytes"])
                    continue
                try:
                    ingest_event(cur, e)
                    conn.commit()
                except psycopg.Error as exc:
                    conn.rollback()
                    if exc.sqlstate and (exc.sqlstate.startswith("22") or exc.sqlstate in ("23503", "23514")):
                        spool.quarantine(row_id, event_id, raw, f"database {exc.sqlstate}",
                                         config["quarantine_max_rows"], config["quarantine_max_bytes"])
                        continue
                    raise
                spool.remove(row_id)
                completed += 1
            return completed


async def replay_loop(spool, config, stop):
    delay = config["replay_interval_seconds"]
    last_inventory_sync = 0
    while not stop.is_set():
        try:
            sync_due = time.monotonic() - last_inventory_sync >= 60
            n = await asyncio.to_thread(replay_batch, spool, config, sync_due)
            if sync_due:
                last_inventory_sync = time.monotonic()
            delay = config["replay_interval_seconds"]
            if n:
                continue
        except Exception as exc:
            LOG.error("replay_failed error=%s", type(exc).__name__)
            delay = min(30, max(1, delay * 2))
        try:
            await asyncio.wait_for(stop.wait(), delay)
        except asyncio.TimeoutError:
            pass


async def heartbeat_loop(spool, stop):
    while not stop.is_set():
        stats = await asyncio.to_thread(spool.stats)
        try:
            oldest_age = max(0, round((datetime.now(timezone.utc) -
                datetime.fromisoformat(stats["oldest"])).total_seconds())) if stats["oldest"] else 0
        except ValueError:
            oldest_age = None
        LOG.info("queue_health pending=%d payload_bytes=%d oldest_age_seconds=%s dropped=%d quarantine=%d",
                 stats["pending"], stats["bytes"], oldest_age, stats["dropped"], stats["quarantine"])
        try:
            await asyncio.wait_for(stop.wait(), 60)
        except asyncio.TimeoutError:
            pass


async def _poll_slot(client, semaphore, spool, config, device, scheduled_at):
    attempts = []
    name = values = detail = None
    outcome, error = "skipped", None
    async with semaphore:
        budget_end = time.monotonic() + config["request_timeout_seconds"]
        for attempt_index in range(2):
            remaining = budget_end - time.monotonic()
            if remaining <= 0:
                break
            began, tick = utc_now(), time.monotonic()
            try:
                if not device.get("url"):
                    raise PollError("skipped")
                name, values, detail = await fetch_info(client, device["url"], remaining,
                                                         min(config["connect_timeout_seconds"], remaining))
                if device.get("_dynamic"):
                    from addresses import name_key
                    if name_key(name) != name_key(device["expected_api_name"]):
                        raise PollError("parse_error")
                outcome, error = "success", None
                retryable = False
            except PollError as exc:
                outcome, error, retryable = exc.outcome, exc.outcome, exc.retryable
            attempts.append({"attempt_id": str(uuid4()), "attempted_at": began,
                             "completed_at": utc_now(), "outcome": outcome,
                             "latency_ms": round((time.monotonic() - tick) * 1000),
                             "error": error})
            if outcome == "success" or not retryable or attempt_index == 1:
                break
            await asyncio.sleep(min(config["retry_delay_seconds"], max(0, budget_end - time.monotonic())))
    event = {"event_id": str(uuid4()), "thermostat_id": device["thermostat_id"],
             "scheduled_at": scheduled_at, "observed_at": attempts[-1]["completed_at"] if attempts else utc_now(),
             "outcome": outcome, "error": error, "attempts": attempts, "name": name,
             "values": values, "api_field_presence": detail, "parser_version": PARSER_VERSION, "request_ip": device.get("ip_address")}
    try:
        if not await asyncio.to_thread(spool.enqueue, event, config["spool_max_rows"], config["spool_max_bytes"]):
            LOG.error("queue_full dropped device=%s slot=%s", device["thermostat_id"], scheduled_at)
    except Exception:
        LOG.exception("queue_write_failed device=%s slot=%s", device["thermostat_id"], scheduled_at)
    return outcome


async def poll_slot(client, semaphore, spool, config, device, scheduled_at):
    manager = getattr(spool, 'addresses', None)
    if manager is None:
        return await _poll_slot(client, semaphore, spool, config, device, scheduled_at)
    async with manager.locks[device['thermostat_id']]:
        target = manager.resolved(device)
        if target is None:
            target = {**device, 'url': None, 'ip_address': None}
        target['_dynamic'] = manager.state[device['thermostat_id']]['dynamic']
        return await _poll_slot(client, semaphore, spool, config, target, scheduled_at)


async def device_loop(client, semaphore, spool, config, device, index, count, stop, base, wall_base, once=False):
    interval = config["interval_seconds"]
    offset = 0 if once else index * interval / count
    slot = 0
    while not stop.is_set():
        target = base + offset + slot * interval
        try:
            await asyncio.wait_for(stop.wait(), max(0, target - time.monotonic()))
            break
        except asyncio.TimeoutError:
            pass
        scheduled = datetime.fromtimestamp(wall_base + slot * interval, timezone.utc).isoformat(timespec="microseconds")
        await poll_slot(client, semaphore, spool, config, device, scheduled)
        if once:
            break
        slot += 1
        while base + offset + slot * interval < time.monotonic():
            missed_at = datetime.fromtimestamp(wall_base + slot * interval, timezone.utc).isoformat(timespec="microseconds")
            observed = utc_now()
            gap = {"event_id": str(uuid4()), "thermostat_id": device["thermostat_id"],
                   "scheduled_at": missed_at, "observed_at": observed, "outcome": "skipped",
                   "error": "previous poll exceeded slot",
                   "attempts": [{"attempt_id": str(uuid4()), "attempted_at": missed_at,
                                 "completed_at": observed, "outcome": "skipped", "latency_ms": 0,
                                 "error": "no HTTP request"}], "parser_version": PARSER_VERSION}
            await asyncio.to_thread(spool.enqueue, gap, config["spool_max_rows"], config["spool_max_bytes"])
            slot += 1


async def run(config, spool, once=False):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    from addresses import AddressManager
    spool.addresses = AddressManager(spool, config)
    semaphore = asyncio.Semaphore(config["max_workers"])
    active = [d for d in config["devices"] if d.get("active", True)]
    interval = config["interval_seconds"]
    wall_base = time.time() if once else (math.floor(time.time() / interval) + 1) * interval
    base = time.monotonic() + (wall_base - time.time())
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                 limits=httpx.Limits(max_connections=config["max_workers"])) as client:
        updater = asyncio.create_task(spool.addresses.run(client, semaphore, stop, fetch_info))
        replay = asyncio.create_task(replay_loop(spool, config, stop))
        heartbeat = asyncio.create_task(heartbeat_loop(spool, stop))
        tasks = [asyncio.create_task(device_loop(client, semaphore, spool, config, d, i, len(active), stop,
                                                 base, wall_base, once))
                 for i, d in enumerate(active)]
        if once:
            await asyncio.gather(*tasks)
            stop.set()
        else:
            await stop.wait()
            try:
                await asyncio.wait_for(asyncio.gather(*tasks), config["request_timeout_seconds"] + 2)
            except asyncio.TimeoutError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await asyncio.wait_for(updater, spool.addresses.opts["timeout_seconds"] + 3)
        except asyncio.TimeoutError:
            updater.cancel()
            await asyncio.gather(updater, return_exceptions=True)
        await replay
        await heartbeat
        if once:
            try:
                await asyncio.to_thread(replay_batch, spool, config, True)
            except Exception as exc:
                LOG.error("one_shot_replay_failed error=%s", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--spool", type=Path, default=Path("collector-spool.sqlite3"))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = load_config(args.config)
    spool = Spool(args.spool)
    try:
        asyncio.run(run(config, spool, args.once))
    except KeyboardInterrupt:
        pass
    finally:
        LOG.info("queue_stats %s", spool.stats())
        spool.close()


if __name__ == "__main__":
    main()
