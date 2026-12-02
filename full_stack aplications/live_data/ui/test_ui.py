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
        logic.REPORT.unlink(missing_ok=True)
        logic.STATUS.unlink(missing_ok=True)
        logic.PROGRESS.with_name('feed-check.json').unlink(missing_ok=True)
        self.client = web.app.test_client()

    def report(self, identity='T105', mac='02:00:00:00:00:05', name='105 Tara'):
        row = {'status': 'verified_proposal', 'thermostat_id': identity, 'unit': identity[1:],
               'mac_address': mac, 'ip_address': '192.168.236.47', 'apname': 'AP-1', 'api_name': name}
        report = {'generated_at': time.time(), 'inventory_sha256': logic.inventory_hash(), 'results': [row]}
        logic.atomic_json(logic.REPORT, report)
        return report

    def token(self):
        self.client.get('/')
        with self.client.session_transaction() as session:
            return session['csrf']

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
        self.assertIn(b'<summary>Verification results (', page.data)
        self.assertIn(b'<details class="results-disclosure">', page.data)
        self.assertIn(b'id="select-all-verified" disabled', page.data)
        self.assertNotIn(b'<style>', page.data)
        style = self.client.get('/static/style.css')
        script = self.client.get('/static/main.js')
        self.assertEqual(style.status_code, 200)
        self.assertEqual(script.status_code, 200)
        style.close()
        script.close()

    def test_select_all_is_available_only_for_verified_results(self):
        report = self.report()
        report['results'].append({'status': 'timeout', 'mac_address': '02:00:00:00:00:06',
                                  'ip_address': '192.168.1.6', 'apname': 'AP-2'})
        logic.atomic_json(logic.REPORT, report)
        page = self.client.get('/')
        self.assertIn(b'id="select-all-verified">Select all verified', page.data)
        self.assertEqual(page.data.count(b'type="checkbox" name="mac"'), 1)

    def test_feed_button_only_checks_feed(self):
        token = self.token()
        fake_feed = {'02:00:00:00:00:05': {'ip': '192.168.1.5'}}
        with patch.object(web, 'get_feed', new_callable=AsyncMock, return_value=(fake_feed, time.time())) as fetch:
            with patch.object(web, 'verify') as verify:
                response = self.client.post('/feed-check', data={'csrf': token}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Last successful check: 1 entries', response.data)
        with patch.object(web, 'get_feed', new_callable=AsyncMock, side_effect=TimeoutError()):
            failed = self.client.post('/feed-check', data={'csrf': token}, follow_redirects=True)
        self.assertIn(b'Feed unreachable', failed.data)
        self.assertIn(b'Last successful check: 1 entries', failed.data)
        self.assertIn(b'UTC', failed.data)
        fetch.assert_awaited_once()
        verify.assert_not_called()
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_readiness_only_keeps_visible_fields(self):
        status = web.health()
        self.assertEqual(set(status), {'db', 'collector', 'desired'})

    def test_approval_requires_preview_and_confirmation(self):
        report = self.report()
        token = self.token()
        preview = self.client.post('/preview', data={'csrf': token, 'mac': report['results'][0]['mac_address']})
        self.assertIn(b'Review these proposals', preview.data)
        self.assertIn(b'T105', preview.data)
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        self.client.post('/approve', data={'csrf': token, 'confirmation': 'APPROVE'})
        devices = logic.read_json(logic.INVENTORY)['devices']
        self.assertEqual([d['thermostat_id'] for d in devices], ['T105'])
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')
        self.assertTrue(list(logic.INVENTORY.parent.glob('devices.json.backup.*')))

    def test_preview_without_selection_shows_error(self):
        self.report()
        response = self.client.post('/preview', data={'csrf': self.token()}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Select at least one verified thermostat before previewing approvals.', response.data)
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

    def test_start_gate_and_control_persistence(self):
        token = self.token()
        self.client.post('/control/running', data={'csrf': token})
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')
        logic.set_desired('running')
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'running')
        self.client.post('/control/paused', data={'csrf': token})
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_verification_does_not_approve_or_poll(self):
        token = self.token()
        with patch.object(web, 'verification_job') as job:
            with patch.object(web.threading, 'Thread') as thread:
                self.client.post('/verify', data={'csrf': token})
                thread.return_value.start.assert_called_once()
        web.running = False
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

    def test_local_feed_and_thermostat_fixture(self):
        now = time.time()
        self.inventory['address_updates'] = {'feed_url': 'http://fixture.test/thermostats.json',
                                             'allowed_networks': ['127.0.0.0/8']}
        logic.atomic_json(logic.INVENTORY, self.inventory)
        def handler(request):
            if request.url.path == '/thermostats.json':
                return httpx.Response(200, json=[{'timestamp': now, 'mac': '02:00:00:00:00:05',
                    'clientip': '127.0.0.1', 'apname': 'AP-1', 'state': 'Run'}])
            return httpx.Response(200, json={'name': '105 Tara', 'spacetemp': 72.0,
                                              'mode': 2, 'state': 0})
        real_client = httpx.AsyncClient
        def fake_client(*args, **kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)
        with patch.object(web.httpx, 'AsyncClient', side_effect=fake_client):
            web.verification_job()
        report = logic.read_json(logic.REPORT)
        self.assertEqual(report['results'][0]['status'], 'verified_proposal')
        self.assertEqual(report['results'][0]['thermostat_id'], 'T105')
        self.assertEqual(logic.read_json(logic.INVENTORY)['devices'], [])
        self.assertEqual(logic.read_json(logic.DESIRED)['desired'], 'paused')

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
