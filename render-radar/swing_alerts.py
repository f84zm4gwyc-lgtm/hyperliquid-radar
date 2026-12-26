"""Read-only BTC alerts. One shared, simulated position; never place orders."""
import json, logging, math, time
from datetime import datetime
from zoneinfo import ZoneInfo
from desk import EIGHT, swing_bars

PARIS = ZoneInfo("Europe/Paris")
H = 3600000
KEY = "btc8:watch:v1"
LINK = "https://radar-crypto-amaury-readonly-2026.onrender.com/btc-short#overview"
CAS = """
local current = redis.call('GET',KEYS[1]) or ''
if current ~= ARGV[1] then return 0 end
redis.call('SET',KEYS[1],ARGV[2])
return 1
"""


def stamp(ms):
    return datetime.fromtimestamp(ms/1000, PARIS).strftime("%d/%m %H:%M")


def plan(d, x, now):
    side = x['side']
    sign = 1 if side == 'LONG' else -1
    entry = (d['ask'] if sign == 1 else d['price'])*(1+sign*.0002)
    stop = entry-sign*x['distance']
    fill = stop*(1-sign*.0002)
    unit = sign*(entry-fill)+.00045*(entry+fill)
    if not all(math.isfinite(v) and v>0 for v in (entry,stop,unit,x['distance'])):
        return None
    qty = math.floor(min(25/unit,5000/entry)*1e5)/1e5
    if qty*entry < 500 or sign*((d['price'] if sign==1 else d['ask'])-stop)<=0:
        return None
    return dict(side=side, at=x['at'], opened=now, entry=entry, qty=qty,
                risk=qty*unit, stop=stop, initial=stop, distance=x['distance'],
                cursor=x['at'], deadline=x['at']+21*EIGHT)


def preview(d, bars, x, now):
    if not 0 < x['at']+EIGHT-now <= H:
        return None
    part = [b for b in bars['5m'] if b['t']>=x['at']]
    if not part or part[0]['t']!=x['at']: return None
    px=d['mark']
    if min(b['l'] for b in part)<x['low'] and px>max(x['low'],part[0]['o']):
        return 'LONG'
    if max(b['h'] for b in part)>x['high'] and px<min(x['high'],part[0]['o']):
        return 'SHORT'


def track(p, bars, d, now):
    """Recover completed intervals chronologically, always checking the old stop first."""
    sign = 1 if p['side']=='LONG' else -1
    history = {b['t']:b for b in swing_bars(bars['4h'])}
    lookup = [{b['t']:b for b in bars[k]} for k in ('5m','15m','1h','4h')]
    old = p['stop']
    while p['cursor']+300000<=now:
        t=p['cursor']
        b=next((m[t] for m in lookup if t in m),None)
        if b is None: raise ValueError('gap')
        end=b['T']+1
        if end>now or end<=t: raise ValueError('invalid interval')
        # Opening interval may include a price from before confirmation.
        observed = b['c'] if t<p['opened'] else b['l' if sign==1 else 'h']
        if sign*(observed-p['stop'])<=0:
            return 'Sortie',f"Stop {p['stop']:.2f} $ touché sur la bougie close le {stamp(end)} Paris."
        p['cursor']=end
        if end>=p['deadline']:
            return 'Sortie',f"Durée maximale de 7 jours atteinte le {stamp(end)} Paris."
        if end%EIGHT==0:
            close=history[end-EIGHT]['c']
            p['stop']=sign*max(sign*p['stop'],sign*close-p['distance'])
    px=d['price'] if sign==1 else d['ask']
    if sign*(px-p['stop'])<=0:
        return 'Sortie',f"Stop {p['stop']:.2f} $ franchi. Cours observé {px:.2f} $."
    if p['stop']!=old:
        return 'Stop suiveur',f"{old:.2f} $ → {p['stop']:.2f} $ · clôture {stamp(p['cursor']//EIGHT*EIGHT)} Paris."
    return None


def advance(state,d,bars,now):
    x=d['desk']['swing']
    if not x or x['at']!=now//EIGHT*EIGHT or not 0<=now-d['checked']*1000<=30000:
        raise ValueError('stale')
    if any(d['closes'][tf]!=now//n*n for tf,n in [('5m',300000),('4h',4*H)]):
        raise ValueError('boundary')
    p=state.get('position')
    if p:
        update=track(p,bars,d,now)
        if not update:return None
        kind,body=update
        if kind=='Sortie':
            state.pop('position')
            state['pause']=now+H
        return kind,p['side'],body
    r=x['review']
    if not r or r['end']!=d['closes']['4h'] or r['blocked'] or now<state.get('pause',0):
        return None
    if x['side'] in ('LONG','SHORT') and 0<=now-x['at']<120000 and d['checked']*1000>=x['at']:
        if state.get('last')==x['at']:return None
        p=plan(d,x,now)
        if not p:return None
        state.update(position=p,last=x['at'])
        return 'Confirmation',p['side'],(
            f"Rejet confirmé à {stamp(x['at'])} Paris · entrée estimée {p['entry']:.2f} $ · SL {p['stop']:.2f} $.\n"
            f"{p['qty']:.5f} BTC · {p['qty']*p['entry']:.2f} USDC · ×5 · marge {p['qty']*p['entry']/5:.2f} USDC.\n"
            f"Risque estimé {p['risk']:.2f} USDC hors financement et gaps. Stop suiveur 8 h, sans TP fixe, 7 jours max.")
    side=preview(d,bars,x,now)
    day=datetime.fromtimestamp(now/1000,PARIS).date().isoformat()
    if side and state.get('day')!=day and now-state.get('early',0)>=EIGHT:
        state.update(day=day,early=now)
        level=x['low'] if side=='LONG' else x['high']
        return 'Préalerte',side,f"Rejet possible à {level:.2f} $. Attendre la clôture du {stamp(x['at']+EIGHT)} Paris. Entrée non confirmée."


async def notify(d,journal,session,hook,bars):
    db=journal.remote
    if not db or d['storage']!='partagé':raise ValueError('storage')
    raw=await db.get(KEY)
    state=json.loads(raw or '{}')
    now=int(time.time()*1000)
    state.setdefault('started',now)
    if now<state.get('updated',0):raise ValueError('clock')
    event=advance(state,d,bars,now)
    if event:
        kind,side,body=event
        state['event']=dict(kind=kind,side=side,body=body,at=now,status='incertain' if hook else 'désactivé')
    packed=json.dumps(state,allow_nan=False)
    if packed!=(raw or '{}'):
        state['updated']=now
        packed=json.dumps(state,allow_nan=False)
        if not await db.eval(CAS,1,KEY,raw or '',packed):raise ValueError('concurrent')
    d['watch8']=state
    d['failure']=''
    if event and hook:
        if kind=='Confirmation' and time.time()*1000-state['last']>=120000:
            raise ValueError('expired')
        msg=f"*{kind} {side} · Simulation BTC 8 h* · {stamp(now)} Paris\n{body}\n<{LINK}|Radar Hyperliquid> · Aucun ordre réel"
        # Reserve before posting. Never retry a timeout with unknown receipt.
        async with session.post(hook,json={'text':msg,'unfurl_links':False,'unfurl_media':False},allow_redirects=False) as res:
            ok=res.status==200 and (await res.text()).strip()=='ok'
        state['event']['status']='envoyé' if ok else 'échec'
        await db.eval(CAS,1,KEY,packed,json.dumps(state,allow_nan=False))
        logging.info('BTC8 Slack %s %s',kind,state['event']['status'])
    if state.get('event',{}).get('status') in ('incertain','échec'):
        d['failure']='Dernier envoi non confirmé'
