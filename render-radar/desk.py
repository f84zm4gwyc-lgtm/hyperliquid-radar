"""Read-only companion to the V4 monitor. Never alters a detection or posts messages."""
import asyncio, time, re, logging
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from aiohttp import ClientSession,ClientTimeout
from engine import atr

FEEDS={
 'Fed':('https://www.federalreserve.gov/feeds/press_all.xml','federalreserve.gov'),
 'CoinDesk':('https://www.coindesk.com/arc/outboundfeeds/rss/','coindesk.com'),
 'Cointelegraph':('https://cointelegraph.com/rss','cointelegraph.com'),
 'BCE':('https://www.ecb.europa.eu/rss/press.html','ecb.europa.eu')}
KEY=re.compile(r'\b(bitcoin|btc|fed|fomc|inflation|cpi|payrolls?|interest rates?|treasur(?:y|ies)|tariffs?|powell|usdt|stablecoins?|hack|liquidations?|sec|crypto market|binance|hyperliquid|oil prices?)\b',re.I)
NEWS={}
task=None

def parse(raw,host,now):
    if b'<!DOCTYPE' in raw.upper() or b'\0' in raw: raise ValueError()
    items=ET.fromstring(raw).findall('.//item')
    if not items:raise ValueError()
    out=[]
    for item in items[:80]:
        title=' '.join((item.findtext('title') or '').split())[:220]
        link=(item.findtext('link') or '').strip()
        try:
            u=urlsplit(link)
            if u.scheme!='https' or u.hostname not in (host,'www.'+host) or u.username:continue
            dt=parsedate_to_datetime(item.findtext('pubDate') or '')
            if dt.tzinfo is None:continue
            ts=int(dt.timestamp())
        except Exception:continue
        if title and 0<=now-ts<=72*3600 and (host in ('federalreserve.gov','ecb.europa.eu') or KEY.search(title)):
            out.append([ts,title,link])
    return sorted(out,reverse=True)[:8]

async def fetch_news():
    async with ClientSession(timeout=ClientTimeout(total=9),cookies=None,headers={'User-Agent':'BTC-Radar/4.1 (RSS reader)'}) as session:
        async def one(name,url,host):
            try:
                async with session.get(url,allow_redirects=False) as r:
                    if r.status!=200:raise ValueError(r.status)
                    raw=bytearray()
                    async for piece in r.content.iter_chunked(32768):
                        raw.extend(piece)
                        if len(raw)>1500000:raise ValueError()
                    items=await asyncio.to_thread(parse,bytes(raw),host,time.time())
                    return name,items
            except Exception as e:
                logging.info('RSS %s unavailable %s',name,type(e).__name__)
                return name,None
        return dict(await asyncio.gather(*(one(n,*v) for n,v in FEEDS.items())))

async def update():
    try: NEWS.update(at=time.time(),feeds=await fetch_news())
    except Exception: NEWS.update(at=time.time(),feeds={n:None for n in FEEDS})

def news():
    global task
    if time.time()-NEWS.get('at',0)>300 and (not task or task.done()):
        task=asyncio.create_task(update())
    return NEWS if time.time()-NEWS.get('at',0)<600 else {}

