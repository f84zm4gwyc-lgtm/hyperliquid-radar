"""BTC monitoring only. No account or order endpoints."""
import asyncio
import desk
import position
import focus
import logging
import json
from radar_store import Journal
import math
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from aiohttp import ClientSession, ClientTimeout, web
from engine import TF_MS, check_bar, atr

LOG = logging.getLogger("short")
PARIS = ZoneInfo("Europe/Paris")
API = "https://api.hyperliquid.xyz/info"


def smooth(xs, n, alpha):
    out = [sum(xs[:n])/n]
    for x in xs[n:]:
        out.append(out[-1] + alpha*(x-out[-1]))
    return out


def indicators(bars):
    c = [b["c"] for b in bars]
    line = [a-b for a,b in zip(smooth(c,12,2/13)[14:], smooth(c,26,2/27))]
    signal = smooth(line,9,0.2)
    diff = [b-a for a,b in zip(c,c[1:])]
    up = smooth([max(x,0) for x in diff],14,1/14)
    down = smooth([max(-x,0) for x in diff],14,1/14)
    rsi = [100*a/(a+b) if a+b else 50 for a,b in zip(up,down)]
    st = []
    for i in range(len(rsi)-5,len(rsi)):
        w = rsi[i-13:i+1]
        span = max(w)-min(w)
        if not span:
            st = []
            break
        st.append(100*(w[-1]-min(w))/span)
    k = [sum(st[i-2:i+1])/3 for i in range(2,len(st))]
    volume = sum(b.get("v",0) for b in bars[-21:-1])/20
    tr = [max(b["h"]-b["l"], abs(b["h"]-p), abs(b["l"]-p)) for b,p in zip(bars[1:],c)]
    return dict(ema20=smooth(c,20,2/21)[-1], ema50=smooth(c,50,2/51)[-1],
                close=c[-1], rsi=rsi[-1], atr=smooth(tr,14,1/14)[-1],
                rvol=bars[-1]["v"]/volume if volume else None,
                macd=line[-1], signal=signal[-1], hist=line[-1]-signal[-1],
                previous=line[-2]-signal[-2], k=k[-1] if k else None,
                d=sum(k)/3 if k else None)


def assess(bars, px, stats, long=False):
    """Use oriented prices so that both directions have identical break/retest rules."""
    side = "LONG" if long else "SHORT"
    sign = 1 if long else -1
    top, bottom = ("h","l") if long else ("l","h")
    def high(b): return sign*b[top]
    def low(b): return sign*b[bottom]
    def close(b): return sign*b["c"]
    m, h = bars["15m"], bars["1h"]
    a = atr(m)
    base, first, last = m[-26:-2],m[-2],m[-1]
    ceiling = max(map(high,base))
    floor = min(map(low,base))
    swings = [high(b) for i,b in enumerate(base) if 0<i<len(base)-1
              and high(base[i-1])<high(b)>high(base[i+1])]
    mac = stats["1h"]
    if close(h[-1]) > high(h[-2]):
        confirm = "Clôture 1 h au-dessus du sommet précédent" if long else "Clôture 1 h sous le creux précédent"
    elif sign*mac["hist"] > max(0,sign*mac["previous"]):
        confirm = "MACD 1 h positif en hausse" if long else "MACD 1 h négatif en baisse"
    else:
        confirm = None
    state = dict(side=side, confirm=confirm, active=False,
                 note="Attente d’une cassure ou d’un rejet en 15 min")
    def wait(note):
        return dict(state, note=note)
    if not a:
        return wait("Volatilité insuffisante")
    if (swings and low(first)<=floor and floor<close(first)<=swings[-1]
            and close(last)>swings[-1]):
        level = swings[-1]
        reason = "Rebond puis franchissement du sommet" if long else "Rejet puis rupture du creux"
    elif close(first)>ceiling and low(last)<=ceiling and close(last)>ceiling:
        level = ceiling
        reason = "Résistance franchie puis défendue" if long else "Support cassé puis reprise échouée"
    else:
        prev = m[-25:-1]
        edge = max(map(high,prev))
        if close(last)>edge:
            return wait(f"Cassure à {sign*edge:,.0f} $ · retour sur le niveau attendu")
        if low(last)<=min(map(low,prev))<close(last):
            return wait("Rejet détecté · rupture du pivot attendue")
        return state
    state.update(level=sign*level,reason=reason)
    if not confirm:
        return wait("Structure 15 min détectée · confirmation 1 h absente")
    if not level < sign*px <= level+a or close(bars["5m"][-1])<=level:
        return wait("Prix hors zone ou clôture 5 min défavorable")
    stop = min(low(first),low(last))-0.1*a
    liq = px*(1-sign*0.05)/(1-sign*0.0125)
    if stop <= sign*liq:
        return wait("Invalidation trop éloignée pour le scénario ×20 isolé")
    if any(low(b)<=stop or close(b)<=level for b in bars["5m"] if b["t"]>last["T"]):
        return wait("Scénario invalidé en 5 min")
    targets = sorted({high(b) for tf in ("15m","1h","4h")
                      for i,b in enumerate(bars[tf]) if 0<i<len(bars[tf])-1
                      and high(bars[tf][i-1])<high(b)>high(bars[tf][i+1])
                      and high(b)>sign*px+0.1*a})
    if not targets:
        return wait("Aucun pivot suivant identifiable")
    levels = [sign*targets[0]] + [sign*x for x in targets if x>targets[0]+0.5*a][:1]
    def net(out):
        ratio=out*(1-sign*0.0002)/(px*(1+sign*0.0002))
        return round(10000*(sign*(ratio-1)-0.00045*(1+ratio)),2)
    state.update(active=True,note=reason,stop=sign*stop,levels=levels,price=px,
                 net_target=net(levels[0]),net_stop=net(sign*stop))
    state["resistances" if long else "supports"] = levels
    return state


