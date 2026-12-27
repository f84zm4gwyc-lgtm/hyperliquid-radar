"""Read-only companion to the V4 monitor. Never alters a detection or posts messages."""
import asyncio, time, re, logging, json
import macro_context
import position
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from aiohttp import ClientSession,ClientTimeout
from engine import atr
from focus import profile

FEEDS={
 'Fed':('https://www.federalreserve.gov/feeds/press_all.xml','federalreserve.gov'),
 'CoinDesk':('https://www.coindesk.com/arc/outboundfeeds/rss/','coindesk.com'),
 'Cointelegraph':('https://cointelegraph.com/rss','cointelegraph.com'),
 'BCE':('https://www.ecb.europa.eu/rss/press.html','ecb.europa.eu')}
KEY=re.compile(r'\b(bitcoin|btc|fed|fomc|inflation|cpi|payrolls?|interest rates?|treasur(?:y|ies)|tariffs?|powell|usdt|stablecoins?|hack|liquidations?|sec|crypto market|binance|hyperliquid|oil prices?)\b',re.I)
NEWS={}


def parse(raw,host,now):
    if b'<!DOCTYPE' in raw.upper() or b'\0' in raw: raise ValueError()
    items=ET.fromstring(raw).findall('.//item')
    if not items:raise ValueError()
    out=[];valid=0
    for item in items[:80]:
        title=' '.join((item.findtext('title') or '').split())[:220]
        link=(item.findtext('link') or '').strip()
        try:
            u=urlsplit(link)
            if u.scheme!='https' or u.hostname not in (host,'www.'+host) or u.username or u.port not in (None,443) or chr(92) in link:continue
            dt=parsedate_to_datetime(item.findtext('pubDate') or '')
            if dt.tzinfo is None:continue
            ts=int(dt.timestamp())
            if title and ts<=now:valid+=1
        except Exception:continue
        if title and 0<=now-ts<=72*3600 and (host in ('federalreserve.gov','ecb.europa.eu') or KEY.search(title)):
            out.append([ts,title,link])
    if not valid and len(items)>1:raise ValueError('no dated links')
    return sorted(out,reverse=True)[:8]

async def fetch_news():
    async with ClientSession(timeout=ClientTimeout(total=9),cookies=None,headers={'User-Agent':'BTC-Radar/4.1 (RSS reader)'}) as session:
        async def one(name,url,host):
            try:
                async with session.get(url,allow_redirects=False) as r:
                    if r.status in (301,302,307,308):
                        from urllib.parse import urljoin
                        target=urljoin(url,r.headers.get('Location',''))
                        u=urlsplit(target)
                        if u.scheme!='https' or u.hostname not in (host,'www.'+host) or u.username or u.port not in (None,443):raise ValueError('redirect rejected')
                        r=await session.get(target,allow_redirects=False)
                    if r.status!=200:
                        r.release()
                        raise ValueError(r.status)
                    raw=bytearray()
                    async for piece in r.content.iter_chunked(32768):
                        raw.extend(piece)
                        if len(raw)>3500000:
                            r.release()
                            raise ValueError('size')
                    items=await asyncio.to_thread(parse,bytes(raw),host,time.time())
                    return name,items
            except Exception as e:
                logging.info('RSS %s unavailable %s %s',name,type(e).__name__,str(e)[:35])
                return name,None
        return dict(await asyncio.gather(*(one(n,*v) for n,v in FEEDS.items())))

async def update():
    try: feeds=await fetch_news()
    except Exception: feeds={n:None for n in FEEDS}
    NEWS.update(at=int(time.time()),feeds=feeds)

def news():
    now=time.time()
    data=NEWS.copy() if 0<=now-NEWS.get('at',0)<600 else {}
    data['macro']=macro_context.summary(now)
    if FUND and 0<=now-FUND['at']/1000<4500:data['paid']=FUND.copy()
    return data

FUND={}
async def funding():
    import paper48
    h=3600000
    now=int(time.time()*1000)
    end=(now-90000)//h*h
    if FUND.get('at')==end:return
    async with ClientSession(timeout=ClientTimeout(total=10)) as client:
        rows=await paper48.fetch(client,dict(type='fundingHistory',coin='BTC',startTime=end-96*h,endTime=now))
    rates=paper48.rates_from(rows)
    if any(t not in rates for t in range(end-95*h,end+h,h)):raise ValueError('funding gap')
    for first in range(end-95*h,end+h,24*h):
        logging.info('J30 RATES %s',json.dumps([first,[rates[t] for t in range(first,first+24*h,h)]],separators=(',',':')))
    FUND.update(at=end,rate=rates[end])

async def poll(app):
    while True:
        try:
            await update()
            m=news()['macro']
            radar=app.get('short_state',{})
            fresh=radar.get('ok') and 0<=time.time()-radar.get('checked',0)<65
            signals=[x.get('side') for x in radar.get('sides',[]) if x.get('active')] if fresh else None
            logging.info('MACRO SNAP %s',json.dumps(dict(at=m['checked'],signals=signals,price=radar.get('price') if fresh else None,state=m['state'],missing=m['missing'],next=[(e['key'],e['at'],e['quality']) for e in m['events'][:3]],rates=m['rates'],feeds={k:len(v) if v is not None else None for k,v in NEWS['feeds'].items()}),separators=(',',':')))
        except Exception:logging.exception('MACRO poll')
        try:await funding()
        except Exception as exc:logging.warning('J30 rates unavailable %s',type(exc).__name__)
        await asyncio.sleep(300)

