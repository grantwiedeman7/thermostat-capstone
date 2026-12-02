"""Local operator UI; all network checks require an explicit POST."""
import asyncio
import hmac
import ipaddress
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg
from flask import Flask, abort, redirect, render_template, request, session, url_for

from addresses import settings
from start import validate_live_inventory
from verify_candidates import fetch_feed, verify
import logic

app = Flask(__name__)
SECRET = Path(os.getenv('V3_CONTROL_DIR', '/control')) / 'ui-secret'
SECRET.parent.mkdir(parents=True, exist_ok=True)
if not SECRET.exists():
    SECRET.write_bytes(os.urandom(32))
    os.chmod(SECRET, 0o600)
app.secret_key = SECRET.read_bytes()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Strict',
    TEMPLATES_AUTO_RELOAD=os.getenv('UI_TEMPLATE_RELOAD') == 'YES',
    SEND_FILE_MAX_AGE_DEFAULT=0 if os.getenv('UI_TEMPLATE_RELOAD') == 'YES' else None,
)
lock = threading.Lock()
running = False

def csrf():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']

@app.before_request
def protect():
    if request.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
        abort(403)
    if request.method == 'POST':
        if not session.get('csrf') or not request.form.get('csrf') or not hmac.compare_digest(request.form['csrf'], session['csrf']):
            abort(403)
        origin = request.headers.get('Origin')
        if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
            abort(403)

def config():
    inv = logic.read_json(logic.INVENTORY)
    if not isinstance(inv, dict) or not isinstance(inv.get('devices'), list):
        raise ValueError('Create inventory/devices.json from inventory/devices.example.json')
    return inv

def feed_options(inv):
    return settings({'devices': inv['devices'], 'address_updates': inv.get('address_updates', {})})

def feed_check_status(count=None, *, failed=False):
    path = logic.PROGRESS.with_name('feed-check.json')
    with lock:
        status = logic.read_json(path, {})
        previous = logic.read_json(logic.PROGRESS, {}).get('feed_status', '')
        if 'count' not in status and previous.endswith(' entries received'):
            legacy_count = previous.removesuffix(' entries received')
            if legacy_count.isdecimal():
                status['count'] = int(legacy_count)
        if failed or count is not None:
            status['state'] = 'unreachable' if failed else 'available'
            if not failed:
                status['count'] = count
                status['checked_at'] = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
            logic.atomic_json(path, status)
        return status

async def get_feed(inv):
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        feed, source_at = await fetch_feed(client, feed_options(inv))
    return feed, source_at

def verification_job():
    global running
    try:
        inv = config()
        raw_hash = logic.inventory_hash()
        opts = feed_options(inv)
        async def run():
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                try:
                    feed, source = await fetch_feed(client, opts)
                except Exception:
                    feed_check_status(failed=True)
                    raise
                feed_check_status(len(feed))
                logic.atomic_json(logic.PROGRESS, {'state':'verifying','done':0,'total':len(feed),'feed_status':f'{len(feed)} entries received'})
                def progress(done,total,row):
                    logic.atomic_json(logic.PROGRESS, {'state':'verifying','done':done,'total':total,'feed_status':f'{len(feed)} entries received'})
                results = await verify(feed, inv['devices'], client=client, progress=progress,
                                       allowed_networks=opts['allowed_networks'])
                return source, results
        source, results = asyncio.run(run())
        if raw_hash != logic.inventory_hash():
            raise ValueError('Inventory changed during verification; run again')
        logic.atomic_json(logic.REPORT, {'source_at':source,'generated_at':time.time(),'inventory_sha256':raw_hash,'results':results})
        logic.atomic_json(logic.PROGRESS, {'state':'complete','done':len(results),'total':len(results),'feed_status':f'{len(results)} candidates checked','finished_at':time.time()})
    except Exception as exc:
        logic.atomic_json(logic.PROGRESS, {'state':'failed','error':str(exc)[:200]})
    finally:
        with lock:
            running = False

def health():
    status = logic.read_json(logic.STATUS, {})
    desired = logic.read_json(logic.DESIRED, {}).get('desired', 'paused')
    recent = time.time() - status.get('updated_at', 0) < 10
    result = {'desired': desired,
              'collector': ('polling' if status.get('polling') else 'paused') if recent else 'supervisor unavailable',
              'db': 'unavailable'}
    if status.get('approval_error'):
        result['collector'] += f" ({status['approval_error']})"
    try:
        with psycopg.connect(connect_timeout=2) as db:
            db.execute('SELECT 1')
        result['db'] = 'available'
    except Exception as exc:
        result['db'] = type(exc).__name__
    return result

