"""Read-only landing page. No changes to signal generation or notifications."""
import btc_chart

HTML = btc_chart.HTML + r"""
<style>
body{background:#080f16}main,header,footer{max-width:930px}
#overview{background:linear-gradient(125deg,#142734,#101b26 68%);padding:clamp(16px,3vw,30px);border:1px solid #2b4353;border-radius:20px;margin:0}
#overview small{display:block}#overview h1{line-height:1.15;margin:6px 0}
#overview .ticker{text-align:right;font-size:clamp(19px,3vw,29px);letter-spacing:-.03em}
#swingTitle{font-size:clamp(29px,5vw,49px);letter-spacing:-.045em;line-height:1.12;margin:6px 0}
#why{margin:8px 0 16px;color:#d0dfe8}#overview .amber{color:#ffd089}
#overview .duo,:is(#simplePlan,#swingPlan) .metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
#overview .lane,:is(#simplePlan,#swingPlan) .box{padding:14px;background:#0a151e;border-radius:12px;border:1px solid #263d4b}
#overview .lane b{font-size:20px}#overview .lane small{margin-top:5px}
#overview .bar{height:5px;background:#253643;border-radius:4px;margin:8px 0;overflow:hidden}
#overview .bar i{display:block;height:100%;background:currentColor}
#overview .strip{margin-top:15px;padding-top:13px;border-top:1px solid #30414b;font-size:14px}
:is(#simplePlan,#swingPlan) .metrics{grid-template-columns:repeat(3,minmax(0,1fr));margin:12px 0}
#simplePlan b{font-size:20px}#advanced>summary{padding:12px 0;color:#c5dbea;font-size:15px}
#overview .flag{font-size:11px;letter-spacing:.13em;font-weight:700;color:#aec4d2}
#overview .lane .hint{font-size:12px}#overview .lane strong{font-size:16px}
#overview .checkrow{display:flex;justify-content:space-between;font-size:13px;border-bottom:1px solid #223441;padding:6px 0}
@media(max-width:600px){:is(#simplePlan,#swingPlan) .metrics{grid-template-columns:1fr 1fr}#overview .lane{padding:10px}#overview .lane b{font-size:17px}#overview .duo{gap:6px}#overview .row{gap:6px}#overview .ticker{text-align:left}#overview .checkrow{font-size:12px}}
</style>
<section id="overview">
<div class="row"><div><div class="flag">BTC PERP · REJET 8 H · SIMULATION</div><h2 id="swingTitle" aria-live="polite">Analyse…</h2></div>
<div><b class="ticker" id="liveQuote"></b><small id="fresh"></small></div></div>
<p id="swingWhy"></p><div id="swingPlan"></div>
<div class="duo" id="swingLevels"></div>
<div class="strip" id="briefMacro"></div>
<details class="strip"><summary id="reviewTitle">Simulation 8 h · 21 jours</summary>
<p id="reviewStats"></p><small>Reconstitution glissante à partir des bougies 4 h clôturées, départ à plat avec 10 000 USDC. Entrées théoriques à l’ouverture suivante. Frais et glissement simulés inclus, hors financement et positions ouvertes. Les résultats peuvent changer quand la fenêtre avance. Ce bilan historique peut inclure des positions antérieures au lancement des alertes. Il sert de filtre aux nouvelles entrées. Le suivi Slack commence à la confirmation et utilise le cours observé. J30 est indépendant.</small></details>
<details class="strip"><summary>Règles et résultats du rejet 8 h</summary>
<p>On compare la dernière bougie clôturée aux 12 précédentes. Pour un LONG, le prix passe sous leur plus bas, clôture au-dessus de ce niveau et termine en hausse. Pour un SHORT, c’est l’inverse.</p>
<p>Simulation sur 10 000 USDC. Risque cible de 25 USDC, frais de 0,045 % et glissement de 0,02 % par sens inclus. Le financement et les sauts de cours peuvent augmenter la perte. Stop suiveur à 1,5 fois la moyenne des 14 amplitudes vraies, ajusté toutes les 8 h sans jamais l’éloigner. Sortie sous 7 jours, sans objectif fixe.</p>
<p>Hyperliquid · octobre 2024 à novembre 2026 · 40 gains sur 97 trades (41,2 %), +601 USDC nets simulés, repli maximal observé de 153 USDC. Ce taux historique ne prédit pas le prochain trade.</p>
<small>Reconstitution avec une seule position, pause de 1 h après sortie et limites de pertes réalisées. Slack suit les nouveaux rejets 8 h. Préalerte non confirmée dans la dernière heure après franchissement puis retour, une par jour de Paris maximum. Confirmation dans les deux minutes après clôture, puis suivi du stop et de la sortie. Les notifications facultatives du navigateur restent en 15 min.</small></details>
<details id="legacy" class="strip"><summary>Analyse 15 min · navigateur uniquement</summary>

 <div class="row"><div><div class="flag">STRATÉGIE 15 MIN</div><h2 id="verdict" aria-live="polite"></h2></div>
</div>
 <p id="why"></p><div id="simplePlan"></div>
 <div class="duo" id="lanes"></div>
 <details><summary>Quels critères sont validés ?</summary><div id="simpleChecks"></div>
 <small>Chaque barre compte les critères cochés. Certains se recoupent. Le Stoch RSI est indicatif. Une entrée exige la structure, la confirmation 1 h, le contrôle du prix et du risque, puis le volume ou la tendance 4 h.</small></details>

 <div class="strip"><b id="odds"></b><small id="sample"></small>
 <details><summary>Résultats et limites du test</summary>
 Hyperliquid · 22 octobre au 19 décembre 2026 · variante E au marché, stop ATR et cible 2,5 R, 12 h maximum.
 12 gains nets sur 38, soit +10,15 USDC et −14,85 sans le meilleur trade. Risque simulé de 10 USDC, frais et glissement inclus, hors financement et liquidation. Clôture 5 min approximée par la clôture 15 min. Résultats exploratoires, trop peu de cas pour estimer une probabilité individuelle.</details></div>
 <small class="strip" id="lastSeen"></small>
</details></section>
<details id="advanced"><summary>Outils avancés et historique</summary>
"""
JS = r"""
function briefMacro(m){
 const now=Date.now()/1000;
 if(!Array.isArray(m?.events)||!Number.isFinite(m?.checked)||Math.abs(now-m.checked)>120)return 'Macro non vérifiée';
 const events=m.events.filter(e=>e.at>=now-1800&&e.at<=now+43200);
 const partial=m.missing?.length||m.state==='partiel';
 if(!events.length)return partial?'Macro · calendrier incomplet, aucune annonce proche confirmée':'Macro · aucune publication suivie dans les 12 h';
 const t=events[0].at,group=events.filter(e=>e.at===t);
 return (t-now<=3600?'Vigilance macro (−60 / +30 min)':'Macro')+' · '+group.map(e=>e.name).join(' + ')+' · '+mtime(t)+' Paris'+(group.some(e=>e.quality!=='live')?' · à reconfirmer':partial?' · calendrier partiel':'');
}
function currentBars(d){
 return Object.entries({'5m':300000,'15m':900000,'1h':3600000,'4h':14400000})
 .every(([k,n])=>d.closes?.[k]===Math.floor(Date.now()/n)*n);
}
function swingView(d){
 const x=d.desk.swing,step=28800000,now=Date.now(),title=el('swingTitle'),why=el('swingWhy');
 const plan=el('swingPlan'),levels=el('swingLevels');
 const review=el('reviewTitle'),info=el('reviewStats');
 review.textContent='Simulation 8 h · données insuffisantes';info.textContent='';
 plan.replaceChildren();levels.replaceChildren();title.className='amber';
 title.textContent='Attendre';document.title='BTC · Rejet 8 h | Radar';
 if(!x||x.at!==Math.floor(now/step)*step||x.series?.at(-1)?.[0]!==x.at||
    ![x.low,x.high,x.distance].every(v=>Number.isFinite(v)&&v>0)){
   why.textContent='Bougies 8 h indisponibles. Aucun scénario affiché.';return
 }
 const r=x.review;
 if(r&&Array.isArray(r.trades)&&r.end===Math.floor(now/14400000)*14400000){
   review.textContent='21 jours simulés · '+r.trades.length+(r.trades.length===1?' trade clôturé · ':' trades clôturés · ')+num(r.net,2)+' USDC';
   info.textContent='Du '+clock(r.start,true)+' au '+clock(r.end,true)+' Paris · repli maximal réalisé '+num(r.dd,2)+' USDC · '+(r.active?r.active+' en cours à la dernière clôture':'aucune position à la dernière clôture')+'. '+r.trades.slice(-3).reverse().map(t=>clock(t.at,true)+' '+t.side+' '+num(t.net,2)+' USDC').join(' · ');
 }
 const next=clock(x.at+step,true)+' Paris';
 levels.innerHTML=[['LONG',x.low,'Passage sous ce seuil puis clôture haussière au-dessus'],['SHORT',x.high,'Passage au-dessus puis clôture baissière en dessous']].map(([side,p,label])=>
 '<div class="lane"><strong class="'+side+'">'+side+'</strong><br><b>'+usd(p)+'</b><small>'+label+'</small></div>').join('');
 why.textContent='Aucun rejet à '+clock(x.at)+'. Prochaine clôture le '+next+'.';
 const w=d.watch8,p=w?.position,e=w?.event;
 if(!w){why.textContent='Suivi 8 h indisponible. Aucun plan affiché.';return}
 if(p){
   const fresh=now-p.at<120000&&now>=p.at;
   title.className=p.side;title.textContent=p.side+(fresh?' · simulation':' · suivi simulé');
   document.title=p.side+' · Simulation 8 h | Radar';
   why.textContent='Entrée simulée le '+clock(p.opened,true)+' Paris. '+(fresh?'Rejet confirmé.':'Position déjà ouverte, aucune nouvelle entrée.')+' Prochaine clôture le '+next+'.';
   plan.innerHTML='<div class="metrics">'+[['Entrée estimée',num(p.entry,2)+' $'],['Stop actuel',num(p.stop,2)+' $'],['Stop initial',num(p.initial,2)+' $'],['Risque initial',num(p.risk,2)+' USDC'],['Taille',num(p.qty,5)+' BTC'],['Position',num(p.qty*p.entry,2)+' USDC'],['Marge à ×5',num(p.qty*p.entry/5,2)+' USDC']].map(([k,v])=>'<div class="box"><small>'+k+'</small><b>'+v+'</b></div>').join('')+'</div><p>Stop suiveur 8 h · sans TP fixe · fin au plus tard le '+clock(p.deadline,true)+' Paris. Aucun ordre réel.</p>';
 }else if(e?.kind==='Préalerte'&&e.at>=x.at){
   why.textContent='Préalerte '+e.side+' du '+clock(e.at)+' · '+e.body;
 }else if(e?.kind==='Sortie'&&now-e.at<step){
   why.textContent='Sortie simulée '+e.side+' · '+e.body+' Prochaine clôture le '+next+'.';
 }else if(x.side){
   why.textContent='Rejet '+x.side+' à '+clock(x.at)+' · '+(r?.blocked?'Simulation 21 jours occupée ou en pause.':'Aucune nouvelle entrée retenue.')+' Prochaine clôture le '+next+'.';
 }
 if(d.failure)why.textContent+=' '+d.failure+'.';
}

function overview(d){
 if(!d||!Number.isFinite(d.mark)||!currentBars(d)||d.desk?.plans?.length!==2)throw Error('Incomplete snapshot');
 const pp=['LONG','SHORT'].map(side=>d.desk.plans.find(p=>p.side===side));
 const ss=pp.map(p=>d.sides.find(s=>s.side===p.side));
 const candidates=pp.filter((p,i)=>p.eligible&&ss[i].active);
 const plan=candidates.length===1?candidates[0]:null;
 const selected=plan||pp.find(p=>p.early)||pp.find((p,i)=>ss[i].reason||ss[i].active);
 const s=selected&&ss[pp.indexOf(selected)];
 let title='Attendre',why='Aucun scénario confirmé. Prochaine clôture à '+clock(d.closes['15m']+900000)+' (Paris).',color='amber';
 el('simplePlan').replaceChildren();
 if(plan){
   const html=sizePlan({...s,levels:plan.targets,stop:plan.stop},+el('margin').value,+el('risk').value,+el('lev').value,d.stats['15m'].atr);
   if(html.startsWith('<div')){
     title=plan.side;color=plan.side;
     why=s.reason+' · '+s.confirm+'. Plan simulé au cours actuel, valable tant que le signal reste actif.';
     el('simplePlan').innerHTML=html.replace('Objectif TP2','Objectif (2,5 R)');
   }else why=html;
 }else if(candidates.length>1)why='Signaux contradictoires.';
 else if(selected)why=selected.side+' · '+(selected.early?selected.label+' vers '+usd(selected.trigger):s.active?'Volume et tendance 4 h insuffisants':s.note)+'. Entrée non confirmée.';
 el('verdict').textContent=title;el('verdict').className=color;
 el('why').textContent=why;el('liveQuote').textContent=usd(d.mark);
 el('fresh').textContent='Prix de référence · '+clock(d.checked*1000)+' Paris';
 el('lanes').innerHTML=pp.map((p,i)=>{
   const count=p.checks.filter(Boolean).length;
   const level=ss[i].reason||p.early?p.trigger:i?d.support:d.resistance;
   return '<div class="lane"><div class="row"><strong class="'+p.side+'">'+p.side+'</strong><span class="hint">'+count+'/7</span></div><div class="bar '+p.side+'"><i style="width:'+100*count/7+'%"></i></div><small>'+(ss[i].reason||p.early?'Pivot':i?'Support 6 h':'Résistance 6 h')+'</small><b>'+usd(level)+'</b></div>'
 }).join('');
 const names=['Cassure ou rejet 15 min','Volume ≥ 1,2 ×','Tendance 4 h','Prix ou MACD 1 h','Retest ou rupture du pivot','Prix, 5 min et risque','Stoch RSI 15 min'];
 el('simpleChecks').innerHTML=names.map((n,j)=>'<div class="checkrow">'+n+'<span>'+pp.map(p=>'<span class="'+(p.checks[j]?p.side:'hint')+'">'+p.side+(p.checks[j]?' ✓':' —')+'</span>').join(' · ')+'</span></div>').join('');
 el('briefMacro').textContent=briefMacro(d.news?.macro);
 // Frozen 58j;2;ATR;2.5R;marche;0 cohort. [trades, net wins, target hits]
 const ref={'Résistance franchie puis défendue':[10,2,1],'Support cassé puis reprise échouée':[27,9,6],'Rejet puis rupture du creux':[1,1,1]}[s?.reason];
 const [n,w,t]=ref||[38,12,8];
 el('odds').textContent=ref&&n<10?'Historique insuffisant · '+n+' cas':num(100*w/n)+' % de trades gagnants · '+w+'/'+n+(ref?' sur ce scénario':' tous scénarios E');
 el('sample').textContent='Cible atteinte '+t+' fois sur '+n+' en simulation historique. Probabilité du prochain trade inconnue. Rentabilité non démontrée.';
 const last=saved(d.history)[0];
 swingView(d);btcView(d);
 el('lastSeen').textContent='Clôture 15 min à '+clock(d.closes['15m'])+' · '+(last?'Dernière détection '+last.side+' le '+clock(last.at*1000,true):'Aucune détection enregistrée')+(d.observation?.missing?' · '+d.observation.missing+' relevés manqués':'')+' · Aucun ordre réel';
}
function deepLink(){
 if(window.location?.hash==='#plan')el('legacy').open=true;
 if(['#position','#osc','#flow','#macro'].includes(window.location?.hash))el('advanced').open=true;
}
deepLink();window.addEventListener('hashchange',deepLink);
el('plan').addEventListener?.('input',()=>{if(snap&&snap.desk&&currentBars(snap))overview(snap)});
"""

JS += btc_chart.JS + r'''
setInterval(()=>{if(snap?.desk&&!el('body').hidden&&el('swingTitle').className!=='amber')swingView(snap)},1000);
'''
