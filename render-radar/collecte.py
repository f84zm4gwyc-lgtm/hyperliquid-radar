"""BTC public uniquement. Un processus sur disque persistant, horloge synchronisée."""
import asyncio, json, math, sqlite3, time
from pathlib import Path
import aiohttp

Q=900000
def now(): return time.time_ns()//1000000
def init(path):
    db=sqlite3.connect(path)
    db.execute('pragma journal_mode=WAL')
    db.execute('pragma synchronous=FULL')
    db.execute('create table if not exists flux(fin integer primary key, etat text, details text)')
    return db

def backup(db,target):
    tmp=target.with_suffix('.tmp')
    dest=sqlite3.connect(tmp)
    try:
        db.backup(dest)
        if dest.execute('pragma integrity_check').fetchone()[0]!='ok':
            raise sqlite3.DatabaseError("copie invalide")
    finally:dest.close()
    tmp.replace(target)

def save(db,end,status,data):
    with db:
        prev=db.execute('select max(fin) from flux').fetchone()[0]
        if prev:
            db.executemany("insert or ignore into flux values(?, 'absence', '{}')",
                           ((i,) for i in range(prev+Q,end,Q)))
        db.execute('insert or ignore into flux values(?,?,?)',(end,status,json.dumps(data,allow_nan=False)))
    print('EF FLOW',end,status,json.dumps(data),flush=True)

def validate(end,bucket,mark,bar):
    sell,buy=bucket
    total=buy+sell
    info=dict(vendeur=sell,acheteur=buy)
    if bar.get('s')!='BTC' or bar.get('i')!='15m' or bar['t']!=end-Q or bar['T']!=end-1:
        return 'bougie incorrecte',info
    v=float(bar['v'])
    info['volume']=v if math.isfinite(v) else None
    if not math.isfinite(v) or v<=0 or total<=0 or abs(total-v)>max(.00001,.0001*v):
        return 'volume incomplet',info
    if not mark or not 0<end-mark[0]<20000:return 'contexte absent',info
    ts,rate,oi=mark
    if not math.isfinite(rate) or not math.isfinite(oi) or oi<=0:return 'contexte invalide',info
    info.update(buy=buy/total,hourly=rate,oi=oi,recu=ts)
    return 'ok',info

LIVE={}
async def read(ws,buckets,marks,first):
    while True:
        doc=await ws.receive_json(timeout=35)
        ts=now()
        if doc.get('channel')=='error':raise ValueError('abonnement')
        if doc.get('channel')=='activeAssetCtx':
            x=doc['data']
            if x['coin']=='BTC':
                c=x['ctx']
                LIVE['context']=ts
                marks[(ts//Q+1)*Q]=(ts,float(c['funding']),float(c['openInterest']))
        if doc.get('channel')=='trades':
            for x in doc['data']:
                t=int(x['time'])
                if x['coin']!='BTC' or t<first or t>ts+5000:continue
                size=float(x['sz'])
                if x['side'] not in ('A','B') or not math.isfinite(size) or size<=0:raise ValueError('trade')
                end=(t//Q+1)*Q
                b=buckets.setdefault(end,[0.,0.])
                b[int(x['side']=='B')]+=size
                LIVE.update(trade=t,fin=end,volume=round(sum(b),5),debut=first)

async def snapshot(session,end):
    req=dict(coin='BTC',interval='15m',startTime=end-Q,endTime=end-1)
    for delay in (0,3,10):
        await asyncio.sleep(delay)
        try:
            async with session.post('https://api.hyperliquid.xyz/info',json=dict(type='candleSnapshot',req=req),timeout=aiohttp.ClientTimeout(total=10)) as r:
                r.raise_for_status()
                rows=await r.json()
                if len(rows)==1:return rows[0]
        except (aiohttp.ClientError,TimeoutError,ValueError):pass
    return {}

async def run(db):
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.ws_connect('wss://api.hyperliquid.xyz/ws',heartbeat=20) as ws:
                    for kind in ('trades','activeAssetCtx'):
                        await ws.send_json(dict(method='subscribe',subscription=dict(type=kind,coin='BTC')))
                    first=(now()//Q+1)*Q
                    buckets,marks={},{}
                    reader=asyncio.create_task(read(ws,buckets,marks,first))
                    end=first
                    try:
                        while True:
                            await asyncio.wait({reader},timeout=max(0,(end+45000-now())/1000))
                            if reader.done():await reader
                            if end==first:save(db,end,'partiel',{})
                            else:
                                bar=await snapshot(session,end)
                                if reader.done():await reader
                                save(db,end,*validate(end,buckets.pop(end,[0.,0.]),marks.get(end),bar))
                            if end%(4*Q)==0:
                                backup(db,Path(__file__).with_name('copie-'+str(end//(4*Q)%24)+'.sqlite'))
                            marks.pop(end,None)
                            end+=Q
                            if end<now()-Q:raise TimeoutError()
                    finally:
                        reader.cancel()
                        await asyncio.gather(reader,return_exceptions=True)
            except (aiohttp.ClientError,TimeoutError,ValueError,TypeError,KeyError,ConnectionError) as e:
                print(now(),'reconnexion',type(e).__name__,flush=True)
                await asyncio.sleep(5)

if __name__=='__main__':
    db=init(Path(__file__).with_name('btc.sqlite'))
    try:asyncio.run(run(db))
    finally:db.close()
