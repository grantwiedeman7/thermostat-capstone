"""Local operator UI; all network checks require an explicit POST."""
import asyncio
import hmac
import os
import secrets
import threading
import ipaddress
import time
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import httpx
import psycopg
from flask import Flask, abort, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

from addresses import name_key, settings
from start import validate_live_inventory
from verify_candidates import fetch_feed, proposed_identity
from reliability import MAX_BODY, PollError, fetch_info
import logic
import readings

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
verification_lock = threading.Lock()
verification_progress = (0, 0)
FEED_CHECK = logic.CONTROL_DIR / "feed-check.json"
VERIFICATION = logic.CONTROL_DIR / "roster-verification.json"
ROSTER = logic.INVENTORY_DIR / "known-thermostats.json"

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

async def get_feed(inv):
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        return await fetch_feed(client, feed_options(inv))


def address_status():
    try:
        with psycopg.connect(connect_timeout=2) as db:
            return dict(db.execute("SELECT thermostat_id, payload FROM thermostat_address_status").fetchall())
    except psycopg.Error:
        return {}


def known_thermostats(inventory, snapshot, statuses, health):
    current = snapshot.get('rows', {})
    history = snapshot.get('last_seen', {})
    approved = {device['thermostat_id']: device for device in inventory.get('devices', [])}
    updates_enabled = (inventory.get('address_updates', {}).get('enabled') is True
                       and os.getenv('ENABLE_ADDRESS_UPDATES') == 'YES')
    rows = []
    for known in logic.read_json(ROSTER, []):
        row = dict(known)
        unit = row['thermostat_id']
        mac = row['mac_address']
        device = approved.get(unit, {})
        expected = row.get('api_name') or (device.get('expected_api_name') if device.get('mac_address') == mac else None)
        is_approved = (device.get('active', True) and device.get('mac_address') == mac
                       and expected and name_key(device.get('expected_api_name', '')) == name_key(expected))
        stored = statuses.get(unit, {}) if is_approved else {}
        if stored.get('identity') != [mac, device.get('expected_api_name')]:
            stored = {}
        observation = current.get(mac, {})
        last_seen = history.get(mac, {})
        accepted = stored.get('accepted_ip')
        previous = stored.get('previous_ip')
        last_ip = (accepted or previous or device.get('ip_address')) if is_approved else None
        last_ip = last_ip or row.get('ip_address')
        reported_ip = observation.get('ip')
        if status_current := stored.get('source_at', 0) >= snapshot.get('source_at', 0):
            candidate = stored.get('candidate_ip')
        else:
            candidate = reported_ip if reported_ip and reported_ip != last_ip else None
        state = 'Not checked yet'
        snapshot_time = snapshot.get('source_at', 0)
        if is_approved and updates_enabled and status_current and stored.get('dynamic'):
            outcome = stored.get('outcome', '')
            state = {
                'verified': 'Verified', 'timeout': 'Timed out',
                'connection_failure': 'Connection failed',
                'name_mismatch': 'Name mismatch',
                'missing': 'Missing from feed',
                'network_not_approved': 'Address outside approved network or inactive',
                'pending': 'Pending verification',
            }.get(outcome, outcome.replace('_', ' ').capitalize() or state)
            if outcome == 'name_mismatch' and stored.get('reported_name'):
                state += f" (expected {expected}, got {stored['reported_name']})"
        elif snapshot.get('state') == 'ambiguous':
            state = 'Ambiguous feed snapshot'
        elif snapshot_time:
            state = 'Unchanged' if reported_ip == last_ip and reported_ip else 'Missing from feed'
        if candidate and (not (stored.get('candidate_ip') == candidate and status_current and
                               stored.get('outcome') not in (None, 'pending'))
                          or not updates_enabled or health['collector'] != 'polling'):
            if not expected:
                state = 'Expected API name incomplete'
            elif not is_approved:
                state = 'Pending verification (polling approval required)'
            elif not updates_enabled:
                state = 'Pending verification (address updater disabled)'
            elif health['collector'] != 'polling':
                state = 'Pending verification (collector paused or unavailable)'
            else:
                state = 'Pending verification'
        if not unit:
            state = 'Unit pairing unconfirmed'
        elif not expected and not candidate:
            state = 'Expected API name incomplete'
        row.update(api_name=expected, last_ip=last_ip, candidate_ip=candidate,
                   last_seen=last_seen.get('source_at') or stored.get('last_seen'),
                   apname=last_seen.get('apname') or row.get('apname'),
                   address_status=state, approved=bool(is_approved))
        rows.append(row)
    return rows


