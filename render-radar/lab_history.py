"""Finite six-month replay of BTCUSDT USD-M on Binance, using verified public archives."""
import asyncio, csv, hashlib, io, logging, math, zipfile, json
from datetime import datetime,timezone
from aiohttp import ClientSession,ClientTimeout
from lab import H,Q,metrics,compare
from engine import check_bar
from paper48 import compact,stamp

LOG=logging.getLogger('history')
PREFIX='lab:hist:202606:v1:'
ROOT='https://data.binance.vision/data/futures/um/monthly/'
def month(m):return int(datetime(2026,m,1,tzinfo=timezone.utc).timestamp()*1000)
START,END=month(6),month(12)

async def read(session,path):
    async with session.get(ROOT+path) as r:
        if r.status!=200:raise ValueError('archive '+path+' HTTP '+str(r.status))
        return await r.read()

async def archive(session,path):
    raw=await read(session,path)
    checksum=(await read(session,path+'.CHECKSUM')).decode().split()[0]
    if hashlib.sha256(raw).hexdigest()!=checksum:raise ValueError('checksum')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist())!=1 or z.infolist()[0].file_size>8000000:raise ValueError('size')
        return [r for r in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode('utf-8-sig'))) if r and r[0].isdigit()]

def aggregate(seq,step,tf):
    out=[]
    for i in range(0,len(seq),step):
        group=seq[i:i+step]
        out.append(check_bar(dict(s='BTC',i=tf,t=group[0]['t'],T=group[-1]['T'],o=group[0]['o'],c=group[-1]['c'],
                    l=min(b['l'] for b in group),h=max(b['h'] for b in group),v=sum(b['v'] for b in group))))
    return out

async def dataset(session):
    bars=[]
    rates={}
    buys={}
    for m in range(4,12):
        key='2026-%02d.zip'%m
        raw=await archive(session,'klines/BTCUSDT/15m/BTCUSDT-15m-'+key)
        if [int(r[0]) for r in raw]!=list(range(month(m),month(m+1),Q)):raise ValueError('gap '+key)
        for r in raw:
            b=check_bar(dict(s='BTC',i='15m',t=r[0],T=r[6],o=r[1],h=r[2],l=r[3],c=r[4],v=r[5]))
            bars.append(b)
            if not 0<=float(r[9])<=b['v']:raise ValueError('taker')
            if b['v']:buys[b['T']+1]=float(r[9])/b['v']
        for r in await archive(session,'fundingRate/BTCUSDT/BTCUSDT-fundingRate-'+key):
            t=round(int(r[0])/H)*H
            val=float(r[2])
            if abs(int(r[0])-t)>60000 or int(r[1])!=8 or not abs(val)<.01 or t in rates:raise ValueError('funding')
            rates[t]=val
        await asyncio.sleep(.2)
    if sorted(rates)!=list(range(month(4),END,8*H)):raise ValueError('funding gap')
    # Only use a rate published BEFORE the decision, normalized to one hour.
    flows={t:dict(buy=v,hourly=rates[(t-1)//(8*H)*(8*H)]/8) for t,v in buys.items() if t>=START}
    hourly={t:rates.get(t,0.) for t in range(START,END,H)}
    return {'15m':bars,'1h':aggregate(bars,4,'1h'),'4h':aggregate(bars,16,'4h')},hourly,flows

def pair(data,rates,flows,t):
    stop=t+48*H
    series={}
    for tf,step in [('15m',Q),('1h',H),('4h',4*H)]:
        i=(t-month(4))//step
        series[tf]=data[tf][i-200:i+48*H//step]
    report={}
    for bp in (2,5):
        for k,(rows,trades,pos,s) in compare(series,stop,rates,t,stop,flows,bp/10000).items():
            if pos or not s['complete']:raise ValueError('incomplete')
            report[k+str(bp)]=dict(curve=[round(r['equity']-10000,4) for r in rows],trades=trades)
    return report

def summarize(windows):
    result={}
    for k in windows[0]:
        equity=[]
        trades=[]
        for w in windows:
            start=equity[-1] if equity else 10000
            equity.extend(start+x for x in w[k]['curve'])
            trades.extend(w[k]['trades'])
        result[k]=metrics(trades,equity)
    return result

async def replay(db):
    if await db.get(PREFIX+'result'):return
    async with ClientSession(timeout=ClientTimeout(total=25)) as session:
        data,rates,flows=await dataset(session)
    LOG.info('HISTORY validated BTCUSDT Binance UM %d bars',len(data['15m']))
    windows=[]
    for i,t in enumerate(range(START,END-48*H+1,48*H)):
        key=PREFIX+str(i)
        existing=await db.get(key)
        if existing:
            windows.append(json.loads(existing))
            continue
        w=await asyncio.to_thread(pair,data,rates,flows,t)
        await db.set(key,compact(w),ex=14*86400)
        windows.append(w)
        if i%10==0:LOG.info('HISTORY %d windows',i+1)
        await asyncio.sleep(.6)
    result=dict(start=stamp(START),end=stamp(t+48*H),windows=len(windows),all=summarize(windows),
                last30=summarize(windows[-15:]))
    await db.set(PREFIX+'result',compact(result),ex=30*86400)
    LOG.info('HISTORY RESULT %s',compact(result))

async def run(db):
    await asyncio.sleep(25)
    for delay in (180,1800,21600):
        try:
            await replay(db)
            return
        except Exception as e:
            LOG.warning('HISTORY unavailable %s %s',type(e).__name__,str(e)[:120] if isinstance(e,ValueError) else '')
            await asyncio.sleep(delay)
