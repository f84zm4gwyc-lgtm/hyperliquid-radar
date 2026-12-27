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
    return datetime.fromtimestamp(ms/1000, PARIS).strftime("%d/%m %H:%M:%S")


FEE, SLIP = .00045, .0002
Q = H//4

def pnl(side, quote, exit_level):
    sign=1 if side=='LONG' else -1
    entry=quote*(1+sign*SLIP)
    fill=exit_level*(1-sign*SLIP)
    return sign*(fill-entry)-FEE*(entry+fill)


def plan(d, x, now, setup):
    side=x['side']
    sign=1 if side=='LONG' else -1
    px=d['ask'] if sign==1 else d['price']
    stop=setup['stop']
    target=setup['levels'][0]
    entry=px*(1+sign*SLIP)
    loss=-pnl(side,px,stop)
    gain=pnl(side,px,target)
    if not all(math.isfinite(v) and v>0 for v in (px,entry,stop,target,loss,gain)):return
    if sign*(px-stop)<=0 or gain<1.5*loss:return
    q=math.floor(min(25/loss,5000/entry)*1e5)/1e5
    if not 500<=q*entry<=5000 or q*loss>=q*entry/10:return
    # Worst quoted price that still yields 1.5 R and respects the risk budget.
    slope=(1+sign*SLIP)*(1+sign*FEE)
    room=min((gain-1.5*loss)/(2.5*slope),(25/q-loss)/slope)
    limit=px+sign*room
    return dict(limit=limit,side=side,at=x['at'],opened=now,entry=entry,quote=px,qty=q,
                risk=q*loss,stop=stop,initial=stop,target=target,reward=q*gain,
                ratio=gain/loss,level=setup['level'],reason=setup['reason'],
                confirm=setup['confirm'],cursor=now//300000*300000,
                deadline=now+7*24*H-now%300000,until=now//Q*Q+120000)


def eligible(p,d,now):
    if not p or not p.get('until') or not p['opened']<=now<p['until']:return False
    side=p['side']
    px=d['ask'] if side=='LONG' else d['price']
    loss=-pnl(side,px,p['stop'])
    sign=1 if side=="LONG" else -1
    return (sign*(px-p["level"])>0 and sign*(px-p["limit"])<=0 and pnl(side,px,p["target"])>0 and 0<loss*p['qty']<=25 and pnl(side,px,p['target'])>=1.5*loss
            and any(a['side']==side and a['active'] and a['level']==p['level']
                    and a['levels'][0]==p['target'] and a['stop']==p['stop'] for a in d['sides']))


def settle(p,raw,why,now):
    sign=1 if p['side']=='LONG' else -1
    out=raw*(1-sign*SLIP)
    fees=FEE*p['qty']*(out+p['entry'])
    net=sign*(out-p['entry'])*p['qty']-fees
    p.update(exit=out,closed=now,fees=fees,net=net,outcome=why)
    return 'Sortie',f"{why} · sortie estimée {out:.2f} $ · net {net:+.2f} USDC hors financement."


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
            if 'target' in p:
                return settle(p,sign*min(sign*b['o'],sign*p['stop']) if t>=p['opened'] else observed,'Invalidation SL',end)
            return 'Sortie',f"Stop {p['stop']:.2f} $ touché."
        if 'target' in p:
            best=b['c'] if t<p['opened'] else b['h' if sign==1 else 'l']
            if sign*(best-p['target'])>=0:return settle(p,p['target'],'TP',end)
        p['cursor']=end
        if end>=p['deadline']:
            if 'target' in p:return settle(p,b['c'],'Durée maximale',end)
            return 'Sortie','Durée maximale de 7 jours.'
        if end%EIGHT==0 and 'target' not in p:
            close=history[end-EIGHT]['c']
            p['stop']=sign*max(sign*p['stop'],sign*close-p['distance'])
    px=d['price'] if sign==1 else d['ask']
    if sign*(px-p['stop'])<=0:
        if 'target' in p:return settle(p,px,'Invalidation SL',now)
        return 'Sortie',f"Stop {p['stop']:.2f} $ franchi."
    if 'target' in p and sign*(px-p['target'])>=0:return settle(p,p['target'],'TP',now)
    if p['stop']!=old:
        return 'Stop suiveur',f"{old:.2f} $ → {p['stop']:.2f} $ · clôture {stamp(p['cursor']//EIGHT*EIGHT)} Paris."
    return None


def advance(state,d,bars,now):
    x=d['desk']['swing']
    if not x or x['at']!=now//EIGHT*EIGHT or not 0<=now-d['checked']*1000<=30000:
        raise ValueError('stale')
    if any(d['closes'][tf]!=now//n*n for tf,n in [('5m',300000),('4h',4*H)]):
        raise ValueError('boundary')
    if any(d['closes'][tf]!=now//n*n for tf,n in [('15m',Q),('1h',H)]):raise ValueError('boundary')
    p=state.get('position')
    if p:
        update=track(p,bars,d,now)
        if not update:
            if p.get('until') and not eligible(p,d,now):
                early=now<p['until']
                p['until']=0
                if early:return 'Invalidation',p['side'],'Nouvelle entrée hors critères. Position simulée toujours suivie.'
            return None
        kind,body=update
        if kind=='Sortie':
            state.pop('position')
            state['pause']=now+H
            if 'net' in p:
                state['closed']=(state.get('closed',[])+[p])[-100:]
                state['net']=state.get('net',0)+p['net']
                state['peak']=max(state.get('peak',0),state['net'])
        return kind,p['side'],body
    pending=state.get('pending')
    if pending and now>=pending['end']:
        state.pop('pending')
        if x['at']!=pending['end'] or x['side']!=pending['side']:
            return 'Invalidation',pending['side'],'Préalerte expirée sans rejet 8 h confirmé. Aucune entrée.'
    if state.get('armed') and state['armed']['end']<=now:
        return 'Invalidation',state.pop('armed')['side'],'Fenêtre 8 h terminée sans entrée admissible.'
    daily=sum(t['net'] for t in state.get('closed',[]) if t['closed']//86400000==now//86400000)
    if now<state.get('pause',0) or state.get('peak',0)-state.get('net',0)>=500 or daily-25 < -100:
        d['wait8']='Pause de sécurité de la simulation.'
        return
    if x['side'] in ('LONG','SHORT') and state.get('last')!=x['at']:
        side=x['side']
        setup=next(a for a in d['sides'] if a['side']==side)
        d['wait8']=setup['note'] if not setup['active'] else 'Ratio net inférieur à 1,5 ou taille incompatible.'
        p=plan(d,x,now,setup) if setup['active'] and setup.get('confirm') else None
        if p and now-d['closes']['15m']<120000 and eligible(p,d,now):
            state.pop('armed',None)
            state.update(position=p,last=x['at'])
            return 'Confirmation',side,(
                f"Entrée validée en simulation · rejet 8 h · {p['reason']} · {p['confirm']}. "
                f"Cours {p['quote']:.2f} $ · limite de prix {p['limit']:.2f} $ · entrée estimée {p['entry']:.2f} $ · SL {p['stop']:.2f} $ · TP {p['target']:.2f} $. "
                f"{p['qty']:.5f} BTC · ×5 · marge {p['qty']*p['entry']/5:.2f} USDC. "
                f"Risque {p['risk']:.2f} · gain cible {p['reward']:.2f} USDC · ratio net {p['ratio']:.2f} hors financement. "
                f"Vérifier sur le radar avant {stamp(p['until'])} Paris. Aucune entrée si le plan a expiré.")
        if p:d['wait8']='Clôture 15 min trop ancienne. Attendre la suivante.'
        if 'armed' not in state and pending:
            state['armed']=dict(side=side,end=x['at']+EIGHT)
    if state.get('armed'):return
    side=preview(d,bars,x,now)
    day=datetime.fromtimestamp(now/1000,PARIS).date().isoformat()
    if side and state.get('day')!=day and now-state.get('early',0)>=EIGHT:
        state.update(day=day,early=now,pending=dict(side=side,end=x['at']+EIGHT))
        level=x['low'] if side=='LONG' else x['high']
        return 'Préalerte',side,f"Zone de rejet autour de {level:.2f} $. Attendre la clôture du {stamp(x['at']+EIGHT)} Paris. Puis attendre le signal 15 min, la confirmation 1 h et un ratio net ≥ 1,5. Aucune entrée."


async def notify(d,journal,session,hook,bars):
    db=journal.remote
    if not db or d['storage']!='partagé':raise ValueError('storage')
    raw=await db.get(KEY)
    state=json.loads(raw or '{}')
    now=int(time.time()*1000)
    state.setdefault('started',now)
    if now<state.get('updated',0):raise ValueError('clock')
    if not 0<=now-d['quote_ms']<=15000:raise ValueError('quote')
    event=advance(state,d,bars,now)
    d['decision8']=dict(version=2,valid=eligible(state.get('position'),d,now),at=now)
    if event:
        kind,side,body=event
        state['event']=dict(kind=kind,side=side,body=body,at=now,status='incertain' if hook else 'désactivé')
        state['events']=(state.get('events',[])+[state['event']])[-100:]
    packed=json.dumps(state,allow_nan=False)
    if packed!=(raw or '{}'):
        state['updated']=now
        packed=json.dumps(state,allow_nan=False)
        if not await db.eval(CAS,1,KEY,raw or '',packed):raise ValueError('concurrent')
    d['watch8']=state
    d['failure']=''
    if event and hook:
        if kind=='Confirmation' and (time.time()*1000-d['quote_ms']>15000 or not eligible(state['position'],d,int(time.time()*1000))):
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