@app.get('/')
def index():
    report = logic.read_json(logic.REPORT, {})
    return render_template('index.html', csrf=csrf(), rows=report.get('results', []),
                                  health=health(), progress=logic.read_json(logic.PROGRESS, {}),
                                  feed_check_status=feed_check_status(),
                                  grafana_port=os.getenv('GRAFANA_PORT', '3004'),
                                  message=request.args.get('message','')[:200], error=request.args.get('error')=='1',
                                  preview_error=request.args.get('source')=='preview' and request.args.get('error')=='1')

@app.get('/progress')
def progress_status():
    return logic.read_json(logic.PROGRESS, {})

@app.post('/feed-check')
def feed_check():
    try:
        feed, _ = asyncio.run(get_feed(config()))
        feed_check_status(len(feed))
        return redirect(url_for('index', message=f'Thermostat Address Feed Available: {len(feed)} entries'))
    except Exception as exc:
        feed_check_status(failed=True)
        return redirect(url_for('index', message=str(exc)[:180] or 'Thermostat address feed could not be reached.', error=1))

@app.post('/verify')
def start_verify():
    global running
    with lock:
        if running:
            return redirect(url_for('index', message='Verification already running', error=1))
        running = True
    logic.atomic_json(logic.PROGRESS, {'state':'starting','done':0,'total':0})
    threading.Thread(target=verification_job, daemon=True).start()
    return redirect(url_for('index', message='Verification started'))

@app.post('/test-connection')
def test_connection():
    rows = logic.read_json(logic.REPORT, {}).get('results', [])
    index = request.form.get('row', type=int)
    if index is None or not 0 <= index < len(rows):
        return {'message': 'Result unavailable. Refresh the page.'}, 400
    row = rows[index]
    if row.get('ip_address') != request.form.get('ip'):
        return {'message': 'Result changed. Refresh the page.'}, 409
    try:
        address = ipaddress.IPv4Address(row['ip_address'])
        networks = feed_options(config())['allowed_networks']
        if not any(address in ipaddress.ip_network(network) for network in networks):
            return {'message': 'IP outside the approved thermostat networks.'}, 400
    except (ValueError, KeyError, TypeError):
        return {'message': 'Invalid IP or thermostat network configuration.'}, 400
    try:
        with httpx.Client(follow_redirects=False, trust_env=False, timeout=httpx.Timeout(4, connect=2)) as client:
            with client.stream('GET', f'http://{address}/query/info') as response:
                if response.status_code == 200:
                    return {'message': 'Connected', 'status': 'success'}
                return {'message': f'Responded with HTTP {response.status_code}', 'status': 'error'}
    except httpx.TimeoutException:
        return {'message': 'No response (timed out)', 'status': 'error'}
    except httpx.RequestError:
        return {'message': 'Could not connect', 'status': 'error'}

@app.post('/preview')
def preview():
    try:
        selected = request.form.getlist('mac')
        if not selected:
            raise ValueError('Select at least one verified thermostat before previewing approvals.')
        report = logic.read_json(logic.REPORT, {})
        if report.get('inventory_sha256') != logic.inventory_hash():
            raise ValueError('Inventory changed; verify again')
        changes = logic.review_selected(report, selected)
        session['approval_selection'] = selected
        session['approval_report_at'] = report.get('generated_at')
        return render_template('approval.html', changes=changes, csrf=csrf())
    except (ValueError, KeyError) as exc:
        return redirect(url_for('index', message=str(exc), error=1, source='preview'))

@app.post('/approve')
def approve():
    try:
        if request.form.get('confirmation') != 'APPROVE':
            raise ValueError('Type APPROVE to confirm')
        report = logic.read_json(logic.REPORT, {})
        if report.get('generated_at') != session.get('approval_report_at'):
            raise ValueError('Report changed; review again')
        changes = logic.approve(report, session.pop('approval_selection', []))
        return redirect(url_for('index', message=f'Approved {len(changes)} selected proposals; collection remains paused'))
    except (ValueError, KeyError) as exc:
        return redirect(url_for('index', message=str(exc), error=1))

@app.post('/control/<value>')
def control(value):
    if value not in ('running','paused'):
        abort(404)
    try:
        if value == 'running':
            validate_live_inventory(logic.INVENTORY)
        logic.set_desired(value)
        return redirect(url_for('index', message='Collection '+('start requested' if value=='running' else 'pause requested')))
    except (ValueError, OSError) as exc:
        return redirect(url_for('index', message=str(exc)[:180], error=1))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080, debug=False, threaded=True)
