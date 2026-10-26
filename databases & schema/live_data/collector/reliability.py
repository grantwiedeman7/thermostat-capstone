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
import threading
import time
import zlib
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
    return validate_config(json.loads(Path(path).read_text(encoding="utf-8")))


def validate_config(config, allow_empty=False, require_url=True):
    """Check a whole inventory. The Excel reader (inventory.py) passes
    allow_empty/require_url=False because pending rows may have no IP yet."""
    if not isinstance(config, dict):
        raise ValueError("inventory root must be an object")
    devices = config.get("devices")
    if not isinstance(devices, list) or (not devices and not allow_empty):
        raise ValueError("devices must be a nonempty list")
    ids, urls, ips = set(), set(), set()
    for d in devices:
        if not isinstance(d, dict):
            raise ValueError("device must be an object")
        for key in ("thermostat_id", "building") + (("url",) if require_url else ()):
            if not isinstance(d.get(key), str) or not d[key].strip():
                raise ValueError(f"device needs {key}")
        if not isinstance(d.get("active", True), bool):
            raise ValueError("active must be boolean")
        if d.get("unit") is not None and not isinstance(d["unit"], str):
            raise ValueError("unit must be text or null")
        if d.get("url") is not None:
            u = urlsplit(d["url"])
            if (u.scheme not in ("http", "https") or not u.hostname or
                    u.path != "/query/info" or u.query or u.fragment or
                    u.username or u.password):
                raise ValueError(f"invalid approved URL for {d['thermostat_id']}")
            if d["url"] in urls:
                raise ValueError("duplicate thermostat ID or endpoint")
            urls.add(d["url"])
        if d["thermostat_id"] in ids:
            raise ValueError("duplicate thermostat ID or endpoint")
        ids.add(d["thermostat_id"])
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
    return config


def parse_info(body):
    if not isinstance(body, dict):
        raise ValueError("JSON root must be an object")
    if "error" in body or "errors" in body or body.get("success") is False:
        raise ValueError("API error response")
    name = body.get("name")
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


# Facts from each thermostat's GET / (model, firmware, api_ver, type), filled by info_loop.
DEVICE_INFO = {}


def sync_inventory(cursor, devices):
    cursor.execute("""SELECT column_name FROM information_schema.columns
                      WHERE table_schema='public' AND table_name='thermostats'""")
    columns = {row[0] for row in cursor.fetchall()}
    for d in devices:
        if d.get("ip_address"):
            # An IP moved to a different thermostat: free it from the old row first (ip_address is UNIQUE).
            cursor.execute("UPDATE thermostats SET ip_address=NULL WHERE ip_address=%s AND thermostat_id<>%s",
                           (d["ip_address"], d["thermostat_id"]))
        cursor.execute("""INSERT INTO thermostats(thermostat_id,name,building,unit,ip_address,active)
            VALUES(%s,%s,%s,%s,%s,%s)
            ON CONFLICT(thermostat_id) DO UPDATE SET
            building=EXCLUDED.building, unit=EXCLUDED.unit, ip_address=EXCLUDED.ip_address, active=EXCLUDED.active
            WHERE (thermostats.building,thermostats.unit,thermostats.ip_address,thermostats.active)
              IS DISTINCT FROM (EXCLUDED.building,EXCLUDED.unit,EXCLUDED.ip_address,EXCLUDED.active)""",
            (d["thermostat_id"], d.get("inventory_name", d["thermostat_id"]), d["building"],
             d.get("unit"), d.get("ip_address"), d.get("active", True)))
        # Optional columns: only written when the database has them (added by 03-pipeline-extras.sh).
        extra = {k: d.get(k) for k in ("status", "mac_address") if k in columns}
        extra.update({k: v for k, v in DEVICE_INFO.get(d["thermostat_id"], {}).items()
                      if k in columns and v is not None})
        if extra:
            names = list(extra)
            cursor.execute(
                f"UPDATE thermostats SET {','.join(f'{n}=%s' for n in names)} WHERE thermostat_id=%s "
                f"AND ({','.join(names)}) IS DISTINCT FROM ({','.join(['%s'] * len(names))})"
                if len(names) > 1 else
                f"UPDATE thermostats SET {names[0]}=%s WHERE thermostat_id=%s AND {names[0]} IS DISTINCT FROM %s",
                (*extra.values(), d["thermostat_id"], *extra.values()))
    # Anything no longer in the inventory file stops counting as active (its history stays).
    listed = [d["thermostat_id"] for d in devices]
    cursor.execute("UPDATE thermostats SET active=false WHERE active AND NOT (thermostat_id = ANY(%s))", (listed,))
    if "status" in columns:
        cursor.execute("""UPDATE thermostats SET status='removed'
                          WHERE NOT (thermostat_id = ANY(%s)) AND status IS DISTINCT FROM 'removed'""", (listed,))