def setup(bars, px, stats):
    s = assess(bars,px,stats)
    return s if s["active"] else None


async def closed(session, tf, now, cache):
    step = TF_MS[tf]
    end = now//step*step
    if tf not in cache or cache[tf][-1]["T"]+1 != end:
        req = dict(coin="BTC", interval=tf, startTime=end-200*step, endTime=end-1)
        async with session.post(API,json=dict(type="candleSnapshot",req=req)) as r:
            r.raise_for_status()
            raw = await r.json()
        rows = [check_bar(b) for b in raw if int(b["T"]) < end]
        if (len(rows)<150 or rows[-1]["T"]+1!=end or
            any(b["s"]!="BTC" or b["i"]!=tf for b in rows) or
            any(y["t"]-x["t"]!=step for x,y in zip(rows,rows[1:]))):
            raise ValueError("incomplete")
        cache[tf] = rows
    return cache[tf]


def message(data, s):
    px = data["price"]
    levels = " / ".join(f"{x:.0f}" for x in s["supports"])
    warning="Objectif sous les frais estimés. " if s["net_target"]<=0 else ""
    return (f"SIMULATION · {warning}BTC perp · Hyperliquid · Bid · {data['time']} Paris · {px:.0f} $\n"
            f"MACD 4 h (hist.) {data['stats']['4h']['hist']:+.1f} · "
            f"Short potentiel · {s['reason']} à {s['level']:.0f} $ (15 min), {s['confirm']}.\n"
            f"Invalidation {s['stop']:.0f} $ · supports {levels} $ · "
            f"perte théorique {abs(s['net_stop']):.2f} USDC sur 500 ×20, net au premier pivot {s['net_target']:+.2f} USDC (0,045 % frais + 0,02 % glissement par côté, hors financement). "
            f"Liquidation isolée estimée {px*1.05/1.0125:.0f} $. Aucun ordre. <{focus.URL}|Plan de trade>.")


def verified_bid(engine, now):
    mark = engine.mark.get("BTC", {})
    book = engine.book.get("BTC", {})
    if not engine.connected or any(not 0 <= now-q.get("_ts",0) < 30 for q in (book, mark)):
        raise ValueError("stale quote")
    bid, ask, ref = book["bid"], book["ask"], mark["mark"]
    if not (0 < bid < ask and math.isfinite(ask) and math.isfinite(ref)
            and ask-bid <= bid*0.0005 and abs(ref-bid) <= bid*0.002):
        raise ValueError("unreliable quote")
    return bid


