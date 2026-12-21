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
 for(const unit of ['5m','15m','1h','4h']){
  const t=d.desk.series[unit].at(-1)[0]/1000;
  d.history=[{side:'LONG',at:t-1,price:50200},{side:'SHORT',at:t+1,price:50210}];
  refresh();get('btcFrames').onclick({target:{dataset:{unit}}});
  assert.match(svg.innerHTML,/Stoch RSI/);assert.match(svg.innerHTML,/RSI 14/);
  assert.doesNotMatch(svg.innerHTML,/NaN|undefined|Infinity/);
  assert.match(svg.innerHTML,/>L<\/text>/);assert.doesNotMatch(svg.innerHTML,/>S<\/text>/);
  assert.match(get('btcSignals').textContent,/bougie en cours/);
  const recent=get('btcInfo').textContent;
  svg.onpointermove({clientX:10});assert.notEqual(get('btcInfo').textContent,recent);
  get('btcPlus').onclick();get('btcPrev').onclick();assert.notEqual(get('btcInfo').textContent,recent);
  get('btcReset').onclick();assert.equal(get('btcInfo').textContent,recent);
  get('btcHits').checked=false;get('btcHits').onchange();assert.doesNotMatch(svg.innerHTML,/<circle/);get('btcHits').checked=true;
 }
 get('goHome').onclick();assert.equal(get('btcChart').hidden,true);
 get('goChart').onclick();assert.equal(get('overview').hidden,true);
}
console.log('Chart and candle values OK');