# Display only. The existing 15m engine, its alerts and paper portfolios stay separate.
EIGHT = 28800000

def swing_bars(rows):
    if len(rows)<150 or any(b['t']%(EIGHT//2) or b['T']+1!=b['t']+EIGHT//2
        or (i and b['t']!=rows[i-1]['T']+1) for i,b in enumerate(rows)):
        return []
    first=int(rows[0]['t']%EIGHT!=0)
    return [dict(t=a['t'],T=b['T'],o=a['o'],h=max(a['h'],b['h']),
                 l=min(a['l'],b['l']),c=b['c'],v=a['v']+b['v'])
            for a,b in zip(rows[first::2],rows[first+1::2])]

def swing_signal(bars):
    prior=bars[-13:-1]
    lo=min(b['l'] for b in prior)
    hi=max(b['h'] for b in prior)
    b=bars[-1]
    if b['l']<lo<b['c'] and b['c']>b['o']:return 'LONG'
    if b['h']>hi>b['c'] and b['c']<b['o']:return 'SHORT'
    return None

def swing_review(rows, bars):
    """Independent 21-day replay using closed 4h bars, no persisted account."""
    from math import floor
    end = rows[-1]['T']+1
    start = end-63*EIGHT
    if bars[0]['t']+15*EIGHT > start:
        return None
    signals = {}
    for i in range(15,len(bars)+1):
        window = bars[:i]
        at = window[-1]['T']+1
        if at < start: continue
        side = swing_signal(window)
        if side:
            signals[at] = (1 if side=='LONG' else -1, swing_distance(window))
    fee,slip = .00045,.0002
    total=peak=dd=0
    free=start
    daily={}
    opened=None
    trades=[]
    for b in rows:
        t=b['t']
        if t < start: continue
        if opened is None:
            if (t not in signals or t<free or peak-total>=500 or
                daily.get(t//86400000,0)-25 < -100): continue
            s,dist=signals[t]
            entry=b['o']*(1+s*slip)
            stop=entry-s*dist
            fill=stop*(1-s*slip)
            loss=s*(entry-fill)+fee*(entry+fill)
            if loss<=0: continue
            qty=floor(min(25/loss,5000/entry)*1e5)/1e5
            if qty*entry<500: continue
            opened=t
        close=b['T']+1
        hit=b['l']<=stop if s==1 else b['h']>=stop
        if hit or close-opened>=21*EIGHT:
            price=s*min(s*b['o'],s*stop) if hit else b['c']
            out=price*(1-s*slip)
            net=qty*(s*(out-entry)-fee*(entry+out))
            total+=net
            peak=max(peak,total)
            dd=max(dd,peak-total)
            day=close//86400000
            daily[day]=daily.get(day,0)+net
            trades.append(dict(at=opened,side='LONG' if s==1 else 'SHORT',net=round(net,2)))
            free=close+3600000
            opened=None
        elif (close-opened)%EIGHT==0:
            stop=s*max(s*stop,s*b['c']-dist)
    return dict(start=start,end=end,trades=trades,net=round(total,2),dd=round(dd,2),
                active=('LONG' if s==1 else 'SHORT') if opened is not None else None,
                blocked=bool(opened is not None or end<free or peak-total>=500 or
                             daily.get(end//86400000,0)-25 < -100))

def swing_distance(bars):
    return sum(max(b['h'],a['c'])-min(b['l'],a['c'])
               for a,b in zip(bars[-15:-1],bars[-14:]))*1.5/14

def swing_snapshot(rows,indicator):
    bars=swing_bars(rows)
    if not bars:return None
    distance=swing_distance(bars)
    series=[]
    for j in range(50,len(bars)+1):
        window=bars[:j]
        x=indicator(window)
        b=window[-1]
        series.append([b['T']+1,x['k'],x['d'],b['c'],b['o'],b['h'],b['l'],
                       b['v'],x['rsi'],x['ema20'],x['ema50'],swing_signal(window)])
    return dict(review=swing_review(rows,bars),at=bars[-1]['T']+1,series=series,side=series[-1][-1],distance=distance,
                low=min(b['l'] for b in bars[-12:]),high=max(b['h'] for b in bars[-12:]))

def panel(bars,stats,sides,price,ask,cache,indicator):
    series={}
    for tf,rows in bars.items():
        end=rows[-1]['T']
        if cache.get(tf,(None,))[0]!=end:
            seq=[]
            for j in range(len(rows)-71,len(rows)+1):
                x=indicator(rows[:j])
                b=rows[j-1]
                seq.append([b['T']+1,x['k'],x['d'],b['c'],b.get('o'),b['h'],b['l'],
                            b['v'],x['rsi'],x['ema20'],x['ema50']])
            cache[tf]=(end,seq)
        series[tf]=cache[tf][1]
    m=bars['15m']
    a=atr(m)
    plans=[profile(bars,stats,s,px) for s,px in zip(sides,(ask,price))]
    end4=bars['4h'][-1]['T']
    if cache.get('swing',(None,))[0]!=end4:
        cache['swing']=(end4,swing_snapshot(bars['4h'],indicator))
    return dict(series=series,plans=plans,band=a*.15,swing=cache['swing'][1])

HTML=r"""
<div id="extras" hidden>
<style>
#extras button,#extras input{font:inherit;border:1px solid var(--line);border-radius:8px;color:#cfdee5;background:#0a151d;padding:7px 12px}
#extras button{cursor:pointer;font-size:13px;font-weight:600}
#extras button[aria-pressed=true]{color:#62eed1;background:#123731;border-color:#24685c}
#extras nav{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 14px}
#extras input{width:100px;margin:4px}#extras label{font-size:13px;color:#afc5ce}
#extras a{color:#d5edf6;text-decoration:none}#extras a:hover{text-decoration:underline}
#extras .line{padding:10px 0;border-top:1px solid var(--line)}
#extras .gold{color:#ffc474}#extras .blue{color:#76c4ff}
#extras svg{height:auto;touch-action:pan-y}#extras [hidden]{display:none}
#extras .check{margin:5px 0;font-size:14px}
#extras .pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:12px;margin:12px 0}
#extras .box{padding:14px;border:1px solid var(--line);border-radius:12px;background:#0a141c}
#extras .metrics,#extras .stories{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:10px;margin:12px 0}
#extras .stories{grid-template-columns:repeat(auto-fit,minmax(min(315px,100%),1fr));gap:16px}
#extras .story{display:flex;flex-direction:column;gap:14px;padding:20px;background:#101f29;border:1px solid #293d47;border-radius:14px;min-width:0}
#extras .story:hover{border-color:#5ac9bc}
#extras .story a{font-size:17px;font-weight:600;line-height:1.45;overflow-wrap:anywhere}
#extras .story small{margin-top:auto}
#extras .story span,#extras .eyebrow{font-size:11px;text-transform:uppercase;letter-spacing:1.2px;font-weight:700}
#extras .metrics b{display:block;font-size:clamp(17px,2vw,24px);margin:4px 0}
#extras #lead{background:linear-gradient(120deg,#132935,#0e1e27);padding:20px;border-radius:14px;border:1px solid #2e4855}
#extras #lead h2{font-size:clamp(23px,3vw,34px);line-height:1.2;margin:8px 0}
#extras #lead p{margin:8px 0}
#extras progress{width:100%;height:8px;accent-color:#52e0bd}
#extras #sources{margin:16px 0;line-height:2;color:#aac0cb;font-size:13px}
#extras details{margin:12px 0}#extras summary{cursor:pointer;color:#abccd7}
#extras .check{display:flex;gap:10px;padding:6px 0;border-bottom:1px solid #182a34}
#extras .score{font-size:24px;font-weight:700}
#extras .macroNote{border-left:3px solid #76c4ff;background:#0b1821;padding:13px 15px;margin:12px 0;border-radius:4px 12px 12px 4px;overflow-wrap:anywhere}
#extras .macroNote.warn{border-color:#ffc474}
#extras .macroNote small{display:block;margin-top:5px}
#extras #agenda a{color:#8fceff}
#rawV4{padding:10px 0;color:#a6bbc5}
@media(max-width:540px){#extras .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}#extras .box{padding:10px}#extras #lead{padding:14px}}
</style>
<nav id="tabs"><button data-tab="plan" aria-pressed="true">Étude 15 min · hors alertes</button><button data-tab="position" aria-pressed="false">Ma position</button><button data-tab="osc">Stoch RSI</button><button data-tab="macro">BTC &amp; macro</button><button data-tab="flow" aria-pressed="false">Liquidité</button><button id="notify">Activer les alertes 8 h</button></nav>
<div id="flash" role="status" class="gold"></div>
"""+position.HTML+r"""
<section id="osc" hidden>
<div class="row"><h2>Stoch RSI <small>14 · 14 · 3 · 3</small></h2><div id="frames">
<button data-tf="5m">5 min</button> <button data-tf="15m" aria-pressed="true">15 min</button> <button data-tf="1h">1 h</button> <button data-tf="4h">4 h</button></div></div>
<div class="row"><div id="readout"></div><small id="cross"></small></div>
<svg id="plot" role="img" aria-label="Courbes stochastiques K et D des 72 dernières bougies clôturées"></svg>
<small>Heure de Paris · Survole ou touche pour lire une clôture. Les seuils 20 et 80 ne déclenchent aucune alerte à eux seuls.</small>
</section>
<section id="plan">
<div id="lead"></div>
<div class="row"><h2>Progression du scénario</h2><small>Critères observés · aucune probabilité calculée</small></div>
<div id="ideas" class="pair"></div>
<div id="bands" class="pair"></div>
<div class="row"><b>Simulation E · règles J30</b><small>Compte fictif 10 000 USDC · risque maximal visé 0,25 %</small></div>
<p id="fund30" class="hint"></p>
<small>Calcul au cours affiché, indépendant du journal différé et de ses pauses. L attend 15 min puis simule une limite au pivot pendant 15 min. Aucun ordre réel.</small>
<div class="row"><label>Marge max. <input id="margin" type="number" min="100" max="500" value="500"></label><label>Risque max. au SL <input id="risk" type="number" min="0.1" max="25" step="0.1" value="25"></label><label>Comparer à ×<input id="lev" type="number" min="1" max="40" value="5"></label></div>
<small>Réglages locaux en USDC. Modifier ces valeurs ne change pas J30. Le comparateur autorise ×1 à ×40 pour la même quantité.</small>
<details><summary>Quand le radar prévient-il ?</summary>
<p>Préalerte dans les cinq premières minutes après une clôture 15 min. Il faut une cassure proche ou un rejet près du pivot, un volume d’au moins 1,2 fois sa moyenne, une direction 1 h confirmée par le prix ou le MACD et une clôture 4 h du bon côté de l’EMA 20. Ces alertes 15 min sont uniquement locales dans le navigateur. Slack suit le rejet 8 h. Les alertes locales dépendent de la page ouverte. Elles sont facultatives et limitées à une préalerte par jour et une détection par heure.</p>
<p>La bougie suivante doit confirmer le retest ou la rupture. Une détection V4 peut aussi apparaître sans préalerte. La simulation 12 h nécessite une détection V4 et au moins un appui du volume ou de la direction 4 h. Le Stoch RSI est indicatif. Une alerte ne vaut jamais consigne d’achat ou de vente.</p></details>
<details><summary>Objectifs, risque et résultats historiques</summary>
<p>Le stop simulé retient la plus grande distance entre l’invalidation V4 et un ATR horaire. J30 utilise TP2 à 2,5 fois le risque estimé après frais et glissement, hors financement. TP1 à 1,5 fois le risque appartient au test historique. Ces objectifs théoriques peuvent dépasser des obstacles de prix. Le calcul se met à jour avec les cotations tant que le signal est valide. Il ne suit aucune position ouverte.</p>
<p>Du 22 octobre au 19 décembre 2026, 17 gains nets sur 44 simulations au TP1 ou à la sortie après 12 h maximum, soit −14,36 USDC cumulés pour 5 USDC de risque visé à chaque fois. Rejeu aux clôtures 15 min, sans carnet historique, financement, liquidation ni filtre d’actualités. Résultat exploratoire négatif. Aucune probabilité individuelle validée.</p>
<p>Levier entier minimal pour la taille arrondie au cent-millième de BTC inférieur et 95 % de marge utilisable. Aucune proposition si le budget dépasse 2 % de la marge ou si la liquidation est trop proche. Frais 0,045 % et glissement 0,02 % par côté. Maintenance indicative 1,25 %. La perte réelle peut dépasser le budget. Le comparateur utilise la totalité de la marge.</p></details>
</section>
<section id="flow" hidden></section>
<section id="macro" hidden><div id="agenda"></div><div class="row"><h2>Le fil BTC &amp; macro</h2><small id="when"></small></div>
<div id="sources"></div>
<nav id="filters"><button data-filter="all" aria-pressed="true">Tout</button><button data-filter="btc">Bitcoin &amp; crypto</button><button data-filter="eco">Économie</button></nav>
<div class="stories" id="stories"></div>
<p class="hint">Titres originaux · 72 dernières heures · Actualisation toutes les 5 min quand le serveur fonctionne. Un flux sans titre récent peut être joignable. Le tri par mots-clés ne mesure ni la surprise économique ni l’effet sur le cours.</p>
<div class="line"><small>Calendriers officiels · </small><a target="_blank" rel="noopener noreferrer" href="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm">FOMC ↗</a> · <a target="_blank" rel="noopener noreferrer" href="https://www.bls.gov/schedule/">Inflation et emploi US ↗</a></div>
</section></div>
"""
JS=r"""
let snap,tf='15m',tab='plan',alerts=false;
const deskEl=id=>el(id), tabNames=['osc','plan','macro','flow','position'];
function choose(id,key,val){
 for(const b of el(id).querySelectorAll('button[data-'+key+']'))b.setAttribute('aria-pressed',String(b.dataset[key]===val))
}
function readPoint(i){
 const [ts,k,d,p]=snap.desk.series[tf][i];
 el('readout').innerHTML='<small>'+clock(ts,true)+' · '+usd(p)+'</small>　<span class="blue">K '+num(k,1)+'</span>　<span class="gold">D '+num(d,1)+'</span>';
 el('cursor').setAttribute('x1',i*10);el('cursor').setAttribute('x2',i*10)
}
function graph(){
 const arr=snap.desk.series[tf],svg=el('plot'),h=svg.clientWidth<540?260:155;
 svg.setAttribute('viewBox','-5 -12 764 '+(h+47));
 const y=v=>h*(1-v/100);
 let markup='<rect width="710" height="'+h*.2+'" fill="#ff899711"/><rect y="'+h*.8+'" width="710" height="'+h*.2+'" fill="#52e0bd11"/>';
 for(let v of [0,20,50,80,100])markup+='<path stroke="#38505a" stroke-dasharray="4 5" d="M0 '+y(v)+'h710"/><text x="720" y="'+(y(v)+5)+'" fill="#9cb5bd">'+v+'</text>';
 for(let i of [0,18,36,54,71])markup+='<text x="'+i*10+'" text-anchor="'+(i===0?'start':i===71?'end':'middle')+'" y="'+(h+26)+'" fill="#9cb5bd">'+(tf==='4h'?clock(arr[i][0],true).slice(0,5):clock(arr[i][0]))+'</text>';
 for(let c of [1,2]){
 let path='',move=true;
 arr.forEach((v,i)=>{if(!Number.isFinite(v[c])){move=true;return}path+=(move?'M':'L')+i*10+' '+y(v[c]);move=false});
 markup+='<path fill="none" stroke="'+(c===1?'#76c4ff':'#ffc474')+'" stroke-width="2" vector-effect="non-scaling-stroke" d="'+path+'"/>'
 }
 svg.innerHTML=markup+'<line id="cursor" y1="0" y2="'+h+'" stroke="#b3c5cc" stroke-dasharray="2 4"/>';
 svg.style.fontSize=h>200?'23px':'14px';
 const [,a,b]=arr.at(-2),[,k,d]=arr.at(-1);
 el('cross').textContent=![a,b,k,d].every(Number.isFinite)?'Données insuffisantes':a<=b&&k>d?'Croisement haussier':a>=b&&k<d?'Croisement baissier':k>d?'K au-dessus de D':k<d?'K sous D':'K et D égaux';
 readPoint(71);
 svg.onpointermove=svg.onpointerdown=e=>{const r=svg.getBoundingClientRect();readPoint(Math.max(0,Math.min(71,Math.round(((e.clientX-r.left)*764/r.width-5)/10))))};
 svg.onpointerleave=()=>readPoint(71)
}
function sizePlan(s,m,r,l,atr){
 if(![m,r,l,atr].every(Number.isFinite)||m<100||m>500||r<.1||r>25||!Number.isInteger(l)||l<1||l>40||atr<=0)return 'Marge de 100 à 500, risque de 0,1 à 25 et comparaison entière de 1 à 40.';
 const sign=s.side==='LONG'?1:-1,entry=s.price*(1+sign*.0002),tp=s.levels[1];
 const net=x=>{const out=x*(1-sign*.0002);return sign*(out-entry)-.00045*(entry+out)};
 const loss=-net(s.stop),gain=net(tp);
 if(!(loss>0&&gain>=2*loss&&sign*(entry-s.stop)>0))return 'À l’écart · stop ou objectif incompatible';
 const q=Math.floor(Math.min(r/loss,10*m/entry)*1e5)/1e5,nom=q*entry;
 const lev=[5,6,7,8,9,10].find(x=>nom/x>=100&&nom/x<=m&&q*loss<nom/x*.5);
 if(!lev)return 'À l’écart · aucune taille compatible avec ×5 à ×10';
 const liq=x=>entry*(1-sign/x)/(1-sign*.0125);
 const cards=metric('Entrée estimée',usd(entry))+metric('Stop loss',usd(s.stop),'down','−'+num(loss*q,2)+' USDC')+metric('Objectif TP2',usd(tp),'up','+'+num(q*gain,2)+' USDC');
 return '<div class="metrics">'+cards+metric('Levier simulé','×'+lev,'blue','Marge isolée')+metric('Quantité',num(q,5)+' BTC')+metric('Marge utilisée',num(nom/lev,2)+' USDC')+'</div>'+
 '<small>Hors financement · liquidation estimée à '+usd(liq(lev))+' · à ×'+l+' la même position mobilise '+num(nom/l,2)+' USDC de marge.</small>'+
 (sign*(s.stop-liq(l))<=0?'<p class="down">Liquidation possible avant le stop à ce levier comparé.</p>':sign*(s.stop-liq(l))<atr?'<p class="gold">Liquidation proche du stop à ce levier comparé.</p>':'')
}
function metric(label,v,c='',sub=''){return '<div class="box"><small>'+label+'</small><b class="'+c+'">'+v+'</b><small>'+sub+'</small></div>'}
let filter='all';
function newsList(){
 const feeds=snap.news?.feeds||{},items=[],seen=new Set();
 for(const [name,v] of Object.entries(feeds))for(const [ts,title,url] of v||[]){
 const key=title.toLowerCase().replace(/[^a-z0-9]+/g,' ').trim()||url;
 if(seen.has(key)||Date.now()/1000-ts>72*3600)continue;
 seen.add(key);
 const central=['Fed','BCE'].includes(name);
 const impact=/FOMC|rate (cut|hike|decision)|monetary policy decision|consumer price index|inflation data|nonfarm|CPI\b|interest rates?|payrolls|hack(ed)?\b|exploit\b|ETF (approval|rejection)/i.test(title);
 const eco=central||/inflation|Fed\b|payrolls|CPI\b|interest rates?|FOMC|treasury/i.test(title);
 const label=/hack|exploit/i.test(title)?'Sécurité':/ETF/i.test(title)?'Fonds ETF':/payrolls/i.test(title)?'Emploi américain':/inflation|CPI\b/i.test(title)?'Inflation':eco?'Politique économique':/bitcoin|btc/i.test(title)?'Bitcoin':'Marché crypto';
 items.push({name,ts,title,url,label,group:eco?'eco':'btc',flag:impact&&Date.now()/1000-ts<21600})
 }
 return items.sort((a,b)=>Number(b.flag)-Number(a.flag)||b.ts-a.ts)
}
function plans(){
 const paid=snap?.news?.paid;
 el('fund30').textContent=paid&&Number.isFinite(paid.rate)&&Date.now()-paid.at<4500000?'Dernier financement BTC publié · '+clock(paid.at,true)+' Paris · '+num(paid.rate*100,5)+' % · '+(paid.rate>0?'les longs paient':paid.rate<0?'les shorts paient':'neutre'):'Financement horaire non vérifié';
 const d=snap,b=d.desk.band,range=a=>a.map(usd).join(' – '),pp=d.desk.plans;
 const index=d.sides.findIndex(x=>x.active),active=index>=0,early=pp.find(x=>x.early),p=active?pp[index]:early;
 const news=newsList(),flags=news.filter(x=>x.flag),feeds=Object.values(d.news?.feeds||{}),live=feeds.filter(Array.isArray).length;
 const context=flags.length?'Vérifier '+flags.length+' actualité(s) récente(s) avant toute décision':!news.length?'Aucun titre récent vérifié':live<Object.keys(feeds).length?'Couverture partielle · ouvrir les actualités':'Aucun titre sensible repéré sur 6 h';
 const h=active?(p.eligible?'Simulation '+p.side+' · 12 h max':'À l’écart · filtre non validé'):early?'Préalerte '+p.side+' · attendre':'Attendre une configuration';
 const wait=early?early.label+' · pivot '+usd(early.trigger)+' · prochaine clôture '+clock(d.closes['15m']+900000)+' Paris':'Aucune entrée confirmée. Surveille la réaction du prix aux zones ci-dessous.';
 el('lead').innerHTML='<div class="row"><span class="eyebrow blue">BTC perp · simulation uniquement</span><small>'+clock(d.checked*1000,true)+' Paris</small></div><h2>'+h+'</h2>'+
 (active&&p.eligible?'<small>Simulation E · cours et niveaux mobiles · aucune exécution</small>'+sizePlan({...d.sides[index],levels:p.targets,stop:p.stop},+el('margin').value,+el('risk').value,+el('lev').value,d.stats['15m'].atr):
 '<p>'+(active?'Signal V4 sans soutien suffisant du volume ou de la tendance 4 h.':wait)+'</p><div class="metrics">'+metric('Entrée','Attendre')+metric('Levier','Aucun')+metric('TP / SL','Non fixés')+'</div>')+
 '<div class="row line"><span class="gold">'+context+'</span><button id="review">Détail macro ↗</button></div><small>Simulation indicative · rentabilité non démontrée</small>';
 macroBox(el('lead'));
 if(flags.length){
 const summary=document.createElement('p');summary.textContent=flags[0].name+' · '+flags[0].title;summary.className='hint';el('lead').append(summary)
 }
 el('review').onclick=()=>el('tabs').querySelector('[data-tab="macro"]').click();
 el('bands').innerHTML=[['Support',d.support],['Résistance',d.resistance]].map(([n,v])=>metric(n+' 6 h · ± 0,15 ATR',range([v-b,v+b]))).join('');
 el('ideas').innerHTML=pp.map((z,i)=>{
 const labels=['Cassure ou rejet en 15 min','Volume ×'+num(d.stats['15m'].rvol,2)+' · seuil ×1,2','Clôture 4 h du bon côté de l’EMA 20',d.sides[i].confirm||'Prix ou MACD 1 h à confirmer','Retest ou rupture du pivot confirmé','Validation V4 · prix, 5 min, stop et cible','Stoch RSI 15 min favorable · indicatif'];
 const score=z.checks.filter(Boolean).length;
 return '<div class="box"><div class="row"><strong class="'+z.side+'">'+z.side+'</strong><span class="score">'+score+' / 7</span></div><progress max="7" value="'+score+'"></progress><p>'+z.label+'<br><small>Zone indicative après confirmation</small><br><b>'+range(z.zone)+'</b></p>'+labels.map((v,j)=>'<div class="check '+(z.checks[j]?'up':'hint')+'"><span>'+(z.checks[j]?'✓':'○')+'</span>'+v+'</div>').join('')+'</div>'
 }).join('')
}
function headlines(){
 const n=snap.news||{};
 el('when').textContent=n.at?'Dernière tentative le '+clock(n.at*1000,true)+' · Paris':'Flux en cours de chargement';
 el('sources').textContent=Object.entries(n.feeds||{}).map(([name,v])=>name+' · '+(v?v.length+' titre(s)':'indisponible')).join('　•　');
 const box=el('stories');box.replaceChildren();
 const items=newsList().filter(i=>filter==='all'||filter===i.group);
 if(!items.length)box.textContent='Aucun titre vérifiable affiché pour ce filtre.';
 for(const i of items){
 const div=document.createElement('div'),desc=document.createElement('small'),link=document.createElement('a'),tag=document.createElement('span');
 div.className='story';tag.className=i.flag?'gold':i.group==='eco'?'blue':'up';tag.textContent=(i.flag?'À vérifier · ':'')+i.label;
 desc.textContent=(['Fed','BCE'].includes(i.name)?'Source officielle · ':'Presse · ')+i.name+'　·　'+clock(i.ts*1000,true)+' Paris';link.textContent=i.title+' ↗';link.href=i.url;link.target='_blank';link.rel='noopener noreferrer';div.append(tag,link,desc);box.append(div)
 }
}
el('filters').onclick=e=>{if(e.target.dataset.filter){filter=e.target.dataset.filter;choose('filters','filter',filter);headlines()}};
function mnode(root,tag,text,cls=''){
 const e=document.createElement(tag);e.className=cls;e.textContent=text;root.appendChild(e);return e
}
function mtime(ts){return new Date(ts*1000).toLocaleString('fr-FR',{timeZone:'Europe/Paris',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}
function macroBox(root){
 const m=snap.news?.macro,prior=root.querySelector('.macroNote');if(prior)prior.remove();
 const box=mnode(root,'div','','macroNote');
 if(!m||Math.abs(Date.now()/1000-m.checked)>120){mnode(box,'b','Macro · données à actualiser','gold');return}
 const near=m.state==='proche',soon=m.state==='horizon',partial=m.state==='partiel';
 const title=near?'Vigilance · publication proche':soon?'Annonce pendant les 12 prochaines heures':partial?'Calendrier partiel · vérification nécessaire':'Aucune annonce suivie sous 12 h';
 if(near||soon||partial)box.classList.add('warn');
 mnode(box,'b',title,near||soon||partial?'gold':'blue');
 const first=m.events[0];
 if(first)mnode(box,'div',m.events.filter(e=>e.at===first.at).map(e=>e.name).join(' + ')+' · '+mtime(first.at)+' Paris'+(first.quality!=='live'?' · à reconfirmer':''));
 if(near)mnode(box,'small','De 60 min avant à 30 min après la publication, vérifier les chiffres et la réaction du BTC.');
 if(m.missing.length)mnode(box,'small','Calendriers non synchronisés · '+m.missing.join(', '));
 mnode(box,'small','Contexte informatif · aucun sens de marché déduit. Les critères techniques restent inchangés.');
}
function agendaView(){
 const root=el('agenda'),m=snap.news?.macro;
 root.replaceChildren();macroBox(root);
 if(!m)return;
 mnode(root,'h2','Agenda américain · heure de Paris');
 mnode(root,'small','Calendriers relus toutes les 30 min sur serveur actif. Les décalages horaires sont pris en compte.');
 for(const e of m.events.slice(0,10)){
  const line=mnode(root,'div','','line row');
  mnode(line,'b',e.name,Math.abs(e.at-m.checked)<=3600?'gold':'');
  mnode(line,'span',mtime(e.at));
  const link=mnode(line,'a',e.source+' · '+(e.quality==='live'?'synchronisé':e.quality==='cache'?'en cache du '+mtime(e.observed):e.source==='BLS'?'repère du 21/12/2026, à reconfirmer':'date à reconfirmer')+' ↗');
  link.href=e.url;link.target='_blank';link.rel='noopener noreferrer';
 }
 if(!m.events.length)mnode(root,'p','Aucun rendez-vous vérifiable. Consulter les calendriers officiels.');
 mnode(root,'small',Object.entries(m.sources).map(([k,t])=>k+' vérifié le '+mtime(t)).join(' · '));
 mnode(root,'h2','Taux américains');
 const y=m.rates;
 if(y){
  mnode(root,'small','Source · '+(y.provider||'FRED'));
  const grid=mnode(root,'div','','metrics');
  y.values.forEach((v,i)=>{const card=mnode(grid,'div','','box');mnode(card,'small',(i?'10 ans':'2 ans')+' · '+y.date);mnode(card,'b',v.toFixed(2).replace('.',',')+' %');mnode(card,'small',(y.bp[i]>0?'+':'')+y.bp[i]+' points de base depuis le '+y.prev)});
 }else mnode(root,'p','Taux récents indisponibles. Aucune valeur estimée.');
 if(y?.provider==='U.S. Treasury'){
  const link=mnode(root,'a','Trésor américain · courbe des taux ↗');link.href='https://home.treasury.gov/resource-center/data-chart-center/interest-rates';link.target='_blank';link.rel='noopener noreferrer';
 }else for(const series of ['DGS2','DGS10']){const a=mnode(root,'a','FRED · '+series+' ↗　');a.href='https://fred.stlouisfed.org/series/'+series;a.target='_blank';a.rel='noopener noreferrer'}
 mnode(root,'p','Données quotidiennes. Les taux éclairent le contexte, sans prédire la réaction du BTC. Les attentes du marché ne sont pas mesurées.','hint')
}
function liquid(){
 const f=snap.market?.flow, target=el('flow');
 if(!f||Date.now()-f.asof>1050000||f.asof>Date.now()){
  target.textContent='En attente d’une clôture 15 min vérifiée.';return
 }
 const pct=(v,n=1)=>Number.isFinite(v)?num(v*100,n)+' %':'—';
 const complete=[f.delta,f.buy,f.hourly].every(Number.isFinite);
 const up=complete&&f.delta>0&&f.hourly<0&&f.buy>.52&&snap.price>=f.high*.998;
 const down=complete&&f.delta>0&&f.hourly>0&&f.buy<.48&&snap.price<=f.low*1.002;
 const bias=up?'Risque de rachat forcé des shorts':down?'Risque de liquidation des longs':!Number.isFinite(f.buy)||!Number.isFinite(f.delta)||!Number.isFinite(f.hourly)?'Données partielles · risque non évalué':'Pas de convergence des critères de squeeze';
 target.innerHTML='<div class="row"><h2>Pression sur le BTC</h2><small>Hyperliquid · '+clock(f.asof,true)+' Paris</small></div>'+
 '<div class="metrics">'+metric('Achats agressifs',pct(f.buy),'up','15 min')+metric('Ventes agressives',pct(Number.isFinite(f.buy)?1-f.buy:null),'down','15 min')+
 metric('Open interest',num(f.oi,1),'blue','BTC · 1 h '+pct(f.delta,2))+metric('Funding horaire',pct(f.hourly,5),'gold','À la clôture')+'</div>'+
 '<p class="gold">'+bias+'</p><small>OI en hausse, financement opposé au flux dominant (> 52 %) et prix proche d’un extrême des 6 h précédentes. Indication expérimentale.</small>'+
 '<div class="metrics">'+metric('Haut 6 h',usd(f.high),'blue',f.sweep_high?'Balayé puis rejeté':'')+metric('Bas 6 h',usd(f.low),'blue',f.sweep_low?'Balayé puis repris':'')+'</div>'+
 '<h2>Liquidations théoriques</h2><p>Entrée fictive à '+usd(f.anchor)+' (prix moyen pondéré approximatif sur 6 h).</p>'+
 [20,40].map(l=>'<div class="row line"><b>×'+l+'</b><span class="up">Long · '+usd(f.anchor*(1-1/l)/.9875)+'</span><span class="down">Short · '+usd(f.anchor*(1+1/l)/1.0125)+'</span></div>').join('')+
 '<small>Simulation en marge isolée, maintenance supposée de 1,25 %, hors frais et funding. Seuils au prix de marque. Répartition réelle des positions inconnue. Un tiret indique une donnée indisponible.</small>'
}
"""+position.JS+r"""
function paint(){
 if(!snap||!snap.desk)return;
 if(tab==='position')positionView();else if(tab==='plan')plans();else if(tab==='osc')graph();else if(tab==='flow')liquid();else {agendaView();headlines()}
}
function showDesk(d){
 snap=d;observation(d);el('extras').hidden=!d.desk;if(!d.desk)return;
 paint();
 const e=d.watch8?.event,now=Date.now();
 el('flash').textContent='';
 if(!alerts||!e||!d.decision8||d.preview_error||now<e.at||now-e.at>=120000||!currentBars(d))return;
 if(e.kind==='Confirmation'&&!entryLive(d,now))return;
 const key='btc8-last-event';
 try{
 if(Notification.permission==='granted'&&Number(localStorage.getItem(key)||0)<e.at){
 const note=new Notification('Simulation BTC 8 h · '+e.kind+' '+e.side,{tag:key,body:e.body});
 note.onclick=()=>{window.focus();el('overview').scrollIntoView()};
 localStorage.setItem(key,String(e.at))}}catch{el('notify').textContent='Notifications indisponibles'}
}
el('tabs').onclick=e=>{const t=e.target.dataset.tab;if(!tabNames.includes(t))return;tab=t;window.history.replaceState(null,'','#'+t);el('flash').textContent='';choose('tabs','tab',t);for(const x of tabNames)el(x).hidden=x!==t;paint()};
el('frames').onclick=e=>{if(e.target.dataset.tf){tf=e.target.dataset.tf;choose('frames','tf',tf);graph()}};
el('plan').oninput=plans;
window.addEventListener('hashchange',()=>{openTab()});
el('notify').onclick=async()=>{
 try{alerts=!alerts&&await Notification.requestPermission()==='granted';el('notify').textContent=alerts?'Désactiver les alertes navigateur':'Alertes navigateur désactivées';if(alerts&&snap&&Date.now()/1000-snap.checked<60)showDesk(snap)}
 catch{el('notify').textContent='Notifications indisponibles'}
}
"""

JS += r"""
function openTab(){
 const choice=window.location?.hash.slice(1);
 if(tabNames.includes(choice))el('tabs').querySelector('[data-tab="'+choice+'"]').click();
}
openTab();
"""
