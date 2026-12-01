"""Inventory approval and persistent collector control."""
import hashlib
import json
import os
import time
from pathlib import Path
from reliability import load_config
from addresses import name_key

INVENTORY_DIR = Path(os.getenv('V3_INVENTORY_DIR', '/inventory'))
CONTROL_DIR = Path(os.getenv('V3_CONTROL_DIR', '/control'))
INVENTORY = INVENTORY_DIR / 'devices.json'
REPORT = INVENTORY_DIR / 'verification-report.json'
DESIRED = CONTROL_DIR / 'desired.json'
STATUS = CONTROL_DIR / 'collector-status.json'
PROGRESS = CONTROL_DIR / 'verification-progress.json'

def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.new')
    with temp.open('w', encoding='utf-8') as handle:
        json.dump(value, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)

def atomic_bytes(path, value):
    temp = path.with_name(path.name + '.new')
    with temp.open('wb') as handle:
        handle.write(value)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)

def inventory_hash():
    return hashlib.sha256(INVENTORY.read_bytes()).hexdigest() if INVENTORY.exists() else None

def eligible(report):
    return [r for r in report.get('results', []) if r.get('status') == 'verified_proposal']

def review_selected(report, selected):
    if not selected or len(selected) != len(set(selected)):
        raise ValueError('Select each verified MAC once')
    available = {r['mac_address']: r for r in eligible(report)}
    if any(mac not in available for mac in selected):
        raise ValueError('Selection is not in the current verified report')
    rows = [available[mac] for mac in selected]
    if len({r['thermostat_id'] for r in rows}) != len(rows):
        raise ValueError('Selected devices have duplicate unit IDs')
    inventory = read_json(INVENTORY)
    if not isinstance(inventory, dict) or not isinstance(inventory.get('devices'), list):
        raise ValueError('Existing inventory is invalid')
    by_id = {d['thermostat_id']: d for d in inventory['devices']}
    by_mac = {d.get('mac_address', '').lower(): d for d in inventory['devices'] if d.get('mac_address')}
    changes = []
    for row in rows:
        identity, mac = row['thermostat_id'], row['mac_address'].lower()
        if identity in by_id and by_id[identity].get('mac_address', '').lower() != mac:
            raise ValueError(f'{identity} already belongs to another MAC')
        if identity in by_id and name_key(by_id[identity].get('expected_api_name', '')) != name_key(row['api_name']):
            raise ValueError(f'{identity} API name differs from approved identity')
        if mac in by_mac and by_mac[mac]['thermostat_id'] != identity:
            raise ValueError(f'{mac} already belongs to another device')
        changes.append({'thermostat_id': identity, 'api_name': row['api_name'],
                        'mac_address': mac, 'ip_address': row['ip_address'],
                        'apname': row['apname'], 'action': 'keep' if identity in by_id else 'add'})
    return changes

def approve(report, selected):
    if report.get('inventory_sha256') != inventory_hash() or time.time() - report.get('generated_at', 0) > 3600:
        raise ValueError('Verification is stale; run it again')
    if read_json(STATUS, {}).get('polling') or read_json(DESIRED, {}).get('desired') == 'running':
        raise ValueError('Pause collection before changing inventory')
    changes = review_selected(report, selected)
    inventory = read_json(INVENTORY)
    by_id = {d['thermostat_id']: d for d in inventory['devices']}
    for c in changes:
        if c['action'] == 'keep':
            continue
        identity = c['thermostat_id']
        by_id[identity] = {'thermostat_id': identity, 'inventory_name': c['api_name'],
                           'building': 'Tara Apartments', 'unit': identity[1:],
                           'url': f"http://{c['ip_address']}/query/info",
                           'ip_address': c['ip_address'], 'active': True,
                           'mac_address': c['mac_address'], 'expected_api_name': c['api_name']}
    inventory['devices'] = list(by_id.values())
    inventory['approved_for_polling'] = True
    temp = INVENTORY.with_name('devices.json.pending')
    atomic_json(temp, inventory)
    try:
        load_config(temp)
        if INVENTORY.exists():
            atomic_bytes(INVENTORY.with_name(f'devices.json.backup.{time.time_ns()}'), INVENTORY.read_bytes())
        os.replace(temp, INVENTORY)
    finally:
        temp.unlink(missing_ok=True)
    return changes

def set_desired(value):
    if value not in ('running', 'paused'):
        raise ValueError('Invalid state')
    atomic_json(DESIRED, {'desired': value, 'updated_at': time.time()})
