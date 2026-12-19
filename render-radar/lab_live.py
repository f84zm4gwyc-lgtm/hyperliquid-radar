"""Public market feeds and private comparison. No access to wallets or notification hooks."""
import asyncio, json, time, logging, os, math, re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from collections import defaultdict
from aiohttp import ClientSession,ClientTimeout
from websockets.asyncio.client import connect
import paper48 as ref
from lab import H,Q,stamp,liquidity,compare,metrics

LOG=logging.getLogger('lab')
NS='lab:btc:dec19:v1:'
TTL=14*86400
PUBLIC={}
NY=ZoneInfo('America/New_York')
BLS='https://www.bls.gov/schedule/news_release/bls.ics'
FED=['20270127','20270317','20270428','20270609','20270728','20270915','20271027','20271117']
def calendar(ics,now):
    events={datetime.strptime(d+'1400','%Y%m%d%H%M').replace(tzinfo=NY).timestamp():'Fed · décision (heure indicative)' for d in FED}
    for block in re.sub(r'\r?\n[ \t]','',ics).split('BEGIN:VEVENT')[1:]:
        block=block.split('END:VEVENT')[0]
        if 'STATUS:CANCELLED' in block:continue
        name=re.search(r'SUMMARY:(Employment Situation|Consumer Price Index)',block,re.I)
        when=re.search(r'DTSTART(?:;TZID=[^:\n]+)?:(\d{8}T\d{6})(Z?)',block)
        if name and when:
            t=datetime.strptime(when[1],'%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc if when[2] else NY)
            events[t.timestamp()]='Emploi US' if name[1].lower().startswith('employment') else 'Inflation US · CPI'
    # BLS January 2027 schedule verified 19 Dec. Prefer live events by type.
    for date,name in [('20270108','Emploi US'),('20270113','Inflation US · CPI')]:
        if name not in events.values():
            events[datetime.strptime(date+'0830','%Y%m%d%H%M').replace(tzinfo=NY).timestamp()]=name+' (prévision)'
    return [[stamp(t*1000),events[t]] for t in sorted(events) if t>=now-1800][:6]

async def agenda():
    raw=''
    async with ClientSession(timeout=ClientTimeout(total=12)) as session:
        while True:
            PUBLIC['events']=calendar(raw,time.time())
            PUBLIC['bls']=False
            try:
                async with session.get(BLS) as r:
                    r.raise_for_status()
                    data=await r.text()
                    if 'BEGIN:VEVENT' in data:
                        raw=data
                        PUBLIC['events']=calendar(raw,time.time())
                        PUBLIC['bls']=any('Fed' not in n and 'prévision' not in n for _,n in PUBLIC['events'])
            except Exception as e:LOG.warning('LAB calendar %s',type(e).__name__)
            await asyncio.sleep(3600)

async def tape(buckets):
    # Independent stream. A reconnect invalidates the partial interval.
    while True:
        try:
            async with connect('wss://api.hyperliquid.xyz/ws',ping_interval=20,open_timeout=12) as ws:
                await ws.send(json.dumps(dict(method='subscribe',subscription=dict(type='trades',coin='BTC'))))
                first=(int(time.time()*1000)//Q+1)*Q
                async for msg in ws:
                    doc=json.loads(msg)
                    if doc.get('channel')!='trades':continue
                    for x in doc['data']:
                        t=int(x['time'])//Q*Q
                        if t<first or x['coin']!='BTC' or x['side'] not in ('A','B'):continue
                        if t>time.time()*1000:continue
                        size=float(x['sz'])
                        if not math.isfinite(size) or size<=0:raise ValueError('volume')
                        buckets[t][int(x['side']=='B')]+=size
        except Exception as e:LOG.warning('LAB tape %s',type(e).__name__)
        finally:buckets.clear()
        await asyncio.sleep(5)

def flow(bucket,b,mark):
    if not bucket or not mark:return {}
    sell,buy=bucket
    total=buy+sell
    if not total or abs(total-b['v'])>max(.00001,b['v']*.0001):return {}
    return dict(buy=buy/total,hourly=mark['funding_rate'],oi=mark['open_interest'])

async def load(session,start,until,end):
    series={}
    for tf in ('15m','1h','4h'):
        step=ref.TF_MS[tf]
        begin=start//step*step-200*step
        stop=until//step*step+(step if tf=='15m' and until<end else 0)
        raw=await ref.fetch(session,dict(type='candleSnapshot',req=dict(coin='BTC',interval=tf,startTime=begin,endTime=stop-1)))
        series[tf]=ref.validated(raw,tf,begin,stop)
    rates=ref.rates_from(await ref.fetch(session,dict(type='fundingHistory',coin='BTC',startTime=start-H,endTime=until+60000)))
    return series,rates

async def monitor(engine,db,buckets):
    now=int(time.time()*1000)
    # First full interval after initialization, no retrospective fill of order flow.
    await db.set(NS+'start',(now//Q+2)*Q,nx=True)
    start=int(await db.get(NS+'start'))
    end=start+48*H
    LOG.info('LAB START %s → %s',stamp(start),stamp(end))
    last=0
    marks={}
    async with ClientSession(timeout=ClientTimeout(total=12)) as session:
        while True:
            now=int(time.time()*1000)
            m=engine.mark.get('BTC',{})
            if m and abs(now-m['_ts']*1000)<15000 and m['open_interest']>0:
                marks[int(m['_ts']*1000)//Q*Q+Q]=m.copy()
            cut=(now-45000)//Q*Q
            for d in (marks,buckets):
                for key in list(d):
                    if key<cut-6*Q:del d[key]
            if cut!=last:
                active=start<=cut<=end
                # Recover the final window even if the free service slept through its end.
                pending=cut>end and cut<end+30*24*H and not await db.get(NS+'final')
                until=end if pending else cut
                data,rates=await load(session,start if active or pending else cut,until,end if active or pending else cut)
                bars=data["15m"][:-1] if active and cut<end else data['15m']
                mark=marks.get(until)
                if mark and not 0<=until-mark['_ts']*1000<20000:mark=None
                f=flow(buckets.get(until-Q),bars[-1],mark)
                if mark:
                    await db.set(NS+'oi:'+str(until),mark['open_interest'],ex=86400,nx=True)
                prev=await db.get(NS+'oi:'+str(until-H))
                oi=mark['open_interest'] if mark else None
                change=oi/float(prev)-1 if prev and oi else None
                info=liquidity(bars,f)
                window=bars[-24:]
                volume=sum(b['v'] for b in window)
                info['anchor']=sum((b['c']+b['l']+b['h'])*b['v']/3 for b in window)/volume if volume else bars[-1]['c']
                info.update(asof=until,oi=oi,delta=change,hourly=mark['funding_rate'] if mark else None)
                PUBLIC['flow']=info
                if active or pending:
                    await db.hsetnx(NS+'flow',str(until),ref.compact(f))
                    await db.expire(NS+'flow',TTL)
                    flows={int(k):json.loads(v) for k,v in (await db.hgetall(NS+'flow')).items()}
                    out=await asyncio.to_thread(compare,data,until,rates,start,end,flows)
                    for k,(rows,trades,pos,s) in out.items():
                        result=dict(summary=s,metrics=metrics(trades,[r['equity'] for r in rows]),
                                    trades=trades,position=pos,decisions=rows)
                        await db.set(NS+k,ref.compact(result),ex=TTL)
                        LOG.info('LAB %s %s %s',k,ref.compact(s),ref.compact(result['metrics']))
                        for x in trades+([pos] if pos else []):
                            if await db.set(NS+k+x['opened']+str('net' in x),1,nx=True,ex=TTL):
                                LOG.info('LAB TRADE %s %s',k,ref.compact(x))
                    LOG.info('LAB COVERAGE %d/%d',sum(bool(v) for v in flows.values()),(until-start)//Q+1)
                    if until==end:await db.set(NS+'final',1,ex=35*86400)
                if pending:continue
                last=cut
                LOG.info('LAB FLOW %s',ref.compact(info))
            await asyncio.sleep(5)

async def run(engine):
    from redis.asyncio import Redis
    import lab_history
    buckets=defaultdict(lambda:[0.,0.])
    async with Redis.from_url(os.environ['RADAR_CACHE_URL'],decode_responses=True,socket_timeout=5,socket_connect_timeout=5) as db:
        tasks=[asyncio.create_task(f) for f in (agenda(),tape(buckets),lab_history.run(db))]
        try:
            while True:
                try:await monitor(engine,db,buckets)
                except Exception as e:
                    LOG.warning('LAB retry %s %s',type(e).__name__,str(e)[:80] if isinstance(e,ValueError) else '')
                    await asyncio.sleep(35)
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
