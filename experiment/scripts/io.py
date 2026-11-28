"""Open one packet and seal its verbatim response. Never overwrite an observation."""
import hashlib,json,sys,time
from datetime import datetime,timezone
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def identity(x):return hashlib.sha256(x).hexdigest()
def stamp():return {'utc':datetime.now(timezone.utc).isoformat(),'clock_ns':time.time_ns()}
action,unit=sys.argv[1:]
if unit not in [f'{c}{n}' for c,m in [('P',4),('R',4),('D',2)] for n in range(1,m+1)]:raise ValueError(unit)
path=root/'packets'/f'{unit}.json';rec=root/'receipts'
if action=='open':
    payload=path.read_bytes()
    with (rec/f'{unit}_open.json').open('x') as f:json.dump({**stamp(),'sha256':identity(payload),'bytes':len(payload)},f)
    print(payload.decode())
elif action=='seal':
    raw=sys.stdin.buffer.read()
    with (root/'returns'/f'{unit}.json').open('xb') as f:f.write(raw)
    with (rec/f'{unit}_seal.json').open('x') as f:json.dump({**stamp(),'sha256':identity(raw),'bytes':len(raw)},f)
    print('Recorded',unit,len(raw),'bytes.')
else: raise ValueError(action)