async def watch(app):
    cache = {}
    hook = os.getenv("BTC_SHORT_SLACK_WEBHOOK","").strip()
    if not hook.startswith("https://hooks.slack.com/services/T0CB33N2TNH/"):
        hook = ""
    engine = app["engine"]
    db = engine.conn
    db.execute("CREATE TABLE IF NOT EXISTS short_sent(day TEXT PRIMARY KEY)")
    db.commit()
    charts = {}
    monitor = position.Monitor()
    blocked = app.get("reader_state",{}).setdefault("blocked",{})
    state = app.get("reader_state",{})
    journal = app.get("journal")
    if journal is None:
        journal = Journal(db)
        app["journal"] = journal
    history = json.loads(journal.get("history") or "[]")


    async with ClientSession(timeout=ClientTimeout(total=5)) as session:
        while True:
            start = time.monotonic()
            state["beat"] = start
            data = dict(time=datetime.now(PARIS).isoformat(timespec="seconds"),
                        slack=bool(hook), ok=False, checked=time.time())
            try:
                now = int(time.time()*1000)
                if now % 300000 < 3000:
                    await asyncio.sleep(3)
                    now = int(time.time()*1000)
                bars = {tf: await closed(session,tf,now,cache) for tf in ("5m","15m","1h","4h")}
                price = verified_bid(engine, time.time())
                if int(time.time())//300 != now//300000:
                    raise ValueError("boundary")
                stats = {tf:indicators(b) for tf,b in bars.items()}
                ask = engine.book["BTC"]["ask"]
                sides = [assess(bars,ask,stats,True),assess(bars,price,stats)]
                stamp = bars["15m"][-1]["T"]
                for item in sides:
                    if not item["active"]:
                        continue
                    side = item["side"]
                    sign = 1 if side=="LONG" else -1
                    limit = sign*item["stop"]
                    if (sign*engine.mark["BTC"]["mark"] <= limit or
                        any(sign*b["l" if sign==1 else "h"]<=limit for b in
                            engine.bars.get(("BTC","5m"),{}).values() if b["t"]>stamp)):
                        blocked[side] = stamp
                    if blocked.get(side)==stamp:
                        item.update(active=False,note="Invalidation touchée")
                        continue
                    key = f"{side}-{stamp}"
                    if not any(x["id"]==key for x in history):
                        history.insert(0,dict(id=key,side=side,price=item["price"],
                                              stop=item["stop"],at=time.time()))
                        del history[12:]
                s = sides[1] if sides[1]["active"] else None
                try:
                    history = await asyncio.wait_for(journal.sync(history),3)
                    data["storage"] = "partagé" if journal.remote else "local"
                except Exception as exc:
                    data["storage"]="indisponible"
                    LOG.warning("Storage unavailable %s",type(exc).__name__)
                data["failure"]=journal.last_error
                if time.time()-data["checked"]>26:
                    raise ValueError("slow cycle")
                recent = bars["15m"][-24:]
                data.update(time=datetime.now(PARIS).isoformat(timespec="seconds"),ok=True,
                            price=price,ask=ask,mark=engine.mark["BTC"]["mark"],stats=stats,sides=sides,history=list(history),
                            prices=[b["c"] for b in bars["15m"][-97:]],
                            support=min(b["l"] for b in recent),resistance=max(b["h"] for b in recent),
                            closes={tf:b[-1]["T"]+1 for tf,b in bars.items()},signal=s)
                if s:
                    alert = message(data,s)
                    data["text"] = alert.split(" · perte théorique")[0]
                    day = data["time"][:10]
                    if hook and data["storage"]!="indisponible" and await asyncio.wait_for(journal.reserve(day),4):
                        delivery="réception incertaine"
                        try:
                            async with session.post(hook,json={"text":alert},allow_redirects=False) as r:
                                if r.status == 200 and (await r.text()).strip()=="ok":
                                    delivery="sent"
                                    data["sent"]=True
                                else:
                                    delivery=f"échec HTTP {r.status}"
                        finally:
                            await asyncio.wait_for(journal.result(day,delivery),4)
                            data["failure"]=journal.last_error
                            if delivery!="sent":
                                LOG.warning("Slack delivery not confirmed")
                if not app["short_state"].get("ok") or bool(s) != bool(app["short_state"].get("signal")) or now%300000 < 30000:
                    LOG.info("BTC short check price=%s signal=%s slack=%s",data["price"],bool(s),bool(hook))
            except Exception as exc:
                data["error"] = type(exc).__name__
                if isinstance(exc,ValueError) and str(exc) in ("stale quote","unreliable quote","incomplete","boundary","slow cycle"):
                    data["error"]=str(exc)
                if data["ok"]:
                    data["delivery_failed"] = True
                LOG.warning("BTC short check failed: %s",data["error"])
            if data.get("ok"):
                try:
                    data["desk"]=desk.panel(bars,stats,sides,price,ask,charts,indicators)
                except Exception:
                    LOG.exception("Optional analysis unavailable")
            if data.get("ok"):
                try:
                    monitor.observe(data,bars)
                    await monitor.coverage(journal.remote,bars["15m"])
                    import lab_live
                    monitor.flow(lab_live.PUBLIC.get("flow"))
                except Exception:
                    LOG.exception("Observation unavailable")
            if data.get("desk"):
                try:
                    await asyncio.wait_for(focus.notify(data,journal,session,hook),6)
                except Exception as exc:
                    LOG.warning("Preview not confirmed %s",type(exc).__name__)
                    data["preview_error"]=True
            app["short_state"].clear()
            app["short_state"].update(data)
            await asyncio.sleep(max(1,30-(time.monotonic()-start)))