def approval_report():
    """Use the saved endpoint verification as the source of approval proposals."""
    inv = config()
    opts = feed_options(inv)
    networks = [ipaddress.ip_network(network) for network in opts['allowed_networks']]
    existing_ids = {device['thermostat_id'] for device in inv['devices']}
    existing_macs = {(device.get('mac_address') or '').lower() for device in inv['devices']}
    verification = logic.read_json(VERIFICATION, {})
    checked_at = verification.get('checked_at', 0)
    if time.time() - checked_at > 3600:
        raise ValueError('Run Verify Thermostats before approving devices.')
    verified_results = verification.get('results', {})
    proposals = []
    for row in logic.read_json(ROSTER, []):
        if row.get('thermostat_id') in existing_ids or row['mac_address'] in existing_macs:
            continue
        checked = verified_results.get(row['mac_address'], {})
        if (not row.get('thermostat_id') or not row.get('api_name')
                or checked.get('status') != 'Verified'
                or checked.get('unit') != row['thermostat_id']
                or checked.get('expected') != row['api_name']):
            continue
        address = ipaddress.IPv4Address(checked['ip'])
        if any(address in network for network in networks):
            proposals.append({**row, 'status': 'verified_proposal',
                              'ip_address': str(address),
                              'apname': checked.get('apname') or row.get('apname') or ''})
    return {'generated_at': checked_at, 'inventory_sha256': logic.inventory_hash(),
            'results': proposals}


def approval_digest(report):
    return sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()


def approval_signer():
    return URLSafeTimedSerializer(app.secret_key, salt='v3-inventory-approval')


def format_timestamp(timestamp):
    if not timestamp:
        return ''
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')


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
    snapshot = logic.read_json(FEED_CHECK, {})
    inventory = logic.read_json(logic.INVENTORY, {})
    current_health = health()
    rows = known_thermostats(inventory, snapshot, address_status(), current_health)
    verification = logic.read_json(VERIFICATION, {})
    for row in rows:
        checked = verification.get('results', {}).get(row['mac_address'], {})
        if checked.get('unit') == row['thermostat_id'] and checked.get('expected') == row.get('api_name'):
            row['verification_status'] = checked.get('status')
            row['verified_ip'] = checked.get('ip')
            row['reported_name'] = checked.get('reported')
    try:
        eligible_macs = {row['mac_address'] for row in approval_report()['results']}
        approval_message = 'No newly verified units are eligible for approval.'
    except ValueError as exc:
        eligible_macs = set()
        approval_message = str(exc)
    return render_template('index.html', csrf=csrf(), rows=rows, health=current_health,
                           snapshot=snapshot, format_timestamp=format_timestamp,
                           deletion_enabled=bool(os.getenv("READINGS_DELETE_PASSWORD")),
                           delete_form={key: request.args.get(key, "") for key in ("mode", "first", "last")},
                           verification=verification, approval_message=approval_message,
                           eligible_macs=eligible_macs, grafana_port=os.getenv('GRAFANA_PORT', '3004'),
                           message=request.args.get('message', '')[:200], error=request.args.get('error') == '1',
                           preview_error=request.args.get('source') == 'preview')