def replay_batch(spool, config, force_sync=False):
    import psycopg
    rows = spool.peek(config["replay_batch_size"])
    if not rows and not force_sync:
        return 0
    for key in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD"):
        if not os.getenv(key):
            raise ValueError(f"missing {key}")
    with psycopg.connect(host=os.environ["PGHOST"], port=int(os.getenv("PGPORT", "5432")),
                         dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
                         password=os.environ["PGPASSWORD"], connect_timeout=3,
                         options="-c statement_timeout=5000 -c lock_timeout=2000 -c transaction_timeout=10000 -c idle_in_transaction_session_timeout=8000") as conn:
        with conn.cursor() as cur:
            if force_sync:
                sync_inventory(cur, config["devices"])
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
            sync_due = time.monotonic() - last_inventory_sync >= 60 or config.pop("sync_now", False)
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


async def poll_slot(client, semaphore, spool, config, device, scheduled_at):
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
                name, values, detail = await fetch_info(client, device["url"], remaining,
                                                         min(config["connect_timeout_seconds"], remaining))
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
             "values": values, "api_field_presence": detail, "parser_version": PARSER_VERSION}
    try:
        if not await asyncio.to_thread(spool.enqueue, event, config["spool_max_rows"], config["spool_max_bytes"]):
            LOG.error("queue_full dropped device=%s slot=%s", device["thermostat_id"], scheduled_at)
    except Exception:
        LOG.exception("queue_write_failed device=%s slot=%s", device["thermostat_id"], scheduled_at)
    return outcome


async def device_loop(client, semaphore, spool, config, device, index, count, stop, base, wall_base, once=False,
                      offset=None):
    interval = config["interval_seconds"]
    slot = 0
    if offset is None:
        offset = 0 if once else index * interval / count
    else:
        # Added by an inventory reload: join the shared schedule at the next free slot.
        slot = max(0, math.ceil((time.monotonic() - base - offset) / interval))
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


async def fetch_device_info(client, device, config):
    """One GET / per device: {"api_ver":7,"type":"residential","model":"T2000","firmware":"5.65"}."""
    root = device["url"][:-len("/query/info")] + "/"
    total = config["request_timeout_seconds"]
    async with asyncio.timeout(total):
        response = await client.get(root, timeout=httpx.Timeout(connect=config["connect_timeout_seconds"],
                                                                  read=total, write=total, pool=total))
    if response.status_code != 200 or len(response.content) > MAX_BODY:
        raise ValueError(f"GET / returned HTTP {response.status_code}")
    body = response.json()
    if not isinstance(body, dict):
        raise ValueError("GET / did not return an object")
    text = lambda v: str(v)[:64] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None
    return {"model": text(body.get("model")), "firmware": text(body.get("firmware")),
            "device_type": text(body.get("type")),
            "api_ver": body["api_ver"] if type(body.get("api_ver")) is int else None}


async def info_loop(client, semaphore, config, stop, retry_seconds=600):
    """Fill model/firmware once per device (and again after its IP changes)."""
    last_try = {}
    while not stop.is_set():
        for d in [d for d in config["devices"] if d.get("active", True) and d.get("url")]:
            key = (d["thermostat_id"], d["url"])
            known = DEVICE_INFO.get(d["thermostat_id"])
            if (known and known.get("_url") == d["url"]) or time.monotonic() - last_try.get(key, -1e9) < retry_seconds:
                continue
            last_try[key] = time.monotonic()
            try:
                async with semaphore:
                    info = await fetch_device_info(client, d, config)
                DEVICE_INFO[d["thermostat_id"]] = {**info, "_url": d["url"]}
                config["sync_now"] = True
                LOG.info("device_info device=%s model=%s firmware=%s", d["thermostat_id"], info["model"], info["firmware"])
            except Exception as exc:  # optional data; never disturbs polling
                LOG.info("device_info_unavailable device=%s error=%s", d["thermostat_id"], type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), 30)
        except asyncio.TimeoutError:
            pass


def inventory_signature(path):
    try:
        stat = Path(path).stat()
        return (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


async def inventory_watch_loop(inventory_dir, config, poller, stop, reload_seconds):
    """Every reload_seconds, re-read the inventory if the file changed. A file that
    can't be read (e.g. Excel mid-save) is logged and the last good list is kept."""
    from inventory import InventoryError, find_inventory, read_inventory, summary_line
    last = inventory_signature(find_inventory(inventory_dir))
    failed = None
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), reload_seconds)
            break
        except asyncio.TimeoutError:
            pass
        path = find_inventory(inventory_dir)
        signature = inventory_signature(path)
        if signature == last or signature is None:
            if signature is None and last is not None and failed != "missing":
                LOG.error("inventory_missing path=%s keeping_last_good=%d", path, len(poller.tasks))
                failed = "missing"
            continue
        try:
            new_config, problems = await asyncio.to_thread(read_inventory, path)
        except InventoryError as exc:
            if failed != signature:
                LOG.error("inventory_reload_failed reason=%s keeping_last_good=%d", exc, len(poller.tasks))
                failed = signature
            continue
        last, failed = signature, None
        for problem in problems:
            LOG.warning("inventory_row_skipped %s", problem)
        poller.apply(new_config)
        LOG.info("inventory_reloaded %s", summary_line(new_config))


