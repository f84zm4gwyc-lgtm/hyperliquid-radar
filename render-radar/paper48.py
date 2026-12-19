"""Fixed-window, read-only BTC paper simulation. No HTTP routes or account access."""
import asyncio, json, logging, math, time
from datetime import datetime
from bisect import bisect_right
from aiohttp import ClientSession,ClientTimeout
from engine import check_bar,TF_MS
from short_watch import API,assess,indicators,PARIS
from focus import profile

START=int(datetime.fromisoformat('2026-12-19T16:00:00+01:00').timestamp()*1000)
Q=900000
H=4*Q
END=START+48*H
FEE=.00045
INITIAL=10000.
LOG=logging.getLogger('paper48')
def stamp(t):
    return datetime.fromtimestamp(t/1000,PARIS).isoformat(timespec='minutes')

def validated(raw,tf,begin,end):
    step=TF_MS[tf]
    items={}
    for x in raw:
        b=check_bar(x)
        if b['s']!='BTC' or b['i']!=tf or b['t'] in items:raise ValueError('bad pair or duplicate')
        if begin<=b['t']<end:items[b['t']]=b
    if sorted(items)!=list(range(begin,end,step)):raise ValueError('missing '+tf)
    return [items[t] for t in sorted(items)]

def rates_from(rows):
    out={}
    for row in rows:
        t=int(row['time']);hour=round(t/H)*H
        v=float(row['fundingRate'])
        if row['coin']!='BTC' or abs(t-hour)>60000 or not math.isfinite(v) or abs(v)>.00501 or hour in out:raise ValueError('funding')
        out[hour]=v
    return out

def decide(bars,px):
    stats={tf:indicators(bars[tf]) for tf in ('15m','1h','4h')}
    values=[]
    for long in (True,False):
        s=assess(bars,px,stats,long)
        plan=profile(bars,stats,s,px)
        values.append((s,plan))
    return stats,values

def simulate(series,until,rates,start=START,end=END,slip=.0002,require_rates=True):
    times={k:[b['T']+1 for b in v] for k,v in series.items()}
    for tf,ts in times.items():
        if any(b-a!=TF_MS[tf] for a,b in zip(ts,ts[1:])):raise ValueError('gaps')
    pos=None
    balance=peak=INITIAL
    dd=0.
    trades=[]
    records=[]
    losses=0
    cooldown=start
    for t in range(start,min(until,end)+1,Q):
        bars={}
        for tf in ('15m','1h','4h'):
            n=bisect_right(times[tf],t)
            if n<200 or times[tf][n-1]!=t//TF_MS[tf]*TF_MS[tf]:raise ValueError('alignment '+tf)
            bars[tf]=series[tf][n-200:n]
        b=bars['15m'][-1]
        # At a 15m boundary the last 5m close is identical by construction.
        bars['5m']=[b]
        row=dict(at=stamp(t),close=b['c'])
        if pos:
            sign=pos['sign'];q=pos['qty'];sl=pos['sl'];tp=pos['tp']
            lo,hi=(b['l'],b['h']) if sign==1 else (b['h'],b['l'])
            hit_sl=sign*(lo-sl)<=0
            hit_tp=sign*(hi-tp)>=0
            exit_reason=None
            if hit_sl:
                x=sign*min(sign*sl,sign*b['o'])
                exit_reason='SL prioritaire' if hit_tp else 'SL'
            elif hit_tp:
                x=tp;exit_reason='TP1'
            elif t>=pos['deadline']:
                x=b['c'];exit_reason='fin 48 h' if t==end else 'durée 12 h'
            pos['adverse']=min(pos['adverse'],q*sign*(lo-pos['entry']))
            pos['favorable']=max(pos['favorable'],q*sign*(hi-pos['entry']))
            # Boundary funding only if still open after intrabar exits.
            if t%H==0 and not (hit_tp or hit_sl):
                if require_rates and t not in rates:raise ValueError('funding pending '+stamp(t))
                charge=q*sign*b['c']*rates.get(t,0)
                pos['funding']+=charge
                pos['payments'].append([stamp(t),rates.get(t),round(charge,6)])
            if exit_reason:
                fill=x*(1-sign*slip)
                gross=q*sign*(fill-pos['entry'])
                fees=q*(fill+pos['entry'])*FEE
                net=gross-fees-pos['funding']
                balance+=net
                losses+=int(net<0)
                cooldown=t+H
                pos.update(exit=fill,closed=stamp(t),reason=exit_reason,gross=gross,fees=fees,net=net,balance=balance,
                           slip_cost=q*slip*(pos['reference']+x))
                trades.append(pos)
                row['exit']=pos['id']
                pos=None
        if t==end:
            row.update(action='FIN',balance=balance)
        else:
            if bisect_right(times['15m'],t)>=len(series['15m']):raise ValueError('open missing')
            px=series['15m'][bisect_right(times['15m'],t)]['o']
            stats,ideas=decide(bars,px)
            row['observed']=px
            row['why']=[p['label'] if not s['active'] else (s['reason'] if p['eligible'] else 'volume et 4 h insuffisants') for s,p in ideas]
            row['checks']=[''.join(str(int(v)) for v in p['checks']) for s,p in ideas]
            row['early']=[s['side'] for s,p in ideas if p['early']]
            valid=[(s,p) for s,p in ideas if p['eligible']]
            if pos:row['action']='MAINTIEN'
            elif losses>=2 or balance<=9980 or len(trades)>=3:row['action']='LIMITE'
            elif t<cooldown:row['action']='PAUSE'
            elif end-t<H:row['action']='FIN PROCHE'
            elif len(valid)!=1:row['action']='ATTENTE'
            else:
                s,p=valid[0]
                sign=1 if s['side']=='LONG' else -1
                entry=px*(1+sign*slip)
                stop=p['stop'];out=stop*(1-sign*slip)
                unit=sign*(entry-out)+FEE*(entry+out)
                if unit<=0:raise ValueError('risk')
                q=math.floor(min(10/unit,5000/entry)*1e5)/1e5
                if q*entry<10:raise ValueError('size')
                pos=dict(id=len(trades)+1,opened=stamp(t),side=s['side'],sign=sign,qty=q,reference=px,entry=entry,
                         notional=q*entry,risk=unit*q,sl=stop,tp=p['targets'][0],deadline=min(t+12*H,end),
                         rationale=[s['reason'],s['confirm'],'volume ≥ 1,2' if p['checks'][1] else 'volume < 1,2',
                                    '4 h alignée' if p['checks'][2] else '4 h contraire'],
                         pivot=s['level'],v4_stop=s['stop'],checks=p['checks'],funding=0.,payments=[],adverse=0.,favorable=0.,
                         context={tf:{k:stats[tf][k] for k in ('close','rvol','hist','k','d','atr','ema20')} for tf in stats})
                row.update(action=s['side'],trade=pos['id'])
        equity=balance
        if pos:
            mark=b['c'] if pos['opened']!=stamp(t) else pos['reference']
            equity+=pos['qty']*(pos['sign']*(mark-pos['entry'])-FEE*pos['entry'])-pos['funding']
        peak=max(peak,equity)
        dd=max(dd,peak-equity)
        row['equity']=round(equity,4)
        records.append(row)
    summary=dict(asof=stamp(min(until,end)),complete=until>=end,initial=INITIAL,balance=balance,equity=equity,
                 drawdown=dd,positions=len(trades),wins=sum(x['net']>0 for x in trades),open_id=pos['id'] if pos else None,
                 ticks=len(records),previews=sum(bool(r.get('early')) for r in records))
    return records,trades,pos,summary