async def verify_roster(roster, observations, opts):
    networks = [ipaddress.ip_network(network) for network in opts['allowed_networks']]
    slots = asyncio.Semaphore(24)

    async def check(client, mac):
        row = roster[mac]
        expected = row.get('api_name')
        result = {'unit': row.get('thermostat_id'), 'mac': mac, 'expected': expected}
        observation = observations.get(mac)
        if not observation or time.time() - observation['source_at'] > opts['freshness_seconds']:
            return {**result, 'status': 'Missing from current feed'}
        address = ipaddress.ip_address(observation['ip'])
        result['ip'] = str(address)
        result['source_at'] = observation['source_at']
        result['apname'] = observation.get('apname')
        if address.version != 4 or observation['state'] != 'Run' or not any(address in net for net in networks):
            return {**result, 'status': 'Address not eligible for verification'}
        try:
            async with slots:
                name, _, _ = await fetch_info(client, f'http://{address}/query/info', 4, 2)
        except PollError as exc:
            labels = {'timeout': 'Timed out', 'network_error': 'Could not connect',
                      'parse_error': 'Invalid API response'}
            status = labels.get(exc.outcome, exc.outcome.replace('_', ' ').upper()
                                if exc.outcome.startswith('http_') else 'Request failed')
            return {**result, 'status': status}
        if not row.get('thermostat_id') or not expected:
            status = 'Responded; identity unconfirmed'
        else:
            status = 'Verified' if name_key(name) == name_key(expected) else 'Name mismatch'
        return {**result, 'reported': name, 'status': status}

    async def check_and_count(client, mac):
        global verification_progress
        result = await check(client, mac)
        done, total = verification_progress
        verification_progress = (done + 1, total)
        return result

    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        checks = await asyncio.gather(*(check_and_count(client, mac) for mac in roster))
        return dict(zip(roster, checks))


@app.post('/verify')
def verify_units():
    global verification_progress
    roster = {row['mac_address']: row for row in logic.read_json(ROSTER, [])}
    if not roster:
        return {'error': 'No devices in the roster.'}, 400
    snapshot = logic.read_json(FEED_CHECK, {})
    if snapshot.get('state') != 'available':
        return {'error': 'Run Check Addresses in Readiness to get a current feed snapshot.'}, 409
    if not verification_lock.acquire(blocking=False):
        return {'error': 'A verification check is already running.'}, 409
    verification_progress = (0, len(roster))
    try:
        opts = feed_options(config())
        checked_at = time.time()
        results = asyncio.run(verify_roster(roster, snapshot.get('rows', {}), opts))
        with lock:
            logic.atomic_json(VERIFICATION, {'checked_at': checked_at, 'results': results})
    except (ValueError, KeyError):
        return {'error': 'The feed snapshot or collector configuration is invalid. Run Check Addresses again.'}, 400
    finally:
        verification_lock.release()
    return {'checked': len(results)}


UNIT_QUERIES = {'api': '/', 'info': '/query/info', 'sensors': '/query/sensors',
                'runtimes': '/query/runtimes', 'alerts': '/query/alerts'}


@app.post('/unit-name')
def edit_unit_name():
    mac = request.form.get('mac', '')
    name = request.form.get('api_name', '').strip()
    identity = proposed_identity(name) if len(name) <= 256 else None
    try:
        if not identity:
            raise ValueError('Enter a unit number or API name such as 406 Tara.')
        with lock:
            rows = logic.read_json(ROSTER, [])
            row = next((item for item in rows if item['mac_address'] == mac), None)
            if row is None:
                raise ValueError('Device is no longer in the roster.')
            unit = identity['thermostat_id']
            if row.get('thermostat_id') and row['thermostat_id'] != unit:
                raise ValueError('Changing an existing unit number requires a roster correction.')
            if any(item is not row and item.get('thermostat_id') == unit for item in rows):
                raise ValueError(f'{unit} is already paired to another MAC.')
            for device in config()['devices']:
                device_mac = (device.get('mac_address') or '').lower()
                if device_mac == mac or device['thermostat_id'] == unit:
                    if (device_mac != mac or device['thermostat_id'] != unit
                            or name_key(device.get('expected_api_name') or '') != name_key(name)):
                        raise ValueError('That pairing conflicts with the approved inventory.')
            row.update(thermostat_id=unit, api_name=name)
            logic.atomic_json(ROSTER, rows)
    except ValueError as exc:
        return redirect(url_for('index', unit_mac=mac, message=str(exc), error=1))
    except OSError:
        app.logger.exception('Could not save roster name')
        return redirect(url_for('index', unit_mac=mac, message='Could not save the roster name.', error=1))
    return redirect(url_for('index', unit_mac=mac, message=f'Saved unit name for {unit}.'))


