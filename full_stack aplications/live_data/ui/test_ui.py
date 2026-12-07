"""Offline safety tests. Run with the declared Python dependencies."""
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'collector'), str(ROOT / 'ui')]


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        os.environ['V3_CONTROL_DIR'] = str(Path(cls.temp.name) / 'control')
        os.environ['V3_INVENTORY_DIR'] = str(Path(cls.temp.name) / 'inventory')
        os.environ['V3_STATE_DIR'] = str(Path(cls.temp.name) / 'state')
        global logic, web
        logic = importlib.import_module('logic')
        web = importlib.import_module('app')
        web.app.testing = True

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.inventory = {'approved_for_polling': False, 'devices': [], 'address_updates': {'enabled': False}}
        logic.atomic_json(logic.INVENTORY, self.inventory)
        logic.set_desired('paused')
        web.ROSTER.unlink(missing_ok=True)
        logic.STATUS.unlink(missing_ok=True)
        web.FEED_CHECK.unlink(missing_ok=True)
        web.VERIFICATION.unlink(missing_ok=True)
        self.client = web.app.test_client()
        self.db_status = patch.object(web, 'address_status', return_value={})
        self.db_status.start()
        self.addCleanup(self.db_status.stop)

    def report(self, identity='T105', mac='02:00:00:00:00:05', name='105 Tara'):
        row = {'status': 'verified_proposal', 'thermostat_id': identity, 'unit': identity[1:],
               'mac_address': mac, 'ip_address': '192.168.236.47', 'apname': 'AP-1', 'api_name': name}
        report = {'generated_at': time.time(), 'inventory_sha256': logic.inventory_hash(), 'results': [row]}
        logic.atomic_json(web.ROSTER, [row])
        now = time.time()
        observation = {'ip': row['ip_address'], 'state': 'Run', 'apname': 'AP-1', 'source_at': now}
        logic.atomic_json(web.FEED_CHECK, {'state': 'available', 'checked_at': now, 'source_at': now,
                                         'count': 1, 'rows': {mac: observation}})
        logic.atomic_json(web.VERIFICATION, {'checked_at': now, 'results': {mac: {
            'unit': identity, 'expected': name, 'status': 'Verified',
            'ip': row['ip_address'], 'source_at': now}}})
        self.inventory['address_updates']['enabled'] = True
        logic.atomic_json(logic.INVENTORY, self.inventory)
        env = patch.dict(os.environ, {'ENABLE_ADDRESS_UPDATES': 'YES'})
        env.start()
        self.addCleanup(env.stop)
        return report

    def token(self):
        self.client.get('/')
        with self.client.session_transaction() as session:
            return session['csrf']

    def preview_token(self, response):
        return response.data.split(b'name="preview_token" value="', 1)[1].split(b'"', 1)[0].decode()

    def test_post_without_csrf_is_rejected(self):
        response = self.client.post('/control/running')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_separate_html_css_and_javascript_are_served(self):
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'/static/style.css', page.data)
        self.assertIn(b'/static/main.js', page.data)
        self.assertIn(b'Collector Center', page.data)
        self.assertEqual(page.data.count(b'class="task-tile"'), 5)
        self.assertIn(b'target="_blank" rel="noopener noreferrer"', page.data)
        self.assertIn(b'aria-controls="results"', page.data)
        self.assertIn(b'id="collection" aria-labelledby="collection-heading" hidden', page.data)
        self.assertIn(b'id="feed-spinner"', page.data)
        self.assertIn(b'id="feed-check-form"', page.data)
        self.assertIn(b'<summary>Known thermostats (', page.data)
        self.assertIn(b'<details class="results-disclosure">', page.data)
        self.assertNotIn(b'<style>', page.data)
        style = self.client.get('/static/style.css')
        script = self.client.get('/static/main.js')
        self.assertEqual(style.status_code, 200)
        self.assertEqual(script.status_code, 200)
        style.close()
        script.close()

    def test_roster_renders_before_feed_check(self):
        roster = [{'thermostat_id': f'T{i}', 'api_name': str(i),
                   'mac_address': f'02:00:00:00:00:{i:02x}'} for i in range(1, 215)]
        logic.atomic_json(web.ROSTER, roster)
        page = self.client.get('/')
        self.assertEqual(page.data.count(b'class="result"'), 214)
        self.assertIn(b'Known thermostats (214)', page.data)
        self.assertIn(b'02:00:00:00:00:d6', page.data)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_feed_matches_changed_ip_by_mac_and_preserves_snapshot(self):
        unit_mac = '02:00:00:00:00:05'
        logic.atomic_json(web.ROSTER, [{'thermostat_id': 'T105', 'api_name': '105 Tara',
                                        'mac_address': unit_mac, 'ip_address': '192.168.1.5'}])
        now = time.time()
        def handler(request):
            self.assertEqual(request.url.path, '/thermostats.json')
            return httpx.Response(200, json=[{'mac': '02-00-00-00-00-05', 'timestamp': now,
                'clientip': '192.168.1.6', 'state': 'Run', 'apname': 'Different AP'}])
        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        token = self.token()
        with patch.object(web.httpx, 'AsyncClient', side_effect=lambda **kw: real_client(transport=transport, **kw)):
            page = self.client.post('/feed-check', data={'csrf': token}, follow_redirects=True)
        for value in (b'Different AP', b'192.168.1.5', b'192.168.1.6', b'Pending verification'):
            self.assertIn(value, page.data)
        snapshot = logic.read_json(web.FEED_CHECK)
        with patch.object(web, 'get_feed', new_callable=AsyncMock, side_effect=TimeoutError()):
            page = self.client.post('/feed-check', data={'csrf': token}, follow_redirects=True)
        self.assertIn(b'Feed unreachable', page.data)
        self.assertEqual(logic.read_json(web.FEED_CHECK)['checked_at'], snapshot['checked_at'])
        self.assertEqual(logic.read_json(web.FEED_CHECK)['rows'], snapshot['rows'])

    def test_readiness_only_keeps_visible_fields(self):
        status = web.health()
        self.assertEqual(set(status), {'db', 'collector', 'desired'})

    def test_roster_name_check_uses_feed_ip_without_approval(self):
        mac = '02:00:00:00:00:05'
        logic.atomic_json(web.ROSTER, [{'thermostat_id': 'T506', 'api_name': '506 Tara',
                                       'mac_address': mac}])
        now = time.time()
        logic.atomic_json(web.FEED_CHECK, {'state': 'available', 'source_at': now, 'rows': {mac: {
            'ip': '192.168.1.6', 'source_at': now, 'state': 'Run', 'apname': 'Fixture AP'}}})
        token = self.token()
        with patch.object(web, 'fetch_info', new_callable=AsyncMock,
                          side_effect=[('506', {}, {}), ('603 Tara', {}, {})]) as fetch:
            for status in ('Verified', 'Name mismatch'):
                response = self.client.post('/verify', data={'csrf': token})
                self.assertEqual(response.json['checked'], 1)
                self.assertEqual(logic.read_json(web.VERIFICATION)['results'][mac]['status'], status)
                page = self.client.get('/').data
                self.assertIn(f'<strong>{status}</strong>'.encode(), page)
                self.assertEqual(b'name="mac" value="02:00:00:00:00:05"' in page, status == 'Verified')
            self.assertEqual(fetch.await_args.args[1], 'http://192.168.1.6/query/info')
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])

    def test_approval_requires_preview_and_confirmation(self):
        report = self.report()
        token = self.token()
        preview = self.client.post('/preview', data={'csrf': token, 'mac': report['results'][0]['mac_address']})
        self.assertIn(b'Review these proposals', preview.data)
        self.assertIn(b'T105', preview.data)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        form = {'csrf': token, 'confirmation': 'APPROVE', 'preview_token': self.preview_token(preview)}
        logic.set_desired('running')
        blocked = self.client.post('/approve', data=form)
        self.assertIn(b'Pause collection before changing inventory', blocked.data)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        logic.set_desired('paused')
        self.client.post('/approve', data=form)
        devices = logic.read_json(logic.INVENTORY)['devices']
        self.assertEqual([d['thermostat_id'] for d in devices], ['T105'])
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')
        self.assertTrue(list(logic.INVENTORY.parent.glob('devices.json.backup.*')))

    def test_bulk_verification_and_approval_survive_feed_outage(self):
        now = time.time()
        roster = []
        observations = {}
        for unit in range(1, 217):
            mac = f'02:00:00:00:00:{unit:02x}'
            roster.append({'thermostat_id': f'T{unit}', 'api_name': f'{unit} Tara',
                           'mac_address': mac})
            if unit <= 214:
                observations[mac] = {'ip': f'192.168.1.{unit}', 'source_at': now,
                                     'state': 'Run', 'apname': 'Fixture AP'}
        logic.atomic_json(web.ROSTER, roster)
        logic.atomic_json(web.FEED_CHECK, {'state': 'available', 'source_at': now,
                                         'rows': observations})
        token = self.token()

        async def reply(client, url, total, connect):
            unit = url.split('/')[2].split('.')[-1]
            return f'{unit} Tara', {}, {}

        with patch.object(web, 'fetch_info', side_effect=reply):
            verified = self.client.post('/verify', data={'csrf': token})
        self.assertEqual(verified.json['checked'], 216)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])

        logic.atomic_json(web.FEED_CHECK, {'state': 'unreachable', 'rows': observations})
        page = self.client.get('/')
        self.assertEqual(page.data.count(b'class="result"'), 216)
        self.assertEqual(page.data.count(b'type="checkbox" name="mac"'), 214)
        self.assertIn(b'<strong>Missing from current feed</strong>', page.data)
        self.assertIn(b'215 Tara', page.data)
        self.assertIn(b'02:00:00:00:00:d7', page.data)
        preview = self.client.post('/preview', data={'csrf': token, 'mac': list(observations)})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        saved = self.client.post('/approve', data={'csrf': token, 'confirmation': 'APPROVE',
                                 'preview_token': self.preview_token(preview)},
                                 follow_redirects=True)
        self.assertIn(b'Approved 214 selected proposals', saved.data)
        inventory = logic.read_json(logic.INVENTORY)
        self.assertTrue(inventory['approved_for_polling'])
        self.assertEqual({device['mac_address'] for device in inventory['devices']}, set(observations))
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_preview_without_selection_shows_error(self):
        self.report()
        response = self.client.post('/preview', data={'csrf': self.token()}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Select at least one eligible thermostat before previewing approvals.', response.data)
        self.assertIn(b'role="alert"', response.data)
        self.assertIn(b'<details class="results-disclosure" open>', response.data)

    def test_id_and_mac_conflicts_block_approval(self):
        old = {'thermostat_id': 'T105', 'unit': '105', 'building': 'Tara Apartments',
               'inventory_name': '105 Tara', 'url': 'http://192.168.1.10/query/info',
               'ip_address': '192.168.1.10', 'active': True,
               'mac_address': '02:00:00:00:00:09', 'expected_api_name': '105 Tara'}
        self.inventory['devices'] = [old]
        logic.atomic_json(logic.INVENTORY, self.inventory)
        report = self.report()
        with self.assertRaisesRegex(ValueError, 'another MAC'):
            logic.review_selected(report, [report['results'][0]['mac_address']])
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [old])

    def test_unit_query_only_reads_selected_endpoint(self):
        self.report()
        token = self.token()
        real_client = httpx.AsyncClient
        def reply(request):
            self.assertEqual(request.method, 'GET')
            self.assertEqual(str(request.url), 'http://192.168.236.47/query/sensors')
            return httpx.Response(200, json={'sensors': []})
        with patch.object(web.httpx, 'AsyncClient',
                          side_effect=lambda **kw: real_client(transport=httpx.MockTransport(reply), **kw)):
            form = {'csrf': token, 'mac': '02:00:00:00:00:05', 'query': 'sensors'}
            response = self.client.post('/unit-query', data=form)
            self.assertEqual(response.json['status'], 200)
            self.assertIn('"sensors": []', response.json['output'])
            self.assertEqual(self.client.post('/unit-query', data={**form, 'query': '/control'}).status_code, 400)
            roster = logic.read_json(web.ROSTER)
            roster[0].update(thermostat_id=None, api_name=None)
            logic.atomic_json(web.ROSTER, roster)
            self.assertIn(b'>Unconfirmed</button>', self.client.get('/').data)
            self.assertEqual(self.client.post('/unit-query', data=form).json['status'], 200)
            self.assertEqual(self.client.post('/unit-query', data={**form, 'mac': '02:00:00:00:00:09'}).status_code, 400)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])

    def test_start_gate_and_control_persistence(self):
        token = self.token()
        self.client.post('/control/running', data={'csrf': token})
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')
        logic.set_desired('running')
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'running')
        self.client.post('/control/paused', data={'csrf': token})
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_reading_deletion_requires_preview_and_confirmation(self):
        token = self.token()
        selection = {'mode': 'range', 'first': '2026-03-08', 'last': '2026-03-08'}
        with patch.object(web.readings, 'preview', return_value=[2, 99]), \
             patch.object(web.readings, 'delete', return_value=2) as delete:
            preview = self.client.post('/readings/delete-preview', data={'csrf': token, **selection})
            self.assertIn(b'2 saved readings', preview.data)
            self.assertIn(b'2026-03-08 through 2026-03-08', preview.data)
            self.assertIn(b'source=readings', preview.data)
            signed = preview.data.split(b'name="delete_token" value="', 1)[1].split(b'"', 1)[0].decode()
            form = {'csrf': token, 'delete_token': signed}
            self.client.post('/readings/delete', data={**form, 'confirmation': 'no'})
            self.client.post('/readings/delete', data={**form, 'delete_token': 'bad', 'confirmation': 'DELETE'})
            delete.assert_not_called()
            result = self.client.post('/readings/delete', data={**form, 'confirmation': 'DELETE'})
            self.assertIn('Deleted+2+saved+readings', result.location)
            delete.assert_called_once_with(selection, [2, 99])

    def test_supervisor_defaults_paused_and_remembers_intent(self):
        supervisor = importlib.import_module('supervisor')
        with patch.object(supervisor, 'CONTROL', logic.DESIRED):
            logic.DESIRED.unlink()
            self.assertEqual(supervisor.desired(), 'paused')
            logic.set_desired('running')
            self.assertEqual(supervisor.desired(), 'running')
            with patch.dict(os.environ, {'ENABLE_REAL_POLLING': 'NO'}):
                with patch.object(supervisor, 'INVENTORY', logic.INVENTORY):
                    self.assertIsNotNone(supervisor.approval_error())

    def test_supervisor_terminates_polling_child_on_pause(self):
        supervisor = importlib.import_module('supervisor')
        logic.set_desired('running')
        class Child:
            stopped = False
            def poll(self): return 0 if self.stopped else None
            def terminate(self): self.stopped = True
            def wait(self, timeout=None): return 0
        child = Child()
        sleeps = 0
        def step(_):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 1:
                logic.set_desired('paused')
            else:
                raise KeyboardInterrupt
        with patch.object(supervisor, 'CONTROL', logic.DESIRED), \
             patch.object(supervisor, 'STATUS', logic.STATUS), \
             patch.object(supervisor, 'INVENTORY', logic.INVENTORY), \
             patch.object(supervisor, 'approval_error', return_value=None), \
             patch.object(supervisor.subprocess, 'Popen', return_value=child) as launch, \
             patch.object(supervisor.signal, 'signal'), \
             patch.object(supervisor.time, 'sleep', side_effect=step):
            with self.assertRaises(KeyboardInterrupt):
                supervisor.main()
        launch.assert_called_once()
        self.assertTrue(child.stopped)
        self.assertFalse(logic.read_json(logic.STATUS)['polling'])


if __name__ == '__main__':
    unittest.main()
