"""Inspect persistent address state or request freeze/resume/refresh; never polls devices."""
import argparse, json, sqlite3
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('command',choices=['status','discovered','freeze','resume','refresh'])
p.add_argument('--spool',default='/state/collector-spool.sqlite3')
a=p.parse_args()
if not Path(a.spool).is_file(): p.exit(1,'Collector state does not exist yet.\n')
db=sqlite3.connect(a.spool,timeout=5)
try:
    if a.command in ('status','discovered'):
        rows=db.execute('SELECT key,payload FROM address_state').fetchall()
        print(json.dumps({k:json.loads(v) for k,v in rows if (k=='__discovered__')==(a.command=='discovered')},indent=2))
    else:
        with db:
            row=db.execute("SELECT payload FROM address_state WHERE key='__control__'").fetchone()
            value=json.loads(row[0]) if row else {}
            if a.command=='refresh': value['refresh']=True
            else: value['frozen']=a.command=='freeze'
            db.execute("INSERT INTO address_state VALUES('__control__',?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload",(json.dumps(value),))
        print('Requested '+a.command+'. Running updater applies it on its next cycle.')
except sqlite3.OperationalError as exc:
    p.exit(1,'Address state unavailable: '+str(exc)+'\n')
finally: db.close()