@app.post('/unit-query')
def unit_query():
    mac = request.form.get('mac')
    path = UNIT_QUERIES.get(request.form.get('query'))
    if path is None or not any(row['mac_address'] == mac
                               for row in logic.read_json(ROSTER, [])):
        return {'error': 'Choose a device from the roster and a listed query.'}, 400
    snapshot = logic.read_json(FEED_CHECK, {})
    row = snapshot.get('rows', {}).get(mac)
    try:
        opts = feed_options(config())
        if (snapshot.get('state') != 'available' or not row or row.get('state') != 'Run'
                or time.time() - row['source_at'] > opts['freshness_seconds']):
            return {'error': 'No current IP for this unit. Run Check Addresses in Readiness.'}, 409
        address = ipaddress.IPv4Address(row['ip'])
        if not any(address in ipaddress.ip_network(net) for net in opts['allowed_networks']):
            return {'error': 'The unit IP is outside the approved thermostat networks.'}, 400
    except (ValueError, KeyError, TypeError):
        return {'error': 'The saved address or collector configuration is invalid.'}, 400

    async def query():
        async with asyncio.timeout(5):
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                         timeout=httpx.Timeout(5, connect=2)) as client:
                async with client.stream('GET', f'http://{address}{path}') as response:
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > MAX_BODY:
                            return {'error': 'Response exceeded the size limit.'}, 502
                        body.extend(chunk)
                    try:
                        output = json.dumps(json.loads(body), indent=2, ensure_ascii=False)
                    except (ValueError, UnicodeError):
                        output = body.decode('utf-8', errors='replace')
                    return {'status': response.status_code, 'ip': str(address),
                            'path': path, 'output': output}, 200
    try:
        return asyncio.run(query())
    except (TimeoutError, httpx.TimeoutException):
        return {'error': 'The query timed out.'}, 504
    except httpx.RequestError:
        return {'error': 'Could not connect to the thermostat.'}, 502


@app.get('/verify-progress')
def verify_progress():
    done, total = verification_progress
    return {'done': done, 'total': total, 'running': verification_lock.locked()}


@app.post('/feed-check')
def feed_check():
    with lock:
        snapshot = logic.read_json(FEED_CHECK, {})
        try:
            feed, source_at = asyncio.run(get_feed(config()))
            if source_at < snapshot.get('source_at', 0):
                raise ValueError('out-of-order feed')
            known_macs = {row['mac_address'] for row in logic.read_json(ROSTER, [])}
            matched = {mac: row for mac, row in feed.items() if mac in known_macs}
            if source_at == snapshot.get('source_at') and matched != snapshot.get('rows'):
                raise ValueError('conflicting snapshot with same timestamp')
        except (ValueError, httpx.HTTPError, TimeoutError) as exc:
            detail = str(exc)[:160]
            ambiguous = 'conflicting' in detail or 'duplicate' in detail
            snapshot.update(state='ambiguous' if ambiguous else 'unreachable', error=detail)
            logic.atomic_json(FEED_CHECK, snapshot)
            return redirect(url_for('index', message='Ambiguous feed snapshot' if ambiguous else 'Feed unreachable', error=1))
        history = {**snapshot.get('last_seen', {}), **matched}
        snapshot = dict(state='available', checked_at=time.time(), source_at=source_at,
                        count=len(feed), rows=matched, last_seen=history)
        logic.atomic_json(FEED_CHECK, snapshot)
    return redirect(url_for('index', message=f'Found addresses for {len(matched)} of {len(known_macs)} known thermostats'))


@app.post('/preview')
def preview():
    try:
        selected = request.form.getlist('mac')
        if not selected:
            raise ValueError('Select at least one eligible thermostat before previewing approvals.')
        with lock:
            report = approval_report()
            changes = logic.review_selected(report, selected)
        preview_token = approval_signer().dumps({
            'selected': selected, 'digest': approval_digest(report), 'csrf': csrf(),
        })
        return render_template('approval.html', changes=changes, csrf=csrf(),
                               preview_token=preview_token)
    except (ValueError, KeyError) as exc:
        return redirect(url_for('index', message=str(exc), error=1, source='preview'))

