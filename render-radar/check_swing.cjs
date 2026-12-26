// Offline DOM smoke test for the complete embedded viewer plus the indicator series.
const assert=require('node:assert/strict'),vm=require('node:vm'),exec=require('node:child_process').execFileSync;
const py=code=>exec('python',['-c',code],{encoding:'utf8'});
const javascript=py("import asyncio,short_watch;print(asyncio.run(short_watch.live(None)).text.split('<script>')[1].split('</script>')[0])");
const d=JSON.parse(py(`import short_watch as w,json
bars={}
for tf in ['5m','15m','1h','4h']:
 n=w.TF_MS[tf]
 bars[tf]=[dict(t=i*n,T=(i+1)*n-1,o=50000+i,h=50020+i,l=49980+i,c=50000+i+(-1)**i*3,v=i+1) for i in range(200)]
stats={tf:w.indicators(rows) for tf,rows in bars.items()}
sides=[w.assess(bars,50200,stats,b) for b in (True,False)]
desk=w.desk.panel(bars,stats,sides,50200,50201,{},w.indicators)
for tf,seq in desk['series'].items():
 for j in (0,25,71):
  bars0=bars[tf][:129+j];b=bars0[-1];s=w.indicators(bars0)
  assert seq[j]==[b['T']+1,s['k'],s['d'],b['c'],b['o'],b['h'],b['l'],b['v'],s['rsi'],s['ema20'],s['ema50']]
print(json.dumps(dict(desk=desk,mark=50200,support=49980,resistance=50300,history=[])))`));
for(const width of [310,840]){
 const els={},get=id=>els[id]??={checked:true,clientWidth:width,clientHeight:485,style:{},setAttribute(k,v){this[k]=v},querySelectorAll:()=>[],addEventListener(){},replaceChildren(){this.innerHTML=''},getBoundingClientRect:()=>({left:0})};
 const ctx=vm.createContext({document:{getElementById:get,addEventListener(){}},window:{innerWidth:width,location:{hash:'#graphique'},history:{replaceState(){}},addEventListener(){}},fetch:async()=>({ok:false,json:async()=>({})}),AbortSignal,setInterval(){},d});
 vm.runInContext(javascript,ctx);
 const refresh=()=>vm.runInContext('btcView(d)',ctx);
 const svg=get('btcBars');
 const now=Date.now(),at=Math.floor(now/28800000)*28800000;
 d.price=50199;d.ask=50201;d.checked=(at+15000)/1000;
 d.desk.swing.at=at;d.desk.swing.series.forEach((r,i,a)=>r[0]=at-(a.length-1-i)*28800000);
 d.desk.swing.review={start:at-63*28800000,end:at,trades:[],net:0,dd:0,blocked:false};
 const go=lag=>vm.runInContext('Date.now=()=>'+(at+lag)+';swingView(d)',ctx);
 for(const side of ['LONG','SHORT']){
 d.watch8={position:{side,at,opened:at+15000,entry:50200,initial:49650,stop:49650,qty:0.04,risk:24,deadline:at+21*28800000}};
 d.desk.swing.side=side;d.desk.swing.distance=550;go(18000);
 assert.match(get('swingTitle').textContent,new RegExp(side));
 assert.match(get('swingPlan').innerHTML,/Stop initial/);assert.doesNotMatch(get('swingPlan').innerHTML,/NaN|undefined/);
 go(121000);assert.match(get('swingTitle').textContent,/suivi simulé/);assert.match(get('swingWhy').textContent,/aucune nouvelle entrée/);d.watch8={}
 }
 d.desk.swing.review.blocked=true;go(18000);assert.equal(get("swingPlan").innerHTML,"");
 d.desk.swing.side=null;go(19000);assert.equal(get('swingTitle').textContent,'Attendre')
 refresh();get('btcFrames').onclick({target:{dataset:{unit:'8h'}}});
 assert.match(svg.innerHTML,/Stoch RSI/);assert.doesNotMatch(svg.innerHTML,/NaN|undefined|Infinity/);
 console.log('OK',width);
}
