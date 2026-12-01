"""Read-only MAC/IP discovery and API-name identity proposals."""
import asyncio
import hashlib
import ipaddress
import json
import re
import sys
import time
from pathlib import Path
import httpx
from addresses import DEFAULTS, parse_feed
from reliability import MAX_BODY, parse_info

NAME = re.compile(r'([1-9][0-9]{0,4})(?:\s+Tara)?', re.I)

def proposed_identity(name):
    match = NAME.fullmatch(' '.join(name.split())) if isinstance(name, str) else None
    return {'thermostat_id': 'T' + match.group(1), 'unit': match.group(1)} if match else None

def mark_conflicts(results, approved):
    ids = {}
    for row in results:
        if row['status'] == 'verified_proposal': ids.setdefault(row['thermostat_id'], []).append(row)
    old_ids = {d['thermostat_id']: d.get('mac_address', '').lower() for d in approved}
    old_macs = {d.get('mac_address', '').lower(): d['thermostat_id'] for d in approved if d.get('mac_address')}
    for row in results:
        if row['status'] != 'verified_proposal': continue
        identity, mac = row['thermostat_id'], row['mac_address']
        if len(ids[identity]) > 1 or (identity in old_ids and old_ids[identity] != mac) or (mac in old_macs and old_macs[mac] != identity):
            row.update(status='identity_conflict', detail='duplicate proposed ID or approved inventory conflict')
    return results

async def check_one(client, semaphore, row, timeout=4, connect=2, allowed_networks=('192.168.0.0/16',)):
    result = dict(mac_address=row['mac'], ip_address=row['ip'], apname=row['apname'],
                  source_at=row['source_at'], api_name=None, thermostat_id=None, unit=None,
                  status=None, detail=None)
    if row['state'].casefold() != 'run':
        result.update(status='connection_failure', detail='feed state is not Run'); return result
    if not any(ipaddress.ip_address(row['ip']) in ipaddress.ip_network(network) for network in allowed_networks):
        result.update(status='invalid_response', detail='IP outside approved thermostat network'); return result
    async with semaphore:
        try:
            async with client.stream('GET', f"http://{row['ip']}/query/info", timeout=httpx.Timeout(timeout, connect=connect)) as response:
                if response.status_code != 200:
                    result.update(status='http_error', detail=f'HTTP {response.status_code}'); return result
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BODY:
                        result.update(status='invalid_response', detail='response too large'); return result
            try: name, values, fields = parse_info(json.loads(body))
            except (ValueError, UnicodeError) as exc:
                result.update(status='invalid_response', detail=(str(exc) + '; response=' + body[:160].decode('utf-8', 'replace'))[:256]); return result
            result['api_name'] = name
            result['fields'] = values
            identity = proposed_identity(name)
            if identity: result.update(identity); result['status'] = 'verified_proposal'
            else: result.update(status='unclear_name', detail='API name does not match NUMBER or NUMBER Tara')
        except httpx.TimeoutException: result.update(status='timeout', detail='request timed out')
        except httpx.RequestError as exc: result.update(status='connection_failure', detail=type(exc).__name__)
    return result

async def verify(feed, approved, timeout=4, connect=2, workers=24, client=None, progress=None, allowed_networks=('192.168.0.0/16',)):
    own = client is None
    if own: client = httpx.AsyncClient(follow_redirects=False, trust_env=False)
    try:
        semaphore = asyncio.Semaphore(min(workers, 24))
        tasks = [asyncio.create_task(check_one(client, semaphore, row, timeout, connect, allowed_networks)) for row in feed.values()]
        results = []
        for task in asyncio.as_completed(tasks):
            row = await task; results.append(row)
            if progress: progress(len(results), len(tasks), row)
            print(f"{len(results)}/{len(tasks)} {row['mac_address']}: {row['status']}", file=sys.stderr, flush=True)
        return sorted(mark_conflicts(results, approved), key=lambda r: r['mac_address'])
    finally:
        if own: await client.aclose()

async def fetch_feed(client, opts):
    async with client.stream('GET', opts['feed_url'], timeout=opts['timeout_seconds']) as response:
        response.raise_for_status(); body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > opts['max_bytes']: raise ValueError('feed too large')
    return parse_feed(json.loads(body), opts, time.time())

def main():
    path = Path('/inventory/devices.json'); raw = path.read_bytes() if path.exists() else None
    inventory = json.loads(raw) if raw else {'devices': []}
    approved = inventory.get('devices', [])
    if not isinstance(approved, list): raise ValueError('inventory devices must be a list')
    opts = {**DEFAULTS, **inventory.get('address_updates', {})}
    async def run():
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
            feed, source_at = await fetch_feed(client, opts)
            return source_at, await verify(feed, approved, client=client)
    source_at, results = asyncio.run(run())
    print(json.dumps(dict(source_at=source_at, generated_at=time.time(),
                          inventory_sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,
                          results=results)))

if __name__ == '__main__':
    try: main()
    except (ValueError, OSError, httpx.HTTPError) as exc:
        print('Verification failed: ' + str(exc), file=sys.stderr); raise SystemExit(1)