async def status(request):
    data = request.app["short_state"]
    if time.time()-data.get("checked",0)>60:
        data = {"ok":False}
    elif data.get("ok"):
        import lab_live
        data=dict(data,news=desk.news(),market=lab_live.PUBLIC)
    return web.json_response(data,headers={"Cache-Control":"no-store"})

async def live(request):
    return web.Response(content_type="text/html",headers={"Cache-Control":"no-store"},text=r"""<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Radar BTC · Hyperliquid</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#091116;color:#eff6fa;font:15px/1.5 system-ui;font-variant-numeric:tabular-nums;--up:#52e0bd;--down:#ff8997;--line:#253740;--muted:#a2b7c1}
main,header,footer{max-width:1180px;margin:auto;padding:0 22px}header,.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{padding-block:20px}b{color:#f3fbff}small,.hint,footer{color:var(--muted);font-size:13px}header b{letter-spacing:1px}h1{font-size:clamp(34px,4.2vw,55px);margin:0;letter-spacing:-.04em}h2{font-size:17px;margin:0 0 8px}section,article{background:#101d24;border:1px solid var(--line);border-radius:15px;padding:18px 22px;margin-bottom:14px}
.hero,.sides{display:grid;grid-template-columns:1fr 1fr;gap:14px}.hero{align-items:center;grid-template-columns:4fr 6fr}.up,.LONG{color:var(--up)}.down,.SHORT{color:var(--down)}
svg{width:100%;height:100px;display:block}.tag{color:var(--muted);border:1px solid var(--line);border-radius:20px;padding:3px 10px;font-size:12px;font-weight:650}
article.active{border-color:currentColor}article.active .tag{background:currentColor;border:0}article.active .tag b{color:#0a141b}article p{color:#eff6fa;margin:10px 0 4px}article strong{letter-spacing:1px;font-size:18px}.scroll{overflow-x:auto}table{width:100%;text-align:right;border-collapse:collapse;white-space:nowrap}th,td{padding:10px 9px;border-bottom:1px solid var(--line)}th{font-size:12px;color:var(--muted);font-weight:550}td:first-child,th:first-child{text-align:left;padding-left:0}tr:last-child td{border:0}.past{display:flex;flex-wrap:wrap;gap:14px;border-top:1px solid var(--line);padding:10px 0}footer{padding-bottom:20px}details{margin-top:12px;color:var(--muted);font-size:13px}summary{cursor:pointer}#warn{padding:20px;border:1px solid #b68b49;color:#f0c788;border-radius:12px}#state{font-size:13px}#stamp{color:var(--muted)}
@media(max-width:740px){main,header,footer{padding-inline:12px}.hero,.sides{grid-template-columns:1fr;gap:0}.hero{gap:15px}section,article{padding:14px}td,th{padding:8px 6px}svg{height:80px}}
</style>
<header><b><span class="up">◉</span> RADAR BTC · V4.2  <small> / Hyperliquid</small></b><span id="state"></span></header>
<main><div id="warn">Synchronisation des bougies…</div><div id="body" hidden>
<section style="border-color:#8e6636;padding:12px 18px"><b style="color:#ffcb83">Simulation uniquement · Résultats historiques négatifs</b>
<details><summary>Test du 22 octobre au 19 décembre 2026 · Voir les hypothèses</summary>
Premier short quotidien admissible, 6 gains nets sur 28 et −526,75 USDC cumulés. Longs et shorts sans chevauchement, 14 gains nets sur 60 et −930,51 USDC. Simulations distinctes. Sur 28 shorts, 13 ont atteint le premier pivot sans couvrir les coûts estimés. Aucune des cinq variantes testées n’a dégagé de bénéfice sur les deux périodes (octobre–novembre et décembre). Exposition fixe de 10 000 USDC renouvelée, sans limite de capital. Entrée à l’ouverture suivante, premier pivot, invalidation prioritaire, sortie après 4 h maximum. Frais 0,045 % et glissement 0,02 % par côté. Hors financement et liquidations. Clôture 5 min représentée par la clôture 15 min à la même échéance. Carnet historique non disponible.</details></section>
<section class="hero"><div><small>BTC / USDC · PERPÉTUEL</small><h1 id="price"></h1><div id="quote" class="hint"></div></div>
<div><div class="row"><small>Clôtures 15 min · 24 h</small><b id="delta"></b></div><svg id="chart" viewBox="0 0 600 100" preserveAspectRatio="none" role="img" aria-label="Évolution des 97 dernières clôtures"></svg><div class="row hint" id="levels"></div></div></section>
"""+desk.HTML+r"""<details id="rawV4"><summary>Détections V4 · objectifs courts de référence</summary><div class="sides" id="cards"></div></details>
<section><div class="row"><h2>Indicateurs</h2><small>Bougies clôturées · heure de Paris</small></div>
<div class="scroll"><table><thead><tr><th>Unité</th><th>Tendance</th><th>EMA 20</th><th>EMA 50</th><th>RSI 14</th><th>Vol. relatif</th><th>ATR 14</th><th>MACD hist.</th><th>Stoch K / D</th></tr></thead><tbody id="matrix"></tbody></table></div>
<details><summary>Comment lire le radar ?</summary>La tendance compare la clôture aux EMA 20 et 50. Le volume est comparé aux 20 bougies précédentes. L’ATR de Wilder mesure la volatilité en dollars. Le MACD utilise 12/26/9 et le Stoch RSI 14/14/3/3. Les extrêmes de RSI ne déclenchent aucune alerte à eux seuls. Une confirmation demande un rejet suivi d’une rupture ou une cassure suivie d’un retour sur le niveau, puis un contexte 1 h favorable et un contrôle 5 min. Les pivots indiqués sont des zones à surveiller. Le filtre de distance utilise la moyenne simple des 14 dernières amplitudes vraies. Les scénarios trop éloignés pour une marge isolée ×20 sont écartés.</details></section>
<section><div class="row"><h2>Dernières détections</h2><small>Archives · 12 dernières · sauvegarde navigateur</small></div><div id="history" class="hint"></div></section>
</div></main><footer class="row"><span id="stamp"></span><span>Lecture seule · Aucun ordre automatique · Contrôle toutes les 30 s</span></footer>
<script>
const el=id=>document.getElementById(id), num=(x,n=0)=>Number.isFinite(x)?x.toLocaleString('fr-FR',{minimumFractionDigits:n,maximumFractionDigits:n}):'—', usd=x=>num(x)+' $';
const clock=(t,date=false)=>new Date(t).toLocaleString('fr-FR',{timeZone:'Europe/Paris',hour:'2-digit',minute:'2-digit',...(date?{day:'2-digit',month:'2-digit',second:'2-digit'}:{})});
function saved(items){
try{
const key='radar4-events',stored=JSON.parse(localStorage.getItem(key)||'[]');
const valid=x=>x&&['LONG','SHORT'].includes(x.side)&&[x.price,x.stop,x.at].every(Number.isFinite)&&/^(LONG|SHORT)-[0-9]+$/.test(x.id);
const list=Array.from(new Map([...stored,...items].filter(valid).map(x=>[x.id,x])).values()).sort((x,y)=>y.at-x.at).slice(0,12);
localStorage.setItem(key,JSON.stringify(list));return list
}catch{return items}}
function draw(d){
let p=d.prices,lo=Math.min(...p),hi=Math.max(...p),change=100*(p.at(-1)/p[0]-1),color=change>=0?'#52e0bd':'#ff8997';
el('price').textContent=usd(d.price);el('quote').textContent='Achat au marché ≈ '+usd(d.ask)+' · Vente ≈ '+usd(d.price);
el('delta').textContent=(change>0?'+':'')+num(change,2)+' %';el('delta').style.color=color;
const points=p.map((v,i)=>[600*i/(p.length-1),hi===lo?50:94-88*(v-lo)/(hi-lo)].join(',')).join(' ');
el('chart').innerHTML='<defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="'+color+'" stop-opacity=".3"/><stop offset="100%" stop-color="'+color+'" stop-opacity="0"/></linearGradient></defs><polygon points="0,100 '+points+' 600,100" fill="url(#shade)"/><polyline fill="none" stroke="'+color+'" stroke-width="2.5" points="'+points+'"/>';
el('levels').innerHTML='<span>Support 6 h <b>'+usd(d.support)+'</b></span><span>Résistance 6 h <b>'+usd(d.resistance)+'</b></span>';
let live=d.sides.filter(s=>s.active).map(s=>s.side).join(' ');
document.title=(live||'BTC')+' · '+usd(d.price)+' | Radar';
el('cards').innerHTML=d.sides.map(s=>'<article class="'+s.side+(s.active?' active':'')+'"><div class="row"><strong>'+(s.side==='LONG'?'↗ LONG':'↘ SHORT')+'</strong><span class="tag"><b>'+(s.active?'DÉTECTÉ':'EN ATTENTE')+'</b></span></div><p>'+s.note+'</p><small>'+(s.confirm||'Confirmation 1 h absente')+'</small>'+(s.active?'<p>Prix observé <b>'+usd(s.price)+'</b> · Pivot '+usd(s.level)+'<br>Invalidation <b>'+usd(s.stop)+'</b><br>'+(s.side==='LONG'?'Résistances ':'Supports ')+s.levels.map(usd).join(' / ')+'<br><b class="'+(s.net_target<=0?'down':'')+'">'+(s.net_target<=0?'Objectif sous les frais estimés':'Objectif après coûts')+'</b> · '+num(s.net_target/100,2)+' % du nominal<br>Risque estimé · '+num(Math.abs(s.net_stop)/100,2)+' % du nominal</p>':'')+'</article>').join('');
el('matrix').innerHTML=Object.entries(d.stats).map(([tf,x])=>{
const t=x.close>x.ema20&&x.ema20>x.ema50?1:x.close<x.ema20&&x.ema20<x.ema50?-1:0;
return '<tr><td><b>'+tf+'</b> <small>'+clock(d.closes[tf])+'</small></td><td class="'+(t>0?'up':t<0?'down':'hint')+'">'+(t>0?'Hausse':t<0?'Baisse':'Mixte')+'</td><td>'+num(x.ema20)+'</td><td>'+num(x.ema50)+'</td><td>'+num(x.rsi,1)+'</td><td>'+num(x.rvol,2)+' ×</td><td>'+usd(x.atr)+'</td><td class="'+(x.hist>0?'up':'down')+'">'+num(x.hist,2)+'</td><td>'+num(x.k,1)+' / '+num(x.d,1)+'</td></tr>'}).join('');
el('history').innerHTML=saved(d.history).map(x=>'<div class="past"><span>'+clock(x.at*1000,true)+'</span><b class="'+x.side+'">'+x.side+'</b><span>Détecté à '+usd(x.price)+'</span><span>Invalidation initiale '+usd(x.stop)+'</span></div>').join('')||'Aucune détection enregistrée.';
el('state').textContent='● Suivi actif · '+clock(d.checked*1000,true)+' Paris';el('stamp').textContent='Stockage '+d.storage+' · Slack · préalertes & shorts · '+(d.failure|| (d.preview_error?'préalerte non confirmée':d.error?'erreur de transmission':d.storage==='indisponible'?'suspendu':d.slack?'configuré':'non configuré'));
el('stamp').style.color=d.failure||d.error||d.storage==='indisponible'?'#ff8997':'';
el('body').hidden=false;el('warn').hidden=true
}
"""+desk.JS+r"""
let checked=0,busy=false;
function offline(){document.title='Hors ligne | Radar BTC';el('body').hidden=true;el('warn').hidden=false;el('warn').textContent='Données indisponibles ou périmées. Signaux masqués jusqu’au prochain contrôle.';el('state').textContent='Suivi interrompu';el('stamp').textContent=''}
async function refresh(){
if(busy)return;busy=true;
try{const r=await fetch('/btc-short.json',{cache:'no-store',signal:AbortSignal.timeout(14000)}),d=await r.json();if(!r.ok||!d.ok||!Number.isFinite(d.checked)||Math.abs(Date.now()/1000-d.checked)>65)throw Error();checked=d.checked;draw(d);try{showDesk(d)}catch{el("extras").hidden=true}}
catch{offline()}finally{busy=false}}
function check(){if(checked&&Math.abs(Date.now()/1000-checked)>65)offline()}
document.addEventListener('visibilitychange',()=>{if(!document.hidden){check();refresh()}});setInterval(check,3000);refresh();setInterval(refresh,30000)
</script></html>
""")
