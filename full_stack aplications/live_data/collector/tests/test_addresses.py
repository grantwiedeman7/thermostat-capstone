"""Offline fixtures only. Optional PostgreSQL tests require an isolated test DB."""
import asyncio
import copy
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from addresses import AddressManager,DEFAULTS,mac,parse_feed,settings
from reliability import Spool,fetch_info,poll_slot,utc_now,load_config,replay_batch

MAC='02:00:00:00:00:01'
def row(ip='10.20.30.41',stamp=None):
    return dict(mac=MAC,clientip=ip,timestamp=time.time() if stamp is None else stamp,apname='Untrusted AP name',state='Run')
def config():
    return dict(devices=[dict(thermostat_id='FIXTURE1',building='Fixture',unit='101',inventory_name='Fixture',expected_api_name='101 Fixture',mac_address=MAC,active=True,ip_address='10.20.30.40',url='http://10.20.30.40/query/info')],
        address_updates=dict(enabled=True,allowed_networks=['10.20.30.0/24']),max_workers=2,
        request_timeout_seconds=.2,connect_timeout_seconds=.1,retry_delay_seconds=0,
        spool_max_rows=100,spool_max_bytes=100000,replay_batch_size=100,
        quarantine_max_rows=100,quarantine_max_bytes=100000)

class AddressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.path=Path(self.directory.name)/'queue.sqlite3'
        self.spool=Spool(self.path);self.config=config()
        self.env=patch.dict(os.environ,ENABLE_ADDRESS_UPDATES='YES');self.env.start()
        self.manager=AddressManager(self.spool,self.config);self.spool.addresses=self.manager
    def tearDown(self):
        self.spool.close();self.directory.cleanup();self.env.stop()
    async def verify(self,name='101 Fixture',status=200,body=None):
        def handle(request):
            return httpx.Response(status,json=body if body is not None else dict(name=name,spacetemp=72))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            await self.manager.verify('FIXTURE1',client,asyncio.Semaphore(2),fetch_info)

    async def test_number_only_name_matches_approved_tara_identity(self):
        from addresses import name_key
        self.assertEqual(name_key('603'), name_key('603 Tara'))
        self.assertNotEqual(name_key('604'), name_key('603 Tara'))
        device = self.config['devices'][0]
        device['expected_api_name'] = '603 Tara'
        self.manager = AddressManager(self.spool, self.config)
        self.spool.addresses = self.manager
        self.manager.accept_feed([row()])
        await self.verify(body={'name': 603, 'spacetemp': 72})
        self.assertEqual(self.manager.state['FIXTURE1']['outcome'], 'verified')
    async def test_verified_change_and_regular_poll_identity(self):
        self.manager.accept_feed([row()]);await self.verify()
        self.assertEqual(self.manager.resolved(self.config['devices'][0])['ip_address'],'10.20.30.41')
        self.assertEqual(self.spool.peek(10),[]) # Verification never creates a reading.
        self.manager.accept_feed([row('10.20.30.42')]);self.assertIsNone(self.manager.resolved(self.config['devices'][0]))
        await self.verify()
        calls=[]
        def handle(request):
            calls.append(request.url.host);return httpx.Response(200,json=dict(name='101 Fixture',spacetemp=73))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            await poll_slot(client,asyncio.Semaphore(2),self.spool,self.config,self.config['devices'][0],utc_now())
        event=json.loads(self.spool.peek(10)[0][2]);self.assertEqual(event['thermostat_id'],'FIXTURE1')
        self.assertEqual(calls,['10.20.30.42']);self.assertEqual(event['request_ip'],'10.20.30.42')
    async def test_wrong_name_http_parse_failures_and_recovery(self):
        for name,status,body,expected in [('Wrong',200,None,'name_mismatch'),('x',503,None,'http_503'),('x',200,[], 'parse_error')]:
            self.manager.accept_feed([row()]);s=self.manager.state['FIXTURE1'];s['next_retry']=0
            await self.verify(name,status,body)
            self.assertEqual(s['outcome'],expected);self.assertIsNone(s['accepted_ip']);self.assertGreater(s['next_retry'],time.time())
        s['next_retry']=0;await self.verify();self.assertEqual(s['outcome'],'verified')
        self.assertNotIn('reported_name', s)
    async def test_timeout_and_network_outcomes(self):
        for exception,outcome in [(httpx.ConnectError('fixture'),'network_error'),(httpx.ReadTimeout('fixture'),'timeout')]:
            self.manager.accept_feed([row()]);self.manager.state['FIXTURE1']['next_retry']=0
            async def failed(*args):
                from reliability import PollError
                raise PollError(outcome,True)
            await self.manager.verify('FIXTURE1',None,asyncio.Semaphore(1),failed)
            self.assertEqual(self.manager.state['FIXTURE1']['outcome'],outcome)
    async def test_no_response_does_not_use_old_ip(self):
        self.manager.accept_feed([row()]);await self.verify()
        self.manager.accept_feed([row('10.20.30.42')]);await self.verify(status=503)
        calls=[]
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:calls.append(r))) as client:
            result=await poll_slot(client,asyncio.Semaphore(1),self.spool,self.config,self.config['devices'][0],utc_now())
        self.assertEqual(result,'skipped');self.assertEqual(calls,[])
    async def test_pending_restart_identity_correction_and_disable(self):
        self.manager.accept_feed([row()]);await self.verify();self.spool.close()
        self.spool=Spool(self.path);m=AddressManager(self.spool,self.config)
        self.assertEqual(m.resolved(self.config['devices'][0])['ip_address'],'10.20.30.41')
        corrected=copy.deepcopy(self.config);corrected['devices'][0]['expected_api_name']='Different'
        self.assertIsNone(AddressManager(self.spool,corrected).resolved(corrected['devices'][0]))
    async def test_missing_disallowed_and_unapproved_discovery(self):
        self.manager.accept_feed([row()]);await self.verify()
        other=row();other['mac']='02:00:00:00:00:02'
        self.manager.accept_feed([other]);self.assertEqual(self.manager.state['FIXTURE1']['outcome'],'missing')
        self.assertEqual(len(self.manager.devices),1)
        self.manager.accept_feed([row('192.168.5.1')]);self.assertEqual(self.manager.state['FIXTURE1']['outcome'],'network_not_approved')
    async def test_feed_timeout_http_invalid_preserves_snapshot(self):
        data=[row()];self.manager.accept_feed(data)
        for response in [httpx.Response(500),httpx.Response(200,text='bad'),httpx.Response(200,json=[])]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:response)) as client:
                self.assertFalse(await self.manager.refresh(client))
            self.assertEqual(self.manager.state['__discovered__']['rows'][MAC]['ip'],data[0]['clientip'])
    async def test_unchanged_feed_no_reverification_but_retry_allowed(self):
        data=[row()];self.manager.accept_feed(data);await self.verify()
        count=self.spool.db.execute('SELECT count(*) FROM address_outbox').fetchone()[0]
        self.manager.accept_feed(data);await self.verify()
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM address_outbox').fetchone()[0],count)
    async def test_poll_lock_blocks_switch_until_inflight_finishes(self):
        self.manager.accept_feed([row()]);await self.verify()
        started=asyncio.Event();release=asyncio.Event()
        async def handler(request):
            started.set();await release.wait();return httpx.Response(200,json=dict(name='101 Fixture',spacetemp=72))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            poll=asyncio.create_task(poll_slot(client,asyncio.Semaphore(2),self.spool,self.config,self.config['devices'][0],utc_now()))
            await started.wait();self.manager.accept_feed([row('10.20.30.42')])
            async def verify(*args):return '101 Fixture',{},{}
            task=asyncio.create_task(self.manager.verify('FIXTURE1',client,asyncio.Semaphore(2),verify))
            await asyncio.sleep(.01);self.assertFalse(task.done());release.set();await poll;await task
        self.assertEqual(json.loads(self.spool.peek(10)[0][2])['request_ip'],'10.20.30.41')
        self.assertEqual(self.manager.state['FIXTURE1']['accepted_ip'],'10.20.30.42')
    async def test_static_compatibility_and_expired_address(self):
        cfg=copy.deepcopy(self.config);cfg['devices'][0].pop('mac_address');m=AddressManager(self.spool,cfg)
        self.assertEqual(m.resolved(cfg['devices'][0])['url'],cfg['devices'][0]['url'])
        self.manager.accept_feed([row()]);await self.verify();self.manager.state['FIXTURE1']['last_seen']=0
        self.assertIsNone(self.manager.resolved(self.config['devices'][0]))
    async def test_capacity_blocks_acceptance(self):
        self.manager.opts['event_max_rows']=1;self.manager.accept_feed([row()]);await self.verify()
        self.assertIsNone(self.manager.state['FIXTURE1']['accepted_ip'])
    async def test_superseded_verification_is_discarded(self):
        self.manager.accept_feed([row()])
        started=asyncio.Event();release=asyncio.Event()
        async def fetch(*args):
            started.set();await release.wait();return '101 Fixture',{},{}
        task=asyncio.create_task(self.manager.verify('FIXTURE1',None,asyncio.Semaphore(1),fetch))
        await started.wait();self.manager.accept_feed([row('10.20.30.42')]);release.set();await task
        self.assertIsNone(self.manager.state['FIXTURE1']['accepted_ip'])
        self.assertEqual(self.manager.state['FIXTURE1']['candidate_ip'],'10.20.30.42')
    async def test_inactive_devices_are_not_verified(self):
        cfg=copy.deepcopy(self.config);cfg['devices'][0]['active']=False
        manager=AddressManager(self.spool,cfg);manager.accept_feed([row()])
        self.assertEqual(manager.devices,{})
    async def test_full_same_timestamp_conflict_rejected(self):
        data=[row()];self.manager.accept_feed(data)
        changed=copy.deepcopy(data);changed[0]['clientip']='10.20.30.42'
        with self.assertRaises(ValueError):self.manager.accept_feed(changed)
    async def test_background_freeze_resume_and_refresh(self):
        with self.spool.db:
            self.spool.db.execute("INSERT INTO address_state VALUES('__control__',?)",(json.dumps({'frozen':True}),))
        calls=[]
        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(200,json=[row()] if request.url.path.endswith('.json') else dict(name='101 Fixture',spacetemp=72))
        stop=asyncio.Event()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            task=asyncio.create_task(self.manager.run(client,asyncio.Semaphore(2),stop,fetch_info))
            await asyncio.sleep(.02);self.assertEqual(calls,[])
            with self.spool.db:
                self.spool.db.execute("UPDATE address_state SET payload=? WHERE key='__control__'",(json.dumps({'frozen':False,'refresh':True}),))
            await asyncio.sleep(1.1);stop.set();await task
        self.assertIn('/query/info',calls)
        self.assertEqual(self.manager.state['FIXTURE1']['outcome'],'verified')
        saved=json.loads(self.spool.db.execute("SELECT payload FROM address_state WHERE key='__control__'").fetchone()[0])
        self.assertNotIn('refresh',saved)
    async def test_sqlite_upgrade_preserves_pending_reading(self):
        self.spool.addresses=None
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=dict(name='101 Fixture',spacetemp=72)))) as client:
            await poll_slot(client,asyncio.Semaphore(1),self.spool,self.config,self.config['devices'][0],utc_now())
        before=self.spool.peek(10);self.spool.close();self.spool=Spool(self.path)
        AddressManager(self.spool,self.config)
        self.assertEqual(before,self.spool.peek(10))
    async def test_normal_scheduler_runs_updater_and_queues_one_poll(self):
        from reliability import run
        source=self.config.copy();source['interval_seconds']=1
        path=Path(self.directory.name)/'inventory.json';path.write_text(json.dumps(source));cfg=load_config(path)
        def handler(request):
            return httpx.Response(200,json=[row()] if request.url.path.endswith('.json') else dict(name='101 Fixture',spacetemp=72))
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler),trust_env=False)
        with patch('reliability.httpx.AsyncClient',return_value=client),patch('reliability.replay_batch',return_value=0):
            await run(cfg,self.spool,once=True)
        events=[json.loads(r[2]) for r in self.spool.peek(10)]
        self.assertEqual(len(events),1);self.assertEqual(events[0]['outcome'],'success')

