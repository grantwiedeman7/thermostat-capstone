"""Preview and remove saved thermostat readings, with the collector paused."""
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import sqlite3
from time import time as now
from zoneinfo import ZoneInfo

import psycopg

import logic


DISPLAY_ZONE = ZoneInfo('America/Chicago')
SPOOL = Path(os.getenv('V3_READING_SPOOL', '/state/collector-spool.sqlite3'))


def selection(form):
    mode = form.get('mode')
    if mode == 'all':
        return {'mode': mode, 'first': '', 'last': ''}
    if mode != 'range':
        raise ValueError('Choose a date range or all readings.')
    try:
        first = date.fromisoformat(form.get('first', ''))
        last = date.fromisoformat(form.get('last', ''))
        last + timedelta(days=1)
    except (ValueError, OverflowError):
        raise ValueError('Choose valid first and last dates.') from None
    if last < first:
        raise ValueError('The last date must be on or after the first date.')
    return {'mode': mode, 'first': first.isoformat(), 'last': last.isoformat()}


def bounds(selected):
    if selected['mode'] == 'all':
        return None, None
    first = date.fromisoformat(selected['first'])
    next_day = date.fromisoformat(selected['last']) + timedelta(days=1)
    return tuple(datetime.combine(day, time.min, DISPLAY_ZONE).astimezone(timezone.utc)
                 for day in (first, next_day))


def predicate(selected):
    lower, upper = bounds(selected)
    if lower is None:
        return '', ()
    return ' WHERE recorded_at >= %s AND recorded_at < %s', (lower, upper)


def storage():
    with psycopg.connect(connect_timeout=3, options='-c statement_timeout=15000') as db:
        count, oldest, newest, size = db.execute("""
            SELECT count(*), min(recorded_at), max(recorded_at),
                   pg_total_relation_size('public.thermostat_readings')
            FROM public.thermostat_readings
        """).fetchone()
    return {
        'count': count,
        'oldest': oldest.astimezone(DISPLAY_ZONE).strftime('%b %d, %Y %I:%M %p %Z') if oldest else None,
        'newest': newest.astimezone(DISPLAY_ZONE).strftime('%b %d, %Y %I:%M %p %Z') if newest else None,
        'bytes': size,
    }


def history_targets(selected):
    lower, upper = bounds(selected)
    if lower is None:
        return (('collector_poll_attempts', '', ()), ('collector_status', '', ()))
    return (
        ('collector_poll_attempts', ' WHERE scheduled_at >= %s AND scheduled_at < %s', (lower, upper)),
        ('collector_status', ' WHERE (last_scheduled_at >= %s AND last_scheduled_at < %s)'
         ' OR (last_success_at >= %s AND last_success_at < %s)'
         ' OR thermostat_id IN (SELECT thermostat_id FROM public.collector_poll_attempts'
         ' WHERE scheduled_at >= %s AND scheduled_at < %s)', (lower, upper) * 3),
    )


def signature(db, selected):
    where, params = predicate(selected)
    count, fingerprint = db.execute(
        "SELECT count(*), coalesce(bit_xor(hashtextextended(r::text, 0)), 0)"
        " FROM public.thermostat_readings AS r" + where, params
    ).fetchone()
    result = [count, fingerprint]
    for table, where, params in history_targets(selected):
        result.extend(db.execute(
            f"SELECT count(*), coalesce(bit_xor(hashtextextended(r::text, 0)), 0)"
            f" FROM public.{table} AS r" + where, params
        ).fetchone())
    return result


def preview(selected):
    with psycopg.connect(connect_timeout=3, options='-c statement_timeout=15000') as db:
        return signature(db, selected)


def check_pending(selected):
    """Refuse when a matching pending reading could replay into PostgreSQL."""
    if not SPOOL.parent.is_dir():
        raise ValueError('The collector spool volume is unavailable. Deletion is blocked.')
    try:
        SPOOL.stat()
    except FileNotFoundError:
        if any(Path(str(SPOOL) + suffix).exists() for suffix in ('-wal', '-shm')):
            raise ValueError('Collector queue side files exist without a database. Deletion is blocked.')
        return
    lower, upper = bounds(selected)
    try:
        with sqlite3.connect(SPOOL.as_uri() + '?mode=ro', uri=True) as db:
            for (raw,) in db.execute('SELECT payload FROM pending'):
                event = json.loads(raw)
                timestamps = [event.get('scheduled_at'), event.get('observed_at') or event.get('recorded_at')]
                if not any(timestamps):
                    raise ValueError('A queued poll event has no timestamp. Deletion is blocked.')
                times = [datetime.fromisoformat(value) for value in timestamps if value]
                if any(value.utcoffset() is None for value in times):
                    raise ValueError('A queued poll event has no time zone. Deletion is blocked.')
                if lower is None or any(lower <= value < upper for value in times):
                    raise ValueError('The collector queue contains readings or poll events in this selection. '
                                     'Let the collector replay its queue, pause again, and make a new preview.')
    except (sqlite3.Error, OSError, KeyError, TypeError) as exc:
        raise ValueError('The collector queue could not be checked. Deletion is blocked.') from exc


@contextmanager
def paused_collector():
    """Serialize with the supervisor's start/stop decision before checking the queue."""
    with (logic.CONTROL_DIR / 'reading-maintenance.lock').open('a') as gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('The collector is changing state. Try again after it is paused.') from None
        desired = logic.read_json(logic.DESIRED, {})
        status = logic.read_json(logic.STATUS, {})
        updated = status.get('updated_at', 0)
        if (status.get('reading_maintenance') != 1 or desired.get('desired') != 'paused' or status.get('desired') != 'paused'
                or status.get('polling') is not False or updated < desired.get('updated_at', 0)
                or not 0 <= now() - updated <= 10):
            raise ValueError('Pause collection and wait for the supervisor to confirm it has stopped.')
        yield


@contextmanager
def idle_spool():
    """Also coordinate with the spool's lock used by the worker itself."""
    try:
        gate = Path(str(SPOOL) + '.lock').open('rb')
    except FileNotFoundError:
        if SPOOL.exists():
            raise ValueError('The collector spool lock is missing. Deletion is blocked.') from None
        yield
        return
    with gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('A collector worker still owns the queue. Wait for it to stop.') from None
        yield


def delete(selected, expected):
    password = os.getenv('READINGS_DELETE_PASSWORD', '')
    if not password:
        raise ValueError('Reading deletion is disabled. Configure READINGS_DELETE_PASSWORD first.')
    with paused_collector(), idle_spool():
        check_pending(selected)
        with psycopg.connect(user='readings_maintainer', password=password, connect_timeout=3,
                             options='-c lock_timeout=5000 -c statement_timeout=60000') as db:
            db.execute('LOCK TABLE public.thermostat_readings, public.collector_poll_attempts, public.collector_status IN SHARE ROW EXCLUSIVE MODE')
            if signature(db, selected) != expected:
                raise ValueError('Readings changed since preview. Make a new preview.')
            for table, where, params in reversed(history_targets(selected)):
                db.execute(f'DELETE FROM public.{table}' + where, params)
            where, params = predicate(selected)
            return db.execute('DELETE FROM public.thermostat_readings' + where, params).rowcount
