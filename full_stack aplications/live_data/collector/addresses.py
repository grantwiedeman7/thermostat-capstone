"""Bounded address discovery; trusted inventory MACs remain the approval authority."""
import asyncio
import copy
import ipaddress
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import uuid4

LOG = logging.getLogger('thermostat_collector.addresses')
DEFAULTS = dict(enabled=False, feed_url='http://128.206.11.70/thermostats.json',
                refresh_seconds=60, timeout_seconds=4, max_bytes=2097152,
                max_records=2000, freshness_seconds=2400, future_seconds=120,
                address_max_age_seconds=3600, retry_seconds=30, retry_max_seconds=300,
                event_max_rows=10000, event_max_bytes=8388608,
                event_retention_days=30, event_history_rows=50000,
                allowed_networks=['192.168.0.0/16'])

def mac(value):
    if not isinstance(value, str): raise ValueError('MAC must be text')
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}|(?:[0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}|[0-9a-fA-F]{4}(?:\.[0-9a-fA-F]{4}){2}', value):
        raise ValueError('invalid MAC')
    v=re.sub(r'[:.\-]', '', value).lower()
    if v == '000000000000' or int(v[:2],16)&1: raise ValueError('MAC must be unicast and nonzero')
    return ':'.join(v[i:i+2] for i in range(0,12,2))

def name_key(value):
    normalized = ' '.join(value.split()).casefold()
    match = re.fullmatch(r'([1-9][0-9]{0,4})(?:\s+tara)?', normalized)
    return match.group(1) if match else normalized

def resolve_for_check(device,config,path='/state/collector-spool.sqlite3'):
    """Read the running collector's resolved address without owning or modifying its spool."""
    if not (settings(config)['enabled'] and os.getenv('ENABLE_ADDRESS_UPDATES')=='YES' and device.get('mac_address')):
        return device
    import sqlite3
    from pathlib import Path
    if not Path(path).is_file(): raise ValueError('No verified address state; start the approved collector or use static mode')
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute('SELECT payload FROM address_state WHERE key=?',(device['thermostat_id'],)).fetchone()
    state=json.loads(row[0]) if row else {}
    if state.get('identity') != [device['mac_address'],device['expected_api_name']] or not state.get('accepted_ip'):
        raise ValueError('Thermostat has no currently verified address')
    if time.time()-state.get('last_seen',0)>settings(config)['address_max_age_seconds']: raise ValueError('Verified address evidence is stale')
    ip=state['accepted_ip']
    return {**device,'ip_address':ip,'url':f'http://{ip}/query/info'}

def settings(config):
    raw=config.get('address_updates',{})
    if not isinstance(raw,dict) or set(raw)-set(DEFAULTS): raise ValueError('unknown address_updates setting')
    opts={**DEFAULTS,**raw}
    if type(opts['enabled']) is not bool: raise ValueError('address enabled must be boolean')
    if not isinstance(opts['allowed_networks'],list) or not opts['allowed_networks']: raise ValueError('approved networks required')
    for network in opts['allowed_networks']: ipaddress.ip_network(network)
    for key, default in DEFAULTS.items():
        if type(default) in (int,float):
            value=opts[key]
            if type(value) not in (int,float) or not math.isfinite(value) or not 0<value<=max(default*100,3600):
                raise ValueError('invalid address limit: '+key)
    u=urlsplit(opts['feed_url'])
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.fragment:
        raise ValueError('invalid feed URL')
    seen=set()
    for d in config['devices']:
        if d.get('mac_address'):
            d['mac_address']=mac(d['mac_address'])
            if d['mac_address'] in seen: raise ValueError('duplicate inventory MAC')
            seen.add(d['mac_address'])
            expected=d.get('expected_api_name')
            if not isinstance(expected,str) or not expected.strip() or len(expected)>256: raise ValueError('expected_api_name required for MAC device')
    return opts

def parse_feed(data, opts, now, previous=0):
    # Contract awaiting campus verification: root JSON array; per-entry Unix epoch seconds.
    if not isinstance(data,list) or not data or len(data)>opts['max_records']: raise ValueError('feed must be nonempty bounded array')
    rows={}; ips=set(); stamps=[]
    for raw in data:
        if not isinstance(raw,dict): raise ValueError('invalid feed entry')
        key=mac(raw.get('mac')); ip=str(ipaddress.ip_address(raw.get('clientip')))
        stamp=raw.get('timestamp')
        if type(stamp) not in (int,float) or not math.isfinite(stamp): raise ValueError('timestamp must be Unix seconds')
        if now-stamp>opts['freshness_seconds'] or stamp>now+opts['future_seconds']: raise ValueError('stale or future feed')
        if key in rows or ip in ips: raise ValueError('duplicate MAC or conflicting IP')
        rows[key]=dict(mac=key,ip=ip,source_at=stamp,apname=str(raw.get('apname',''))[:128],state=str(raw.get('state',''))[:32])
        ips.add(ip); stamps.append(stamp)
    version=max(stamps)
    if version<previous: raise ValueError('out-of-order feed')
    return rows,version

class AddressManager:
    def __init__(self,spool,config):
        self.spool=spool; self.config=config; self.opts=settings(config)
        self.enabled=self.opts['enabled'] and os.getenv('ENABLE_ADDRESS_UPDATES')=='YES'
        self.devices={d['thermostat_id']:d for d in config['devices'] if d.get('active',True)}
        if len(config['devices'])>self.opts['max_records']: raise ValueError('approved inventory exceeds configured record cap')
        self.locks={key:asyncio.Lock() for key in self.devices}
        with spool.lock,spool.db:
            spool.db.execute('CREATE TABLE IF NOT EXISTS address_state (key TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            spool.db.execute('CREATE TABLE IF NOT EXISTS address_outbox (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, size INTEGER NOT NULL)')
            self.state={k:json.loads(v) for k,v in spool.db.execute('SELECT key,payload FROM address_state')}
            for key in list(self.state):
                if not key.startswith('__') and key not in self.devices:
                    del self.state[key]
                    spool.db.execute('DELETE FROM address_state WHERE key=?',(key,))
        self.revision=0
        self.pg_revision=-1
        self.last_retention=0
        self.saved={}
        self.state.setdefault('__feed__',{})
        self.state.setdefault('__discovered__',{})
        for key,d in self.devices.items():
            prior=self.state.get(key,{})
            identity=[d.get('mac_address'),d.get('expected_api_name')]
            if prior.get('identity')!=identity:
                prior=dict(identity=identity,accepted_ip=None,candidate_ip=None,outcome='unverified',next_retry=0)
            dynamic=bool(self.enabled and d.get('mac_address'))
            if dynamic and not prior.get('dynamic'):
                prior.update(accepted_ip=None,candidate_ip=None,outcome='unverified',next_retry=0)
            prior['dynamic']=dynamic
            if not prior['dynamic']:
                prior.update(accepted_ip=d['ip_address'],outcome='static')
            self.state[key]=prior
        self.save()

    def save(self):
        with self.spool.lock,self.spool.db:
            for key,value in self.state.items():
                if key=='__control__': continue
                encoded=json.dumps({k:v for k,v in value.items() if k!='version_at'},sort_keys=True)
                if self.saved.get(key)==encoded: continue
                value['version_at']=datetime.now(timezone.utc).isoformat()
                self.spool.db.execute('INSERT INTO address_state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload',(key,json.dumps(value)))
                self.saved[key]=encoded
                self.revision+=1

    def event(self,key,outcome,old=None,candidate=None,error=None,source=None):
        d=self.devices.get(key,{})
        payload=dict(event_id=str(uuid4()),thermostat_id=key if key in self.devices else None,
            mac_address=d.get('mac_address'),old_ip=old,candidate_ip=candidate,
            observed_at=datetime.now(timezone.utc).isoformat(),source_at=source,
            outcome=outcome,error_text=str(error)[:256] if error else None,
            device={field:d.get(field) for field in ('thermostat_id','inventory_name','building','unit')})
        raw=json.dumps(payload); size=len(raw.encode())
        with self.spool.lock,self.spool.db:
            count,total=self.spool.db.execute('SELECT count(*),coalesce(sum(size),0) FROM address_outbox').fetchone()
            if count>=self.opts['event_max_rows'] or total+size>self.opts['event_max_bytes']:
                LOG.error('address_event_capacity device=%s outcome=%s',key,outcome)
                self.state['__feed__']['event_capacity_reached']=True
                self.state['__feed__']['unrecorded_events']=self.state['__feed__'].get('unrecorded_events',0)+1
                return False
            self.spool.db.execute('INSERT INTO address_outbox VALUES(?,?,?)',(payload['event_id'],raw,size))
            self.state['__feed__']['event_capacity_reached']=False
        LOG.info('address_event device=%s outcome=%s',key,outcome)
        return True

    def accept_feed(self,data,now=None):
        with self.spool.lock:
            return self._accept_feed(data,now)

    def _accept_feed(self,data,now=None):
        now=time.time() if now is None else now
        feed=self.state['__feed__']
        rows,version=parse_feed(data,self.opts,now,feed.get('source_at',0))
        # Equal timestamps must describe the same snapshot, otherwise publication is ambiguous.
        if version==feed.get('source_at') and rows!=self.state['__discovered__'].get('rows'):
            raise ValueError('conflicting snapshot with same timestamp')
        # Persist the snapshot as a wrapper, leaving feed rows untouched.
        self.state['__discovered__']=dict(rows=rows)
        feed.update(source_at=version,last_fetch=now,outcome='fresh',error=None)
        for key,d in self.devices.items():
            state=self.state[key]
            if not state['dynamic']: continue
            row=rows.get(d['mac_address']); candidate=row['ip'] if row else None
            allowed=bool(row and row['state']=='Run' and any(ipaddress.ip_address(candidate) in ipaddress.ip_network(n) for n in self.opts['allowed_networks']))
            if not allowed:
                outcome='missing' if not row else 'network_not_approved'
                if state.get('outcome')!=outcome: self.event(key,outcome,old=state.get('accepted_ip'),candidate=candidate)
                state.update(accepted_ip=None,candidate_ip=None,outcome=outcome,error=outcome,generation=state.get('generation',0)+1)
                continue
            state['last_seen']=row['source_at']; state['source_at']=row['source_at']
            if candidate!=state.get('accepted_ip'):
                if candidate!=state.get('candidate_ip'):
                    self.event(key,'candidate',old=state.get('accepted_ip'),candidate=candidate,source=row['source_at'])
                    state.update(previous_ip=state.get('accepted_ip'),accepted_ip=None,candidate_ip=candidate,
                                 outcome='pending',next_retry=0,failures=0,generation=state.get('generation',0)+1)
            elif state.get('outcome')=='feed_stale': state.update(outcome='verified',error=None)
        self.save()

    def resolved(self,device):
        state=self.state[device['thermostat_id']]
        if not state['dynamic']: return dict(device)
        if time.time()-state.get('last_seen',0)>self.opts['address_max_age_seconds']:
            return None
        ip=state.get('accepted_ip')
        if not ip: return None
        return {**device,'ip_address':ip,'url':f'http://{ip}/query/info'}

    async def verify(self,key,client,semaphore,fetch):
        s=self.state[key]; candidate=s.get('candidate_ip')
        if not candidate or time.time()<s.get('next_retry',0): return
        async with self.locks[key],semaphore:
            # Recheck after waiting for a request slot.
            if candidate!=s.get('candidate_ip'): return
            generation=s.get('generation',0)
            outcome=None
            reported_name=None
            try:
                name,_,_=await fetch(client,f'http://{candidate}/query/info',self.opts['timeout_seconds'],min(2,self.opts['timeout_seconds']))
                if name_key(name)!=name_key(self.devices[key]['expected_api_name']):
                    reported_name=name[:256]
                    raise ValueError('name_mismatch')
            except Exception as exc:
                outcome=getattr(exc,'outcome',str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
            with self.spool.lock:
                if s.get('generation',0)!=generation or s.get('candidate_ip')!=candidate: return
                if not outcome and any(other!=key and self.state[other].get('accepted_ip')==candidate for other in self.devices): outcome='address_conflict'
                if not outcome:
                    if not self.event(key,'verified',s.get('previous_ip'),candidate,source=s.get('source_at')): outcome='event_capacity'
                s.pop('reported_name', None)
                if reported_name is not None:
                    s['reported_name']=reported_name
                if not outcome:
                    s.update(accepted_ip=candidate,candidate_ip=None,outcome='verified',verified_at=time.time(),error=None,failures=0)
                else:
                    s['failures']=s.get('failures',0)+1
                    s.update(outcome=outcome,error=outcome,next_retry=time.time()+min(self.opts['retry_max_seconds'],self.opts['retry_seconds']*2**min(s['failures']-1,10)))
                    detail = outcome
                    if reported_name is not None:
                        expected = self.devices[key]['expected_api_name']
                        detail = f'name_mismatch: expected {expected}, got {reported_name}'
                    self.event(key,outcome,s.get('previous_ip'),candidate,detail,s.get('source_at'))
                self.save()

    async def refresh(self,client):
        try:
            async with asyncio.timeout(self.opts['timeout_seconds']):
                async with client.stream('GET',self.opts['feed_url'],follow_redirects=False) as response:
                    if response.status_code!=200: raise ValueError('feed_http_'+str(response.status_code))
                    raw=bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw)>self.opts['max_bytes']: raise ValueError('feed_too_large')
            self.accept_feed(json.loads(raw))
            return True
        except Exception as exc:
            feed=self.state['__feed__']; error=str(exc)[:256] if isinstance(exc,ValueError) else type(exc).__name__
            if feed.get('error')!=error: self.event('__feed__','feed_failed',error=error)
            feed.update(outcome='feed_failed',error=error,last_attempt=time.time()); self.save()
            LOG.warning('feed_failed error=%s',error)
            return False

    async def run(self,client,semaphore,stop,fetch):
        if not self.enabled: return
        next_fetch=0; failures=0
        while not stop.is_set():
            with self.spool.lock:
                row=self.spool.db.execute("SELECT payload FROM address_state WHERE key='__control__'").fetchone()
            control=json.loads(row[0]) if row else {}
            self.state['__control__']=control
            if not control.get('frozen'):
                requested=control.pop('refresh',False)
                if requested:
                    with self.spool.lock,self.spool.db:
                        self.spool.db.execute("UPDATE address_state SET payload=? WHERE key='__control__'",(json.dumps(control),))
                if requested or time.time()>=next_fetch:
                    ok=await self.refresh(client); failures=0 if ok else failures+1
                    next_fetch=time.time()+(self.opts['refresh_seconds'] if ok else min(self.opts['retry_max_seconds'],self.opts['refresh_seconds']*2**min(failures,6)))
                for key in self.devices:
                    if self.state[key]['dynamic']: await self.verify(key,client,semaphore,fetch)
            for key in self.devices:
                s=self.state[key]
                if s['dynamic'] and s.get('accepted_ip') and time.time()-s.get('last_seen',0)>self.opts['address_max_age_seconds']:
                    if s.get('outcome')!='feed_stale': self.event(key,'feed_stale',old=s['accepted_ip'],error='address evidence expired')
                    s.update(outcome='feed_stale',error='address evidence expired')
            self.save()
            try: await asyncio.wait_for(stop.wait(),1)
            except asyncio.TimeoutError: pass

    def snapshot(self):
        # Never hold SQLite's lock while waiting for the remote database.
        with self.spool.lock:
            states=copy.deepcopy({k:self.state[k] for k in ['__feed__',*self.devices]})
            devices=[]
            for d in self.config['devices']:
                target=self.resolved(d) if d['thermostat_id'] in self.devices else None
                devices.append({**d,'ip_address':target.get('ip_address') if target else None})
            rows=self.spool.db.execute('SELECT event_id,payload FROM address_outbox ORDER BY rowid LIMIT 100').fetchall()
            return states,devices,rows,self.revision

    def replay(self,cursor,snapshot):
        states,_,rows,_=snapshot
        for event_id,raw in rows:
            e=json.loads(raw)
            if e['thermostat_id']:
                d=e.get('device',{})
                cursor.execute('''INSERT INTO thermostats(thermostat_id,name,building,unit,active)
                    VALUES(%s,%s,%s,%s,false) ON CONFLICT(thermostat_id) DO NOTHING''',
                    (e['thermostat_id'],d.get('inventory_name') or e['thermostat_id'],d.get('building') or 'Retired inventory',d.get('unit')))
            source=datetime.fromtimestamp(e['source_at'],timezone.utc) if e['source_at'] else None
            cursor.execute('''INSERT INTO thermostat_address_events
              (event_id,thermostat_id,mac_address,old_ip,candidate_ip,observed_at,source_at,outcome,error_text)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
              (event_id,e['thermostat_id'],e['mac_address'],e['old_ip'],e['candidate_ip'],e['observed_at'],source,e['outcome'],e['error_text']))
        for key,value in states.items():
            cursor.execute('''INSERT INTO thermostat_address_status VALUES(%s,%s,%s::jsonb)
              ON CONFLICT(thermostat_id) DO UPDATE SET version_at=excluded.version_at,payload=excluded.payload
              WHERE thermostat_address_status.version_at<=excluded.version_at''',(key,value['version_at'],json.dumps(value)))
        if time.monotonic()-self.last_retention>3600:
            cursor.execute("DELETE FROM thermostat_address_events WHERE observed_at < now() - (%s * interval '1 day')",(self.opts['event_retention_days'],))
            cursor.execute('''DELETE FROM thermostat_address_events WHERE event_id IN
                (SELECT event_id FROM thermostat_address_events ORDER BY observed_at DESC OFFSET %s)''',(int(self.opts['event_history_rows']),))
            self.last_retention=time.monotonic()
        return [r[0] for r in rows]

    def acknowledge(self,ids):
        with self.spool.lock,self.spool.db:
            self.spool.db.executemany('DELETE FROM address_outbox WHERE event_id=?',[(i,) for i in ids])