class Poller:
    """Owns one polling task per active device and swaps them when the inventory changes."""
    def __init__(self, client, semaphore, spool, config, stop, base, wall_base, once):
        self.client, self.semaphore, self.spool, self.config = client, semaphore, spool, config
        self.stop, self.base, self.wall_base, self.once = stop, base, wall_base, once
        self.tasks = {}  # thermostat_id -> (task, device stop event, url)

    def _spawn(self, device, index=0, count=1, offset=None):
        event = asyncio.Event()
        task = asyncio.create_task(device_loop(self.client, self.semaphore, self.spool, self.config, device,
                                               index, count, event, self.base, self.wall_base, self.once, offset))
        self.tasks[device["thermostat_id"]] = (task, event, device["url"])

    def start(self):
        active = [d for d in self.config["devices"] if d.get("active", True) and d.get("url")]
        for i, d in enumerate(active):
            self._spawn(d, i, len(active))

    def apply(self, new_config):
        wanted = {d["thermostat_id"]: d for d in new_config["devices"] if d.get("active", True) and d.get("url")}
        removed = [i for i in self.tasks if i not in wanted]
        changed = [i for i in self.tasks if i in wanted and wanted[i]["url"] != self.tasks[i][2]]
        added = [i for i in wanted if i not in self.tasks]
        for identity in removed + changed:
            self.tasks.pop(identity)[1].set()  # finishes any poll in flight, then stops
        interval = self.config["interval_seconds"]
        for identity in changed + added:
            offset = (zlib.crc32(identity.encode()) % 10000) / 10000 * interval
            self._spawn(wanted[identity], offset=offset)
        self.config["devices"] = new_config["devices"]
        self.config["counts"] = new_config.get("counts")
        self.config["sync_now"] = True
        if removed or changed or added:
            LOG.info("inventory_change added=%s removed=%s ip_changed=%s polling=%d",
                     ",".join(added) or "-", ",".join(removed) or "-", ",".join(changed) or "-", len(self.tasks))

    async def shutdown(self, grace):
        for _, event, _ in self.tasks.values():
            event.set()
        tasks = [t for t, _, _ in self.tasks.values()]
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), grace)
        except asyncio.TimeoutError:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def run(config, spool, once=False, inventory_dir=None, reload_seconds=30):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    semaphore = asyncio.Semaphore(config["max_workers"])
    interval = config["interval_seconds"]
    wall_base = time.time() if once else (math.floor(time.time() / interval) + 1) * interval
    base = time.monotonic() + (wall_base - time.time())
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                 limits=httpx.Limits(max_connections=config["max_workers"])) as client:
        replay = asyncio.create_task(replay_loop(spool, config, stop))
        heartbeat = asyncio.create_task(heartbeat_loop(spool, stop))
        poller = Poller(client, semaphore, spool, config, stop, base, wall_base, once)
        poller.start()
        helpers = []
        if not once:
            helpers.append(asyncio.create_task(info_loop(client, semaphore, config, stop)))
            if inventory_dir is not None:
                helpers.append(asyncio.create_task(
                    inventory_watch_loop(inventory_dir, config, poller, stop, reload_seconds)))
        if once:
            await asyncio.gather(*(t for t, _, _ in poller.tasks.values()))
            stop.set()
        else:
            await stop.wait()
            await poller.shutdown(config["request_timeout_seconds"] + 2)
        await asyncio.gather(*helpers, return_exceptions=True)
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
    parser.add_argument("--watch", action="store_true",
                        help="re-read the inventory folder when the file changes")
    parser.add_argument("--reload-seconds", type=float,
                        default=float(os.getenv("INVENTORY_RELOAD_SECONDS", "30")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from inventory import read_inventory, summary_line
    config, problems = read_inventory(args.config)
    for problem in problems:
        LOG.warning("inventory_row_skipped %s", problem)
    LOG.info("inventory_loaded %s", summary_line(config))
    spool = Spool(args.spool)
    try:
        asyncio.run(run(config, spool, args.once, args.config.parent if args.watch else None,
                        max(5.0, args.reload_seconds)))
    except KeyboardInterrupt:
        pass
    finally:
        LOG.info("queue_stats %s", spool.stats())
        spool.close()


if __name__ == "__main__":
    main()