async def fetch(session,body):
    async with session.post(API,json=body,allow_redirects=False) as response:
        if response.status!=200:raise ValueError('info status '+str(response.status))
        result=await response.json()
        if not isinstance(result,list):raise ValueError('info shape')
        return result

async def read(session,until):
    series={}
    for tf in ('15m','1h','4h'):
        step=TF_MS[tf]
        begin=min(START,until)//step*step-200*step
        stop=until//step*step+(step if tf=='15m' and until<END else 0)
        raw=await fetch(session,dict(type='candleSnapshot',req=dict(coin='BTC',interval=tf,startTime=begin,endTime=stop-1)))
        series[tf]=validated(raw,tf,begin,stop)
    rates=rates_from(await fetch(session,dict(type='fundingHistory',coin='BTC',startTime=min(START,until)-2*H,endTime=until+60000)))
    return series,rates

def compact(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)

async def run():
    last=None
    old=[]
    async with ClientSession(timeout=ClientTimeout(total=10)) as session:
        while True:
            now=int(time.time()*1000)
            if now>END+7*24*H:return
            until=min(END,max(START,(now-15000)//Q*Q))
            try:
                if now<START+15000:
                    if last is None:
                        # Full preflight ending on the last closed quarter.
                        cut=(now-15000)//Q*Q
                        data,rates=await read(session,cut)
                        if not rates:raise ValueError('no funding history')
                        await asyncio.to_thread(simulate,data,cut,rates,start=cut)
                        LOG.info('P48 READY %s bars=%s rates=%s',stamp(START),[len(v) for v in data.values()],len(rates))
                        last=0
                elif last!=until:
                    series,rates=await read(session,until)
                    rows,trades,pos,summary=await asyncio.to_thread(simulate,series,until,rates)
                    if old and rows[:len(old)]!=old:
                        LOG.error('P48 REVISION historical inputs changed')
                        old=[]
                    for i in range(len(old),len(rows)):
                        delayed=now-(START+i*Q)>120000
                        LOG.info('P48 DECISION %s',compact(dict(rows[i],catchup=delayed)))
                    for trade in trades+([pos] if pos else []):
                        LOG.info('P48 TRADE %s',compact(trade))
                    LOG.info('P48 SUMMARY %s',compact(dict(summary,observed=stamp(now),coverage='15m candles')))
                    old=rows
                    last=until
                    if until==END:return
            except Exception as exc:
                LOG.warning('P48 GAP %s %s',type(exc).__name__,str(exc)[:100] if type(exc)==ValueError else '')
            await asyncio.sleep(30)
