"""Run against a disposable V3 database whose name begins with v3_delete_test."""
from datetime import timedelta
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'collector'), str(ROOT / 'ui')]
import logic
import readings


class ReadingDeletionTests(unittest.TestCase):
    def test_inclusive_days_respect_dst(self):
        for day, hours in [('2026-03-08', 23), ('2026-11-01', 25)]:
            with self.subTest(day=day):
                selected = readings.selection({'mode': 'range', 'first': day, 'last': day})
                start, end = readings.bounds(selected)
                self.assertEqual(end - start, timedelta(hours=hours))
                self.assertLess(start, end)
        with self.assertRaises(ValueError):
            readings.selection({'mode': 'range', 'first': '2026-04-10', 'last': '2026-04-09'})

    def test_spool_blocks_matching_poll_events(self):
        selected = readings.selection({'mode': 'range', 'first': '2026-03-08', 'last': '2026-03-08'})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'spool.sqlite'
            with sqlite3.connect(path) as db, patch.object(readings, 'SPOOL', path):
                db.execute('CREATE TABLE pending (payload TEXT)')
                def queue(observed, outcome):
                    db.execute('INSERT INTO pending VALUES (?)', (json.dumps({
                        'observed_at': observed, 'outcome': outcome,
                    }),))
                    db.commit()
                queue('2026-03-09T05:00:00+00:00', 'success')  # Next local midnight.
                readings.check_pending(selected)
                with self.assertRaisesRegex(ValueError, 'queue contains readings'):
                    readings.check_pending({'mode': 'all'})
                queue('2026-03-08T06:00:00+00:00', 'timeout')  # First local midnight.
                with self.assertRaisesRegex(ValueError, 'queue contains readings'):
                    readings.check_pending(selected)
                self.assertEqual(db.execute('SELECT count(*) FROM pending').fetchone()[0], 2)

    @unittest.skipUnless(os.getenv('PGDATABASE', '').startswith('v3_delete_test'),
                         'requires an explicitly named disposable V3 database')
    def test_postgres_delete_retains_identity_history_and_other_readings(self):
        selected = readings.selection({'mode': 'range', 'first': '2026-03-08', 'last': '2026-03-08'})
        start, end = readings.bounds(selected)
        dashboard = json.loads((ROOT / 'grafana/dashboards/unit-detail.json').read_text(encoding='utf-8-sig'))
        units_panel = next(panel['spec'] for panel in dashboard['spec']['elements'].values()
                           if panel.get('spec', {}).get('title') == 'Units')
        units_sql = units_panel['data']['spec']['queries'][0]['spec']['query']['spec']['rawSql']
        for variable, value in {'outdoor_f': '40', 'custom_rules': '[]', 'group_ids': '__all',
                                'f_status': '__any', 'f_now': '__any', 'f_mode': '__any'}.items():
            units_sql = units_sql.replace('${' + variable + ':sqlstring}', "'" + value + "'")
        with psycopg.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM public.thermostats').fetchone()[0], 0)
            db.execute("INSERT INTO thermostats (thermostat_id,name,building) VALUES ('TEST','Fixture','Fixture')")
            for stamp in (start - timedelta(seconds=1), start, end - timedelta(seconds=1), end):
                db.execute("INSERT INTO thermostat_readings (thermostat_id,recorded_at,spacetemp) VALUES ('TEST',%s,70)", (stamp,))
            db.execute("""INSERT INTO collector_poll_attempts
                (attempt_id,thermostat_id,scheduled_at,attempted_at,completed_at,outcome,latency_ms)
                VALUES (gen_random_uuid(),'TEST',%s,%s,%s,'success',10)""", (start, start, start))
            db.execute("INSERT INTO collector_status (thermostat_id,last_success_at,last_outcome) VALUES ('TEST',%s,'success')", (start,))
            db.execute("INSERT INTO thermostat_address_status VALUES ('TEST',now(),'{}')")
            recent = db.execute("INSERT INTO thermostat_readings (thermostat_id,recorded_at,spacetemp,mode,state)"
                                " VALUES ('TEST',now(),70,0,0) RETURNING recorded_at").fetchone()[0]
            self.assertEqual(db.execute(units_sql).fetchone()[2], 'OK')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(logic, 'CONTROL_DIR', root), patch.object(logic, 'DESIRED', root/'desired.json'), \
                    patch.object(logic, 'STATUS', root/'status.json'), patch.object(readings, 'SPOOL', root/'spool.sqlite'):
                fingerprint = readings.preview(selected)
                self.assertEqual(fingerprint[0], 2)
                self.assertEqual(readings.storage()['count'], 5)
                logic.set_desired('running')
                with self.assertRaisesRegex(ValueError, 'Pause collection'):
                    readings.delete(selected, fingerprint)
                logic.set_desired('paused')
                logic.atomic_json(logic.STATUS, {'desired': 'paused', 'polling': False,
                                                'reading_maintenance': 1, 'updated_at': time.time()})
                with self.assertRaisesRegex(ValueError, 'changed since preview'):
                    readings.delete(selected, [2, fingerprint[1] + 1])
                self.assertEqual(readings.delete(selected, fingerprint), 2)
                self.assertEqual(readings.storage()['count'], 3)
                self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')
                with psycopg.connect() as db:
                    self.assertEqual([r[0] for r in db.execute(
                        'SELECT recorded_at FROM thermostat_readings ORDER BY recorded_at')], [start-timedelta(seconds=1), end, recent])
                    for table in ('thermostats', 'thermostat_address_status'):
                        self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0], 1)
                    for table in ('collector_poll_attempts', 'collector_status'):
                        self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0], 0)
                with psycopg.connect(user='readings_maintainer', password=os.environ['READINGS_DELETE_PASSWORD']) as db:
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                        db.execute("DELETE FROM thermostats WHERE thermostat_id = 'TEST'")
                self.assertEqual(readings.delete({'mode': 'all'}, readings.preview({'mode': 'all'})), 3)
                self.assertEqual(readings.storage()['count'], 0)
                with psycopg.connect() as db:
                    self.assertEqual(db.execute(units_sql).fetchone()[2], 'No readings in the last day')
                    self.assertIsNone(db.execute('SELECT last_outcome FROM collector_status').fetchone())