@app.post('/approve')
def approve():
    preview_token = request.form.get('preview_token', '')
    changes = []
    try:
        pending = approval_signer().loads(preview_token, max_age=3600)
        if pending['csrf'] != csrf():
            raise ValueError('The preview belongs to another session. Preview the approvals again.')
        with lock:
            report = approval_report()
            if approval_digest(report) != pending['digest']:
                raise ValueError('Verification, inventory, or roster changed. Preview the approvals again.')
            changes = logic.review_selected(report, pending['selected'])
            if request.form.get('confirmation') != 'APPROVE':
                raise ValueError('Type APPROVE to confirm.')
            changes = logic.approve(report, pending['selected'])
        return redirect(url_for('index', message=f'Approved {len(changes)} selected proposals; collection remains paused'))
    except BadSignature:
        error = 'The approval preview expired or is missing. Open a fresh preview in Known Thermostats.'
    except (ValueError, KeyError) as exc:
        error = str(exc)
    except OSError as exc:
        app.logger.exception('Failed to save approved inventory')
        error = f'Could not save inventory/devices.json: {exc.strerror or type(exc).__name__}.'
    return render_template('approval.html', changes=changes, csrf=csrf(),
                           preview_token=preview_token, approval_error=error), 400

@app.get('/readings/storage')
def reading_storage():
    try:
        return readings.storage(), 200
    except psycopg.Error:
        app.logger.exception('Could not read thermostat storage')
        return {'error': 'Reading storage is temporarily unavailable.'}, 503


def deletion_signer():
    return URLSafeTimedSerializer(app.secret_key, salt='v3-delete-readings')


def return_to_collection(selected, message='', error=False):
    return redirect(url_for('index', source='readings', message=message,
                            error=1 if error else 0, **selected))


@app.post('/readings/delete-preview')
def preview_reading_deletion():
    selected = {key: request.form.get(key, '') for key in ('mode', 'first', 'last')}
    try:
        selected = readings.selection(selected)
        fingerprint = readings.preview(selected)
        if not any(fingerprint[::2]):
            return return_to_collection(selected, 'There are no readings or poll records in that selection.')
        token = deletion_signer().dumps({'selection': selected, 'fingerprint': fingerprint, 'csrf': csrf()})
        return render_template('delete_readings.html', selected=selected, count=fingerprint[0], attempts=fingerprint[2], status_count=fingerprint[4],
                               delete_token=token, csrf=csrf())
    except ValueError as exc:
        return return_to_collection(selected, str(exc), error=True)
    except psycopg.Error:
        app.logger.exception('Could not preview reading deletion')
        return return_to_collection(selected, 'Could not preview reading deletion.', error=True)


@app.post('/readings/delete')
def confirm_reading_deletion():
    try:
        pending = deletion_signer().loads(request.form.get('delete_token', ''), max_age=900)
        if pending['csrf'] != csrf():
            raise BadSignature('Preview belongs to a different session')
    except BadSignature:
        return return_to_collection({}, 'Deletion preview expired. Make a new preview.', error=True)
    selected = pending['selection']
    if request.form.get('confirmation') != 'DELETE':
        return return_to_collection(selected, 'Type DELETE in the confirmation box to delete readings.', error=True)
    try:
        with lock:
            count = readings.delete(selected, pending['fingerprint'])
    except ValueError as exc:
        return return_to_collection(selected, str(exc), error=True)
    except (OSError, psycopg.Error):
        app.logger.exception('Could not delete thermostat readings')
        return return_to_collection(selected, 'Could not delete readings. Check the database setup and UI logs.', error=True)
    return return_to_collection(selected, f'Deleted {count:,} saved readings, {pending["fingerprint"][2]:,} poll attempts, and {pending["fingerprint"][4]:,} collector status summaries. Collection remains paused.')


@app.post('/control/<value>')
def control(value):
    if value not in ('running','paused'):
        abort(404)
    try:
        with lock:
            if value == 'running':
                validate_live_inventory(logic.INVENTORY)
            logic.set_desired(value)
        return redirect(url_for('index', message='Collection '+('start requested' if value=='running' else 'pause requested')))
    except (ValueError, OSError) as exc:
        return redirect(url_for('index', message=str(exc)[:180], error=1))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080, debug=False, threaded=True)