def panel(bars,stats,sides,price,ask,cache,indicator):
    series={}
    for tf,rows in bars.items():
        end=rows[-1]['T']
        if cache.get(tf,(None,))[0]!=end:
            seq=[]
            for j in range(len(rows)-71,len(rows)+1):
                x=indicator(rows[:j])
                seq.append([rows[j-1]['T']+1,x['k'],x['d'],rows[j-1]['c']])
            cache[tf]=(end,seq)
        series[tf]=cache[tf][1]
    m=bars['15m']
    a=atr(m)
    base=m[-26:-2]
    plans=[]
    for s,px in zip(sides,(ask,price)):
        long=s['side']=='LONG'
        sign=1 if long else -1
        edge=max(b['h'] for b in base) if long else min(b['l'] for b in base)
        level=s.get('level',edge)
        zone=sorted([level,level+sign*a])
        plans.append(dict(zone=zone,checks=[
            'reason' in s,bool(s.get('confirm')),0<sign*(px-level)<=a,
            sign*(bars['5m'][-1]['c']-level)>0,
            bool(s['active'])]))
    return dict(series=series,plans=plans,band=a*.15)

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
</style>
<nav id="tabs"><button data-tab="osc" aria-pressed="true">Stoch RSI</button><button data-tab="plan">Plan de trade</button><button data-tab="macro">BTC &amp; macro</button><button id="notify">Activer les alertes navigateur</button></nav>
<div id="flash" role="status" class="gold"></div>
<section id="osc">
<div class="row"><h2>Stoch RSI <small>14 · 14 · 3 · 3</small></h2><div id="frames">
<button data-tf="5m">5 min</button> <button data-tf="15m" aria-pressed="true">15 min</button> <button data-tf="1h">1 h</button> <button data-tf="4h">4 h</button></div></div>
<div class="row"><div id="readout"></div><small id="cross"></small></div>
<svg id="plot" role="img" aria-label="Courbes stochastiques K et D des 72 dernières bougies clôturées"></svg>
<small>Heure de Paris · Survole ou touche pour lire une clôture. Les seuils 20 et 80 ne déclenchent aucune alerte à eux seuls.</small>
</section>
<section id="plan" hidden>
<div class="row"><h2>Préparation · simulation</h2><small>BTC perp · marge isolée · USDC</small></div>
<div id="bands" class="pair"></div>
<div class="row"><label>Marge disponible <input id="margin" type="number" min="10" max="100000" value="500"></label><label>Perte visée au SL <input id="risk" type="number" min="0.1" step="0.1" value="5"></label><label>Comparer à ×<input id="lev" type="number" min="1" max="40" value="20"></label></div>
<div id="ideas" class="pair"></div>
<details><summary>Règles de notification et de dimensionnement</summary>
<p>Deux possibilités en 15 min. Un rejet suivi de la rupture du dernier pivot, ou une cassure suivie d’un retest qui confirme le mouvement. En 1 h, la clôture doit franchir l’extrême de la bougie précédente ou l’histogramme MACD doit s’accentuer dans le bon sens. Prix dans la zone, clôture 5 min favorable, aucune invalidation observée, pivot cible disponible et stop compatible avec le filtre ×20 historique. Les bornes d’entrée excluent le pivot lui-même.</p>
<p>Une notification navigateur par sens et clôture 15 min détectée si la page tourne et l’autorisation est accordée. Slack reste limité à une tentative de short par jour de Paris. Les alertes V4 restent expérimentales, même si le calcul ci-dessus déconseille l’entrée. Le Stoch RSI et les infos sont contextuels.</p>
<p>Hypothèses de simulation modifiables. Budget initial de 5 USDC pour 500. Exposition déterminée par la perte visée, arrondie au cent-millième de BTC inférieur. Levier entier minimal permettant de couvrir cette taille avec 95 % de la marge. Abstention si le ratio net au premier objectif est inférieur à 1,5, si le risque dépasse 2 % de la marge ou si la liquidation est à moins d’un ATR 15 min au-delà du stop. Ces seuils expérimentaux ne sont pas validés.</p>
<p>Frais de 0,045 % et glissement de 0,02 % par côté. Financement exclu. Liquidation indicative avec maintenance de 1,25 %, sans autre position. Le prix de référence peut différer du prix négocié et la perte réelle dépasser le budget. Les deux objectifs sont des sorties alternatives sur la totalité de la position.</p></details>
</section>
<section id="macro" hidden><div class="row"><h2>Bitcoin &amp; banques centrales</h2><small id="when"></small></div>
<p class="hint">Titres originaux des dernières 72 h. Filtrage par mots-clés pour la presse crypto. Vérifie le contexte avant toute décision. Couverture partielle, sans X ni calendrier prédictif.</p>
<div id="sources"></div><div id="stories"></div>
<div class="line"><small>Calendriers officiels · </small><a target="_blank" rel="noopener noreferrer" href="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm">FOMC ↗</a> · <a target="_blank" rel="noopener noreferrer" href="https://www.bls.gov/schedule/">Inflation et emploi US ↗</a></div>
</section></div>
"""
JS=r"""
let snap,tf='15m',tab='osc',alerts=false;
const deskEl=id=>el(id), tabNames=['osc','plan','macro'];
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
 if(![m,r,l,atr].every(Number.isFinite)||m<10||m>100000||r<.1||!Number.isInteger(l)||l<1||l>40||atr<=0)return 'Vérifie les montants et le levier entier de 1 à 40.';
 const sign=s.side==='LONG'?1:-1,p=s.price,entry=p*(1+sign*.0002);
 const net=x=>{const out=x*(1-sign*.0002);return sign*(out-entry)-.00045*(entry+out)};
 const loss=-net(s.stop),gain=net(s.levels[0]);
 if(!(loss>0))return 'Stop incohérent';
 const q=Math.floor(r/loss*1e5)/1e5,nom=q*entry,min=Math.max(1,Math.ceil(nom/(.95*m)));
 const liq=x=>entry*(1-sign/x)/(1-sign*.0125);
 const danger=x=>sign*(s.stop-liq(x))<atr;
 const why=r>m*.02?'Budget supérieur à 2 %':gain/loss<1.5?'Ratio net insuffisant':nom<10?'Taille trop faible':min>40?'Taille excessive':danger(min)?'Liquidation trop proche':'';
 return '<p>Entrée observée <b>'+usd(p)+'</b> · SL '+usd(s.stop)+'</p>'+s.levels.map((v,i)=>'TP'+(i+1)+' '+usd(v)+' · '+num(net(v)/loss,2)+' R net').join('<br>')+
 '<p class="'+(why?'gold':'up')+'">'+(why?'À l’écart · '+why:'Simulation · levier minimal ×'+min)+'</p>'+
 (why?'':'<div>'+num(q,5)+' BTC · marge '+num(nom/min,2)+'<br>SL −'+num(q*loss,2)+' USDC · liquidation ≈ '+usd(liq(min))+'<br>'+s.levels.map((v,i)=>'TP'+(i+1)+' +'+num(q*net(v),2)+' USDC').join(' · ')+'</div>')+
 '<p class="hint">Avec toute la marge à ×'+l+' · exposition '+usd(m*l)+' · perte théorique au SL '+num(m*l*loss/entry,2)+' USDC · liquidation ≈ '+usd(liq(l))+'</p>'+
 (sign*(s.stop-liq(l))<=0?'<strong class="down">Liquidation possible avant le stop</strong>':danger(l)?'<strong class="gold">Liquidation proche du stop</strong>':'')
}
function plans(){
 const d=snap,b=d.desk.band,range=a=>a.map(usd).join(' – ');
 el('bands').innerHTML=[['Support',d.support],['Résistance',d.resistance]].map(([n,p])=>'<div class="box"><small>'+n+' 6 h · ± 0,15 ATR simple</small><br><b>'+range([p-b,p+b])+'</b></div>').join('');
 el('ideas').innerHTML=d.sides.map((s,i)=>{
 const z=d.desk.plans[i],labels=['Rejet + rupture ou cassure + retest 15 min',s.confirm||'Confirmation directionnelle 1 h','Cours dans la zone','Clôture 5 min du bon côté','Validation finale V4 · stop et cible inclus'];
 return '<div class="box"><div class="row"><strong class="'+s.side+'">'+s.side+'</strong><small>'+(s.active?'DÉTECTION V4':'EN ATTENTE')+'</small></div><p>'+(s.active?'Zone d’entrée V4':s.reason?'Entrée à confirmer':'Zone de cassure indicative')+'<br><b>'+range(z.zone)+'</b></p>'+labels.map((v,j)=>'<div class="check '+(z.checks[j]?'up':'hint')+'">'+(z.checks[j]?'✓ ':'○ ')+v+'</div>').join('')+'<div class="line">'+(s.active?sizePlan(s,+el('margin').value,+el('risk').value,+el('lev').value,d.stats['15m'].atr):s.note+' · Aucun levier proposé')+'</div></div>'
 }).join('')
}
function headlines(){
 const n=snap.news||{},items=[];
 el('when').textContent=n.at?'Vérifié le '+clock(n.at*1000,true)+' · Paris':'Flux en cours de chargement';
 el('sources').textContent=Object.entries(n.feeds||{}).map(([name,v])=>{
 if(v)for(const [ts,title,url] of v)items.push({ts,title,url,name});
 return name+' '+(v?v.length:'indisponible')}).join('  ·  ');
 const box=el('stories');box.replaceChildren();
 if(!items.length)box.textContent='Aucun titre vérifiable affiché. Risque macro inconnu.';
 for(const i of items.sort((a,b)=>b.ts-a.ts)){
 const div=document.createElement('div'),desc=document.createElement('small'),link=document.createElement('a');
 div.className='line';desc.textContent=i.name+' · '+clock(i.ts*1000,true)+'　';link.textContent=i.title+' ↗';link.href=i.url;link.target='_blank';link.rel='noopener noreferrer';div.append(desc,link);box.append(div)
 }
}
function paint(){
 if(!snap||!snap.desk)return;
 if(tab==='plan')plans();else if(tab==='osc')graph();else headlines()
}
function showDesk(d){
 snap=d;el('extras').hidden=!d.desk;if(!d.desk)return;
 paint();
 const s=d.sides.find(x=>x.active);
 el('flash').textContent=s?'Simulation · '+s.side+' détecté · Consulte le plan avant toute décision.':'';
 if(s&&alerts&&Notification.permission==='granted'){
 const key='btc-desk-'+s.side,id=String(d.closes['15m']);
 try{if(localStorage.getItem(key)!==id){
 new Notification('Simulation BTC · '+s.side,{tag:key+id,body:s.note+' · '+usd(s.price)+' · Voir le plan et ses risques.'});
 localStorage.setItem(key,id)}}catch{el('notify').textContent='Notifications indisponibles'}
 }
}
el('tabs').onclick=e=>{const t=e.target.dataset.tab;if(!tabNames.includes(t))return;tab=t;choose('tabs','tab',t);for(const x of tabNames)el(x).hidden=x!==t;paint()};
el('frames').onclick=e=>{if(e.target.dataset.tf){tf=e.target.dataset.tf;choose('frames','tf',tf);graph()}};
el('plan').oninput=plans;
el('notify').onclick=async()=>{
 try{alerts=!alerts&&await Notification.requestPermission()==='granted';el('notify').textContent=alerts?'Désactiver les alertes navigateur':'Alertes navigateur désactivées';if(alerts&&snap&&Date.now()/1000-snap.checked<60)showDesk(snap)}
 catch{el('notify').textContent='Notifications indisponibles'}
}
"""
