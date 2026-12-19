"""Private, read-only shadow portfolios. Reference A always uses unmodified paper48."""
from bisect import bisect_right
import math
import paper48 as ref
from paper48 import stamp, TF_MS, Q, H, FEE, INITIAL

def liquidity(bars, flow=None):
    prev=bars[-25:-1]
    high=max(x['h'] for x in prev)
    low=min(x['l'] for x in prev)
    b=bars[-1]
    return dict(high=high, low=low, sweep_high=b['h']>high>b['c'],
                sweep_low=b['l']<low<b['c'], **(flow or {}))

def gate(mode,sign,p,liq):
    if mode=='B':
        return 'volume et tendance 4 h' if all(p['checks'][1:3]) else None
    if mode=='C':
        return 'TP2 et stop suiveur'
    if mode!='D':raise ValueError('unknown variant')
    buy=liq.get('buy')
    funding=liq.get('hourly')
    if buy is None or funding is None or not 0<=buy<=1:return None
    if not math.isfinite(funding) or sign*funding>.00005:return None
    if sign*(buy-.5)<.019999999:return None
    if liq['sweep_high' if sign==1 else 'sweep_low']:return None
    return 'flux ≥ 52 %, financement maîtrisé, sans balayage contraire'

def trail(pos,bar,t):
    # Applied on next candle only, never on the high/low that moved the stop.
    sign=pos['sign']
    unit=pos['risk']/pos['qty']
    if sign*(bar['c']-pos['entry'])>=unit:
        level=bar['c']-sign*unit
        if sign*(level-pos['sl'])>0:
            pos['sl']=level
            pos['moves'].append([stamp(t),level])

def variant(mode,flows,cache,series,until,rates,start,end,slip=.0002,require_rates=True):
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
        if pos and mode=='C':trail(pos,b,t)
        if t==end:
            row.update(action='FIN',balance=balance)
        else:
            if bisect_right(times['15m'],t)>=len(series['15m']):raise ValueError('open missing')
            px=series['15m'][bisect_right(times['15m'],t)]['o']
            if t not in cache:cache[t]=ref.decide(bars,px)
            stats,ideas=cache[t]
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
                liq=liquidity(bars['15m'],flows.get(t))
                reason=gate(mode,sign,p,liq)
                row['liquidity']=liq
                if reason is None:
                    equity=balance
                    row.update(action='FILTRE',equity=round(balance,4))
                    records.append(row)
                    continue
                entry=px*(1+sign*slip)
                stop=p['stop'];out=stop*(1-sign*slip)
                unit=sign*(entry-out)+FEE*(entry+out)
                if unit<=0:raise ValueError('risk')
                q=math.floor(min(10/unit,5000/entry)*1e5)/1e5
                if q*entry<10:raise ValueError('size')
                pos=dict(id=len(trades)+1,opened=stamp(t),side=s['side'],sign=sign,qty=q,reference=px,entry=entry,
                         notional=q*entry,risk=unit*q,sl=stop,initial_sl=stop,moves=[],liquidity=liq,tp=p['targets'][int(mode=='C')],deadline=min(t+12*H,end),
                         rationale=[reason,s['reason'],s['confirm'],'volume ≥ 1,2' if p['checks'][1] else 'volume < 1,2',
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

def compare(series,until,rates,start,end,flows,slip=.0002,require_rates=True):
    cache={}
    args=(series,until,rates,start,end,slip,require_rates)
    out={'A':ref.simulate(*args)}
    for mode in 'BCD':
        out[mode]=variant(mode,flows,cache,*args)
    return out

def metrics(trades,curve):
    peak=INITIAL
    dd=0
    for value in curve:
        peak=max(value,peak)
        dd=max(dd,peak-value)
    gains=[x['net'] for x in trades if x['net']>0]
    losses=[-x['net'] for x in trades if x['net']<0]
    return dict(n=len(trades),net=round(sum(x['net'] for x in trades),2),
                win_pct=round(100*len(gains)/len(trades),1) if trades else None,
                drawdown=round(dd,2),worst=round(max(losses,default=0),2),
                gain_loss=round(sum(gains)*len(losses)/sum(losses)/len(gains),2) if gains and losses else None,
                fees=round(sum(x['fees'] for x in trades),2),
                funding=round(sum(x['funding'] for x in trades),2),
                slip=round(sum(x['slip_cost'] for x in trades),2))

def windows(data,start,end,rates,flows,slip=.0002,require_rates=True,modes='ABCD'):
    trades={k:[] for k in modes}
    curves={k:[] for k in modes}
    for t in range(start,end-48*H+1,48*H):
        stop=t+48*H
        sliced={}
        for tf,seq in data.items():
            step=TF_MS[tf]
            i=(t-seq[0]['t'])//step
            if i<200:raise ValueError('warmup')
            sliced[tf]=seq[i-200:(stop-seq[0]['t'])//step]
        results=compare(sliced,stop,rates,t,stop,flows,slip,require_rates)
        for k in modes:
            rows,closed,pos,summary=results[k]
            if pos or not summary['complete']:raise ValueError('incomplete')
            offset=curves[k][-1]-INITIAL if curves[k] else 0
            curves[k].extend(offset+r['equity'] for r in rows)
            trades[k].extend(closed)
    return {k:metrics(trades[k],curves[k]) for k in modes},trades