class FeedValidationTests(unittest.TestCase):
    def test_normalization_and_duplicate_inventory(self):
        self.assertEqual(mac('0200.0000.0001'),MAC)
        cfg=config();cfg['devices'].append(dict(cfg['devices'][0]))
        with self.assertRaises(ValueError):settings(cfg)
        for value in ['bad','00:00:00:00:00:00','ff:ff:ff:ff:ff:ff']:
            with self.assertRaises(ValueError):mac(value)
    def test_whole_snapshot_rejection(self):
        now=time.time();opts=dict(DEFAULTS)
        cases=[[],{},[row(stamp=now-5000)],[row(stamp=now+5000)],[row(),row()],
               [dict(row(),timestamp='yesterday')],[dict(row(),clientip='bad')]]
        for data in cases:
            with self.assertRaises((ValueError,TypeError)):parse_feed(data,opts,now)
        with self.assertRaises(ValueError):parse_feed([row(stamp=now-5)],opts,now,previous=now)

@unittest.skipUnless(os.getenv('RUN_ADDRESS_INTEGRATION')=='1','isolated PostgreSQL integration only')
class PostgresIntegrationTests(unittest.IsolatedAsyncioTestCase):
    setUp=AddressTests.setUp
    tearDown=AddressTests.tearDown
    verify=AddressTests.verify
    async def test_postgres_replay_swap_outage_and_migration_preservation(self):
        import psycopg
        self.manager.accept_feed([row()]);await self.verify()
        with patch.dict(os.environ,PGPORT='1'):
            with self.assertRaises(psycopg.Error): replay_batch(self.spool,self.config,True)
        self.assertGreater(self.spool.db.execute('SELECT count(*) FROM address_outbox').fetchone()[0],0)
        originals=self.spool.db.execute('SELECT event_id,payload,size FROM address_outbox').fetchall()
        with patch.object(self.manager,'acknowledge'):
            replay_batch(self.spool,self.config,True)
        replay_batch(self.spool,self.config,True) # A crash before local ack cannot duplicate events.
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM address_outbox').fetchone()[0],0)
        stamp=utc_now()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=dict(name='101 Fixture',spacetemp=72)))) as client:
            await poll_slot(client,asyncio.Semaphore(2),self.spool,self.config,self.config['devices'][0],stamp)
            # Same scheduled slot replayed twice must remain unique in PostgreSQL.
            await poll_slot(client,asyncio.Semaphore(2),self.spool,self.config,self.config['devices'][0],stamp)
        self.manager.accept_feed([row('10.20.30.42')]);await self.verify()
        replay_batch(self.spool,self.config,True)
        with psycopg.connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT count(*) FROM thermostat_readings WHERE thermostat_id='FIXTURE1' AND scheduled_at=%s",(stamp,));self.assertEqual(cur.fetchone()[0],1)
                cur.execute("SELECT host(ip_address) FROM thermostats WHERE thermostat_id='FIXTURE1'");self.assertEqual(cur.fetchone()[0],'10.20.30.42')
                cur.execute('SELECT count(*) FROM thermostat_address_events');before=cur.fetchone()[0]
        replay_batch(self.spool,self.config,True)
        with psycopg.connect() as db:
            with db.cursor() as cur:
                cur.execute('SELECT count(*) FROM thermostat_address_events');self.assertEqual(cur.fetchone()[0],before)
    async def test_two_devices_swap_addresses_atomically(self):
        import psycopg
        cfg=config();cfg['devices'][0].update(thermostat_id='SWAP1',mac_address='02:00:00:00:01:01')
        cfg['devices'].append({**cfg['devices'][0],'thermostat_id':'SWAP2','mac_address':'02:00:00:00:01:02','ip_address':'10.20.30.50','url':'http://10.20.30.50/query/info'})
        m=AddressManager(self.spool,cfg);self.spool.addresses=m
        async def good(*args):return '101 Fixture',{},{}
        async def accept(first,second):
            m.accept_feed([dict(row(first),mac=cfg['devices'][0]['mac_address']),dict(row(second),mac=cfg['devices'][1]['mac_address'])])
            for key in m.devices:await m.verify(key,None,asyncio.Semaphore(1),good)
            replay_batch(self.spool,cfg,True)
        await accept('10.20.30.51','10.20.30.52');await accept('10.20.30.52','10.20.30.51')
        with psycopg.connect() as db:
            with db.cursor() as cur:
                cur.execute("SELECT thermostat_id,host(ip_address) FROM thermostats WHERE thermostat_id IN ('SWAP1','SWAP2') ORDER BY thermostat_id")
                self.assertEqual(cur.fetchall(),[('SWAP1','10.20.30.52'),('SWAP2','10.20.30.51')])

if __name__=='__main__':unittest.main()
