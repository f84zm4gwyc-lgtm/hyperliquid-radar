"""BTC chart. Read-only, closed candles, no external scripts."""
HTML = r"""
<style>
#btcNav,#btcChart .tools,#btcChart .key{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
#btcNav{margin-bottom:14px;border-bottom:1px solid #253740;gap:18px}
#btcNav button,#btcChart button{background:transparent;color:#a6bbc9;font:600 13px system-ui;cursor:pointer;border:0;padding:9px 10px;border-radius:7px}
#btcNav button{font-size:15px;padding:8px 2px 12px;border-bottom:2px solid transparent;border-radius:0}
#btcNav button[aria-pressed=true]{color:#59e4c4;border-color:#59e4c4}
#btcChart button:hover,#btcChart button[aria-pressed=true]{background:#203947;color:white}
#btcChart button:disabled{opacity:.35;cursor:default}
#btcChart{padding:18px;background:#0d1923;border:1px solid #263945;border-radius:16px;margin:0}
#btcChart h2{margin:0;font-size:21px}
#btcChart .tools{gap:2px}#btcChart .key{gap:6px 15px;font-size:12px;color:#b9c9d6;margin:9px 0}
#btcChart input{accent-color:#5ce2c0;vertical-align:middle;margin:0 4px 2px 0}
#btcChart label{cursor:pointer}#btcChart .amber{color:#ffcb83}
#btcBars{height:clamp(440px,61vh,640px);touch-action:pan-y;cursor:crosshair;outline-offset:3px}
#btcInfo{min-height:22px;font-size:13px;color:#ccdbe5;font-variant-numeric:tabular-nums}
#btcChart .sky{color:#77caff}#btcChart .violet{color:#c4a0ff}
#btcChart .rule{padding-top:10px;border-top:1px solid #253740}
@media(max-width:600px){#btcChart{padding:11px 8px}#btcChart button{padding:8px}#btcChart .row{gap:6px}#btcChart .key{gap:5px 10px}#btcInfo{min-height:40px;font-size:12px}#btcBars{height:455px}}
</style>
<nav id="btcNav" aria-label="Vue BTC"><button id="goHome" aria-pressed="true">Décision</button><button id="goChart" aria-pressed="false">Graphique</button></nav>
<section id="btcChart" hidden>
 <div class="row"><h2>BTC / USDC <small>· perpétuel</small></h2><b id="btcMark"></b></div>
 <div class="row"><div id="btcFrames" class="tools"><button data-unit="5m">5 min</button><button data-unit="15m" aria-pressed="true">15 min</button><button data-unit="1h">1 h</button><button data-unit="4h">4 h</button><button data-unit="8h">8 h</button></div>
 <div class="tools"><button id="btcPrev" aria-label="Bougies précédentes">←</button><button id="btcMinus" aria-label="Dézoomer">−</button><button id="btcPlus" aria-label="Zoomer">+</button><button id="btcNext" aria-label="Bougies suivantes">→</button><button id="btcReset">Récent</button></div></div>
 <div class="key rule"><label><input id="btcAvg" type="checkbox" checked><span class="sky">EMA 20</span> / <span class="amber">50</span></label>
 <label><input id="btcSR" type="checkbox" checked>Niveaux</label><label><input id="btcHits" type="checkbox" checked>Signaux</label><label><input id="btcVol" type="checkbox" checked>Volume</label></div>
 <div class="key" id="btcLevels"></div><div class="hint" id="btcNow"></div><div id="btcInfo"></div>
 <svg id="btcBars" role="img" aria-label="Chandeliers, RSI et Stoch RSI synchronisés. Flèches gauche et droite pour lire une clôture." tabindex="0"></svg>
 <div id="btcSignals" class="hint"></div>
 <small class="rule" style="display:block;margin-top:8px">Clôtures en heure de Paris · Survole ou touche une bougie. Glisse pour naviguer. En 8 h, niveaux des 12 dernières bougies et rejets bruts L/S, sans filtre de portefeuille. Autres vues · niveaux 6 h et détections 15 min.</small>
</section>
"""

