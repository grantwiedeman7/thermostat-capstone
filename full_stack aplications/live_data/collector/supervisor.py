"""Keep polling paused until local UI requests it and approval gates pass."""
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from start import validate_live_inventory

CONTROL = Path('/control/desired.json')
STATUS = Path('/control/collector-status.json')
INVENTORY = Path('/inventory/devices.json')


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.new')
    temp.write_text(json.dumps(data), encoding='utf-8')
    os.replace(temp, path)


def desired():
    try:
        value = json.loads(CONTROL.read_text(encoding='utf-8'))
        return value['desired'] if value['desired'] in ('paused', 'running') else 'paused'
    except (OSError, ValueError, KeyError, TypeError):
        return 'paused'


def inventory_digest():
    try:
        return hashlib.sha256(INVENTORY.read_bytes()).hexdigest()
    except OSError:
        return None


def approval_error():
    try:
        validate_live_inventory(INVENTORY)
        return None
    except (ValueError, OSError) as exc:
        return str(exc)[:256]


def main():
    CONTROL.parent.mkdir(parents=True, exist_ok=True)
    if not CONTROL.exists():
        atomic_json(CONTROL, {'desired': 'paused', 'updated_at': time.time()})
    child = None
    digest = None
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not stopping:
            with CONTROL.with_name('reading-maintenance.lock').open('a') as gate:
                fcntl.flock(gate, fcntl.LOCK_EX)
                request = desired()
                current_digest = inventory_digest()
                error = approval_error() if request == 'running' else None
                if child and (request != 'running' or error or current_digest != digest or child.poll() is not None):
                    if child.poll() is None:
                        child.terminate()
                        try:
                            child.wait(timeout=45)
                        except subprocess.TimeoutExpired:
                            child.kill(); child.wait()
                    child = None
                if request == 'running' and not error and child is None:
                    digest = current_digest
                    child = subprocess.Popen([sys.executable, '-u', '/app/start.py'])
                atomic_json(STATUS, {'desired': request, 'polling': bool(child and child.poll() is None),
                                     'reading_maintenance': 1, 'approval_error': error, 'updated_at': time.time(),
                                     'inventory_sha256': digest if child else None})
            time.sleep(1)
    finally:
        if child and child.poll() is None:
            child.terminate()
            try: child.wait(timeout=45)
            except subprocess.TimeoutExpired: child.kill(); child.wait()
        atomic_json(STATUS, {'desired': desired(), 'polling': False, 'updated_at': time.time()})


if __name__ == '__main__':
    main()
