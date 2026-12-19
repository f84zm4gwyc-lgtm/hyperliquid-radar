"""Experimental watchlist, independent of the V4 entry detector."""
import time, logging
from engine import atr
URL='https://radar-crypto-amaury-readonly-2026.onrender.com/btc-short#plan'

def profile(bars,stats,s,px):
    sign=1 if s['side']=='LONG' else -1
    high,low=('h','l') if sign==1 else ('l','h')
    m=bars['15m']
    prev=m[-25:-1]
    a=atr(m) or 0
    edge=max(sign*b[high] for b in prev)
    floor=min(sign*b[low] for b in prev)
    last=m[-1]
    c=sign*last['c']
    v=stats['15m']['rvol'] or 0
    h=stats['4h']
    aligned=sign*(h['close']-h['ema20'])>0
    pivots=[sign*b[high] for j,b in enumerate(prev) if 0<j<len(prev)-1 and
            sign*prev[j-1][high]<sign*b[high]>sign*prev[j+1][high]]
    p=px*sign
    breakout=0<c-edge<=a and 0<p-edge<=a
    rejection=bool(pivots and sign*last[low]<=floor<min(c,p) and
                   max(c,p)<=pivots[-1] and pivots[-1]-p<=2*a)
    forming=breakout or rejection
    structure=bool(s.get('reason'))
    trigger=s.get('level',sign*(pivots[-1] if rejection and not breakout else edge))
    label='Retest attendu' if breakout else 'Rupture du pivot attendue' if rejection else 'Attendre un rejet ou une cassure'
    zone=sorted([trigger,trigger+sign*a])
    volume=v>=1.2
    checks=[forming or structure,volume,aligned,bool(s['confirm']),structure,
            bool(s['active']),False]
    early=bool(forming and not structure and volume and s['confirm'] and aligned)
    k,d=stats['15m']['k'],stats['15m']['d']
    checks[-1]=k is not None and d is not None and sign*(k-d)>0
    targets=[]
    stop=None
    eligible=bool(s['active'] and (aligned or volume))
    if s['active']:
        stop=sign*min(sign*s['stop'],sign*px-stats['1h']['atr'])
        entry=px*(1+sign*.0002)
        sl=stop*(1-sign*.0002)
        risk=sign*(entry-sl)+.00045*(entry+sl)
        targets=[(entry*(sign+.00045)+r*risk)/((sign-.00045)*(1-sign*.0002)) for r in (1.5,2.5)]
        if min(stop,*targets)<=0:
            stop=None
            targets=[]
            eligible=False
    return dict(eligible=eligible,stop=stop,zone=zone,checks=checks,early=early,trigger=trigger,targets=targets,
                label=s['note'] if structure else label,side=s['side'],px=px)

async def reserve(journal,day,now):
    name='btc42:early:'+day
    if journal.remote:
        if not await journal.remote.set(name,'reserved',nx=True,ex=172800):return False
        if not await journal.remote.set('btc42:cooldown','1',nx=True,ex=8*3600):
            await journal.remote.delete(name)
            return False
    else:
        if journal.get('early_day')==day or now-float(journal.get('early_ts') or 0)<28800:return False
        journal.put('early_day',day)
        journal.put('early_ts',str(now))
    return True

async def notify(d,journal,session,hook):
    if not hook or d['storage']=='indisponible' or any(s['active'] for s in d['sides']):return
    plan=next((x for x in d['desk']['plans'] if x['early']),None)
    if not plan:return
    now=time.time()
    if not 0<=now-d['closes']['15m']/1000<300 or now-d['checked']>25:return
    if not await reserve(journal,d['time'][:10],now):return
    message=(f"🔎 PRÉALERTE {plan['side']} · Simulation BTC Hyperliquid · {d['time'][11:16]} Paris\n"
             f"{plan['px']:.0f} $ · {plan['label']} autour de {plan['trigger']:.0f} $. "
             f"Volume 15 min ×{d['stats']['15m']['rvol']:.2f}, direction 1 h et 4 h alignée. "
             f"Entrée non confirmée. <{URL}|Voir le plan>")
    async with session.post(hook,json={'text':message,'unfurl_links':False,'unfurl_media':False},allow_redirects=False) as response:
        if response.status!=200 or (await response.text()).strip()!='ok':
            raise ValueError('Slack unavailable')
        logging.info('BTC watchlist preview delivered')