JS = r"""
const btcView=(()=>{
 const svg=el('btcBars'),panel=el('btcChart'),up='#51dfbc',down='#ff8296',sky='#77caff',gold='#ffc273',purple='#c4a0ff',muted='#92aaba';
 let data,unit='15m',count=window.innerWidth<600?28:60,back=0,selected=null,drag=null,step=1,visible=[],cursor=0;
 const round=x=>Math.round(x*100)/100;
 function line(x,y,x2,y2,c,dash=''){
   return '<line x1="'+round(x)+'" y1="'+round(y)+'" x2="'+round(x2)+'" y2="'+round(y2)+'" stroke="'+c+'" stroke-dasharray="'+dash+'"/>'
 }
 function label(x,y,t,c=muted,a='start',size=11){
   return '<text x="'+round(x)+'" y="'+round(y)+'" fill="'+c+'" text-anchor="'+a+'" font-size="'+size+'">'+t+'</text>'
 }
 function box(x,y,w,h,c){return '<rect x="'+round(x)+'" y="'+round(y)+'" width="'+round(w)+'" height="'+round(h)+'" fill="'+c+'"/>'}
 function render(){
   if(panel.hidden||!data)return;
   const swing=unit==='8h',x=data.desk.swing;
   if(swing&&(!x||x.at!==Math.floor(Date.now()/28800000)*28800000))throw Error('8h');
   const support=swing?x.low:data.support,resistance=swing?x.high:data.resistance;
   const all=swing?x.series:data.desk.series[unit],W=svg.clientWidth,H=svg.clientHeight;
   if(!W||!H)return;
   const n=Math.min(count,all.length);
   back=Math.min(Math.max(0,back),all.length-n);
   visible=all.slice(all.length-back-n,all.length-back);
   const v=visible,first=v[0][0],last=v.at(-1)[0],ms=v[1][0]-first;
   if(v.some(r=>![0,3,4,5,6,7,8,9,10].every(i=>Number.isFinite(r[i]))))throw Error('OHLC');
   const sr=el('btcSR').checked,avg=el('btcAvg').checked,hits=el('btcHits').checked,vol=el('btcVol').checked;
   el('btcPrev').disabled=back===all.length-n;el('btcNext').disabled=!back;
   el('btcPlus').disabled=n<=12;el('btcMinus').disabled=n===all.length;
   el('btcMark').textContent=usd(data.mark)+' · référence';
   el('btcLevels').innerHTML=sr?'<span class="up">Support '+usd(support)+'</span><span class="down">Résistance '+usd(resistance)+'</span>':'';
   const active=data.sides?.find(s=>s.active);
   el('btcNow').textContent=hits&&swing?'Rejets 8 h · historique simulé':hits?(active?'Détection 15 min · '+active.side+' · '+usd(active.price)+' · Voir Alertes 15 min':'Aucune détection active'):'';
   const events=hits&&swing?v.filter(r=>r[11]).map(r=>({side:r[11],price:r[3],at:r[0]/1000})).reverse():hits?saved(data.history).filter(e=>['LONG','SHORT'].includes(e.side)&&Number.isFinite(e.price)&&e.at*1000>first-ms&&e.at*1000<=last):[];
   const prices=v.flatMap(r=>avg?[r[5],r[6],r[9],r[10]]:[r[5],r[6]]);
   if(sr)prices.push(support,resistance);
   const min=Math.min(...prices),max=Math.max(...prices),pad=Math.max(1,(max-min)*.11);
   const right=W-57,bottom=Math.floor(H*.54),vh=vol?32:0,band=(H-25-bottom-vh)/2;
   step=(right-4)/n;
   const X=i=>4+step*(i+.5),Y=p=>8+(max+pad-p)/(max-min+2*pad)*(bottom-12);
   const osc=(j,z)=>bottom+vh+j*band+24+(1-z/100)*(band-31);
   const path=(k,y,c)=>{
     let d='',move=true;
     v.forEach((r,i)=>{if(!Number.isFinite(r[k])){move=true;return}
       d+=(move?'M':'L')+round(X(i))+' '+round(y(r[k]));move=false});
     return '<path d="'+d+'" stroke="'+c+'" stroke-width="1.45" fill="none"/>'
   };
   const grid='#253845',ticks=W<390&&ms*n>=86400000?2:W<560?3:6;
   let out='';
   for(let j=0;j<=4;j++){
     const p=max-(max-min)*j/4;
     out+=line(0,Y(p),right,Y(p),grid)+label(W-1,Y(p)+4,num(p),muted,'end')
   }
   for(let j=0;j<ticks;j++){
     const i=Math.round(j*(n-1)/(ticks-1)),t=v[i][0];
     out+=line(X(i),6,X(i),H-25,grid,'2 5')+label(X(i),H-6,ms*n>=86400000?clock(t,true).slice(0,5)+' '+clock(t):clock(t),muted,j===0?'start':j===ticks-1?'end':'middle',10)
   }
   for(const j of [0,1]){
     const hi=j?80:70,lo=100-hi,y=z=>osc(j,z);
     out+=line(0,bottom+vh+j*band,W,bottom+vh+j*band,grid)+box(0,y(hi),right,y(lo)-y(hi),j?'#77caff0c':'#b794ff12');
     for(const z of [hi,50,lo])out+=line(0,y(z),right,y(z),'#405469','3 4')+label(W-8,y(z)+4,z,muted,'end');
     out+=path(j?1:8,y,j?sky:purple);if(j)out+=path(2,y,gold)
   }
   const vmax=Math.max(1,...v.map(r=>r[7])),bw=Math.max(1,step*.68);
   v.forEach((r,i)=>{
     const [,,,c,o,h,l,volume]=r,col=c>=o?up:down,x=X(i);
     out+=line(x,Y(h),x,Y(l),col)+box(x-bw/2,Y(Math.max(c,o)),bw,Math.max(1,Math.abs(Y(c)-Y(o))),col);
     if(vol)out+=box(x-bw/2,bottom+vh-3-volume/vmax*26,bw,volume/vmax*26,col+'77')
   });
   if(avg)out+=path(9,Y,sky)+path(10,Y,gold);
   if(sr)for(const [p,col] of [[support,up],[resistance,down]])out+=line(0,Y(p),right,Y(p),col,'6 4');
   const lastY=Y(v.at(-1)[3]);
   out+=line(0,lastY,right,lastY,'#c7e4f2','2 3')+box(right,lastY-9,57,18,'#d7eaf4')+label(W-4,lastY+4,num(v.at(-1)[3]),'#08151e','end');
   const ix=e=>Math.max(0,Math.ceil((e.at*1000-first)/ms));
   for(const e of events){
     const i=ix(e),long=e.side==='LONG',x=Math.max(9,Math.min(right-8,X(i))),y=long?Y(v[i][6])+11:Y(v[i][5])-11;
     out+='<circle cx="'+x+'" cy="'+y+'" r="8" fill="'+(long?up:down)+'"/>'+label(x,y+4,long?'L':'S','#061320','middle')
   }
   cursor=selected==null?n-1:v.findIndex(r=>r[0]===selected);
   if(cursor<0){cursor=n-1;selected=null}
   const r=v[cursor];
   out+=line(X(cursor),4,X(cursor),H-23,'#c2d6e0','3 3');
   out+=label(2,bottom+vh+16,'RSI 14   '+num(r[8],1),purple,'start',12)+label(2,bottom+vh+band+16,'Stoch RSI   K '+num(r[1],1),sky,'start',12)+label(145,bottom+vh+band+16,'D '+num(r[2],1),gold,'start',12);
   svg.setAttribute('viewBox','0 0 '+W+' '+H);svg.innerHTML=out;
   el('btcInfo').textContent=clock(r[0],true).slice(0,-3)+' · O '+num(r[4])+'   H '+num(r[5])+'   B '+num(r[6])+'   C '+num(r[3])+(vol?' · Vol. '+num(r[7],1)+' BTC':'');
   const here=events.filter(e=>ix(e)===cursor);
   const notices=here.length?here:events.slice(0,1);
   const pending=hits&&!swing&&!back?saved(data.history).filter(e=>e.at*1000>last&&['LONG','SHORT'].includes(e.side)):[];
   el('btcSignals').textContent=hits?[...pending.map(e=>e.side+' à '+clock(e.at*1000,true)+' · bougie en cours'),...notices.map(e=>'Détection '+e.side+' · '+clock(e.at*1000,true)+' · '+usd(e.price))].join(' / ')||'Aucune détection enregistrée sur cette plage.':'';
 }
 function paintChart(){
   try{render()}catch{svg.replaceChildren();el('btcNow').textContent='';el('btcLevels').textContent='';el('btcInfo').textContent='Graphique indisponible';el('btcSignals').textContent=''}
 }
 function toggle(on){
   panel.hidden=!on;el('overview').hidden=on;el('advanced').hidden=on;
   el('goChart').setAttribute('aria-pressed',String(on));el('goHome').setAttribute('aria-pressed',String(!on));paintChart()
 }
 function navigate(on){window.history.replaceState(null,'',on?'#graphique':'#overview');toggle(on)}
 function change(delta,pan=0){count=Math.max(12,Math.min(72,count+delta));back+=pan;selected=null;paintChart()}
 function pick(i){selected=visible[Math.min(visible.length-1,Math.max(0,i))]?.[0];paintChart()}
 if(svg.addEventListener){
   el('goChart').onclick=()=>navigate(true);el('goHome').onclick=()=>navigate(false);
   el('btcFrames').onclick=e=>{if(!['5m','15m','1h','4h','8h'].includes(e.target.dataset.unit))return;unit=e.target.dataset.unit;choose('btcFrames','unit',unit);back=0;change(0)};
   for(const k of ['btcSR','btcAvg','btcHits','btcVol'])el(k).onchange=paintChart;
   el('btcPlus').onclick=()=>change(-10);el('btcMinus').onclick=()=>change(10);
   el('btcPrev').onclick=()=>change(0,8);el('btcNext').onclick=()=>change(0,-8);
   el('btcReset').onclick=()=>{back=0;count=svg.clientWidth<520?28:60;change(0)};
   const pointer=e=>pick(Math.floor((e.clientX-svg.getBoundingClientRect().left-4)/step));
   svg.onpointerdown=e=>{svg.setPointerCapture(e.pointerId);drag=[e.clientX,back];pointer(e)};
   svg.onpointermove=e=>{if(drag&&Math.abs(e.clientX-drag[0])>5){back=drag[1]+Math.round((e.clientX-drag[0])/step);selected=null;paintChart()}else pointer(e)};
   svg.onpointerup=svg.onpointercancel=svg.onlostpointercapture=()=>{drag=null};
   svg.onpointerleave=e=>{if(!drag&&e.pointerType==='mouse'){selected=null;paintChart()}};
   svg.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();pick(cursor+(e.key==='ArrowLeft'?-1:1))}};
   svg.onwheel=e=>{if(e.ctrlKey||e.metaKey)return;e.preventDefault();change(e.deltaY>0?6:-6)};
   window.addEventListener('resize',paintChart);
   const route=()=>toggle(window.location?.hash==='#graphique');
   window.addEventListener('hashchange',route);route()
 }
 return d=>{data=d;paintChart()}
})();
"""
