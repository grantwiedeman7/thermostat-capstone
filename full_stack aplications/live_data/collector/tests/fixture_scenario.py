"""Isolated Docker-only HTTP + PostgreSQL outage scenario. Never reads real inventory."""
import asyncio
from datetime import datetime,timezone,timedelta
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import json,os,tempfile,threading,time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx,psycopg
from reliability import Spool,poll_slot,fetch_info,replay_batch,load_config
from addresses import AddressManager

phase={'ip':'127.0.0.2','fault':False}
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/feed':
            body=[dict(mac='02:00:00:00:00:09',clientip=phase['ip'],timestamp=time.time(),state='Run',apname='Fixture AP')]
        elif self.path=='/query/info':
            if phase['fault']:
                self.send_error(503);return
            body=dict(name='999 Fixture',spacetemp=72,heattemp=68,cooltemp=74,state=0,mode=2)
        else:self.send_error(404);return
        data=json.dumps(body).encode();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass

async def wait_marker(name):
    deadline=time.monotonic()+90
    while not Path('/tmp/'+name).exists():
        if time.monotonic()>deadline:raise TimeoutError('host handshake '+name)
        await asyncio.sleep(.2)

async def main():
    server=ThreadingHTTPServer(('0.0.0.0',80),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    os.environ['ENABLE_ADDRESS_UPDATES']='YES'
    try:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'fixture.json'
            data=dict(interval_seconds=1,request_timeout_seconds=.3,connect_timeout_seconds=.1,
              address_updates=dict(enabled=True,feed_url='http://127.0.0.1/feed',allowed_networks=['127.0.0.0/8'],retry_seconds=.1),
              devices=[dict(thermostat_id='LOCAL_HTTP',building='Fixture',unit='999',mac_address='02:00:00:00:00:09',expected_api_name='999 Fixture',url='http://127.0.0.2/query/info',ip_address='127.0.0.2')])
            path.write_text(json.dumps(data));cfg=load_config(path);spool=Spool(Path(directory)/'queue.sqlite3');m=AddressManager(spool,cfg);spool.addresses=m
            sem=asyncio.Semaphore(2);device=cfg['devices'][0];base=datetime.now(timezone.utc)
            async with httpx.AsyncClient(trust_env=False,follow_redirects=False) as client:
                async def poll(slot):
                    result=await poll_slot(client,sem,spool,cfg,device,(base+timedelta(minutes=slot)).isoformat())
                    assert result=='success',result
                assert await m.refresh(client);await m.verify('LOCAL_HTTP',client,sem,fetch_info);await poll(0)
                phase.update(ip='127.0.0.3',fault=True)
                assert await m.refresh(client);await m.verify('LOCAL_HTTP',client,sem,fetch_info)
                assert m.state['LOCAL_HTTP']['outcome']=='http_503'
                phase['fault']=False;m.state['LOCAL_HTTP']['next_retry']=0
                await m.verify('LOCAL_HTTP',client,sem,fetch_info);await poll(1)
                # Deliver older queued A readings after B is current.
                replay_batch(spool,cfg,True)
                print('OUTAGE_READY: A -> failed B -> recovered B; readings/events stored',flush=True)
                await wait_marker('outage-start')
                await poll(2);await poll(2) # Same slot, two observations: PG uniqueness must deduplicate.
                m.event('LOCAL_HTTP','fixture_during_database_outage',candidate=phase['ip']);m.save()
                try:replay_batch(spool,cfg,True)
                except psycopg.Error:pass
                else:raise AssertionError('database outage was not applied')
                assert spool.stats()['pending']==2
                print('OUTAGE_QUEUED: readings and address events retained',flush=True)
                await wait_marker('outage-end');replay_batch(spool,cfg,True)
                assert spool.stats()['pending']==0
                with psycopg.connect() as db:
                    with db.cursor() as cur:
                        cur.execute("SELECT count(*),count(DISTINCT scheduled_at) FROM thermostat_readings WHERE thermostat_id='LOCAL_HTTP'")
                        assert cur.fetchone()==(3,3)
                        cur.execute("SELECT host(ip_address) FROM thermostats WHERE thermostat_id='LOCAL_HTTP'");assert cur.fetchone()[0]=='127.0.0.3'
                        cur.execute("SELECT count(*) FROM thermostat_address_events WHERE thermostat_id='LOCAL_HTTP' AND outcome='http_503'");assert cur.fetchone()[0]>=1
                print('INTEGRATION_PASS: 3 unique slots, stable device identity, B current, failure visible, outage replay drained',flush=True)
            spool.close()
    finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':asyncio.run(main())
