const fs=require('fs'),vm=require('vm'),assert=require('assert'),els={};
function el(){return {style:{},children:[],classList:{add(){}},querySelector:()=>null,querySelectorAll:()=>[],replaceChildren(){this.children=[];this.innerHTML=''},appendChild(v){this.children.push(v)},append(...vs){this.children.push(...vs)}}}
const doc={getElementById:name=>els[name]??=el(),createElement:el,addEventListener(){}}
const ctx=vm.createContext({document:doc,window:{history:{replaceState(){}},addEventListener(){}},fetch:async()=>({ok:false,json:async()=>({})}),AbortSignal,setInterval(){},console})
vm.runInContext(require('child_process').execFileSync('python',['-c',"import asyncio,short_watch;print(asyncio.run(short_watch.live(None)).text.split('<script>')[1].split('</script>')[0])"],{encoding:'utf8'}),ctx)
vm.runInContext("snap={price:46100,checked:Date.now()/1000,desk:{plans:[],band:80},sides:[],support:45000,resistance:47000,news:{macro:{events:[{at:Date.now()/1000,name:'PIB',source:'BEA',quality:'live'}],checked:Date.now()/1000,state:'proche',missing:[],sources:{},rates:{date:'2026-12-18',values:[3,4],bp:[1,-1]}},feeds:{Fed:[[Date.now()/1000-60,'<b>FOMC</b>','https://www.federalreserve.gov/']]}}};plans();agendaView();headlines()",ctx)
assert.match(JSON.stringify(els.lead),/PIB/);assert.match(JSON.stringify(els.agenda),/Vigilance/);assert.match(JSON.stringify(els.stories),/FOMC/);console.log('OK')
for(const side of ['LONG','SHORT']){
 const v=vm.runInContext("sizePlan({side:'"+side+"',price:50000,stop:"+(side=='LONG'?49600:50400)+",levels:[0,"+(side=='LONG'?51300:48700)+"]},500,25,5,120)",ctx)
 assert.match(v,/Objectif TP2/);assert.match(v,/Levier simulé/)
}
const run=s=>vm.runInContext(s,ctx);
run("Object.assign(snap,{ok:true,ask:46001,price:45999,mark:46000,stats:{'1h':{hist:3,previous:2},'15m':{atr:100}}})");
for(const [k,v] of Object.entries({Entry:46500,Qty:.2,Lev:20,Stop:47000,Liq:46900,Fund:-2})){
 Object.assign(doc.getElementById('p'+k),{valueAsNumber:v,validity:{}})
}
doc.getElementById('pSide').value='SHORT';
els.tabs.onclick({target:{dataset:{tab:'position'}}});
assert.match(els.riskMessage.textContent,/Liquidation possible/);
assert.match(els.posValues.innerHTML,/87,63/);
assert.match(els.riskMessage.textContent,/MACD/);
els.pSide.value='LONG';
els.posInputs.oninput();
assert.match(els.riskMessage.textContent,/Stop atteint/);
assert.match(els.posValues.innerHTML,/-112,36/);
els.pLiq.valueAsNumber=NaN;
els.posInputs.oninput();
assert.match(els.riskMessage.textContent,/non renseignée/);
els.pLev.valueAsNumber=41;
els.posInputs.oninput();
assert.equal(els.posValues.innerHTML,'');
run("snap.checked-=80;positionView()");
assert.match(els.riskMessage.textContent,/indisponible/);
run("snap.market={flow:{asof:Date.now(),buy:null,delta:.01,hourly:.01,low:46000}};liquid()");
assert.match(els.flow.innerHTML,/Données partielles/);
assert.doesNotMatch(els.flow.innerHTML,/100,0 %/);
console.log('Position, stale data and missing flow OK');
for(const [id,value] of Object.entries({margin:500,risk:25,lev:5}))doc.getElementById(id).value=value;
run(`snap.history=[];snap.closes={};for(const [k,n] of Object.entries({'5m':300000,'15m':900000,'1h':3600000,'4h':14400000}))snap.closes[k]=Math.floor(Date.now()/n)*n;
snap.sides=['LONG','SHORT'].map(side=>({side,active:false}));
snap.desk.plans=snap.sides.map(s=>({side:s.side,checks:[false,false,false,false,false,false,false]}));
overview(snap)`);
assert.equal(els.verdict.textContent,'Attendre');
assert.match(els.briefMacro.textContent,/Vigilance/);
for(const i of [0,1]){
 run(`Object.assign(snap.sides[${i}],{active:true,price:50000,confirm:'MACD',reason:${i}?'Support cassé puis reprise échouée':'Résistance franchie puis défendue'});
 Object.assign(snap.desk.plans[${i}],{eligible:true,stop:${i}?50400:49600,targets:[0,${i}?48700:51300]});overview(snap)`);
 assert.equal(els.verdict.textContent,i?'SHORT':'LONG');
 assert.match(els.odds.textContent,i?/9\/27/:/2\/10/);
 assert.match(els.simplePlan.innerHTML,/Levier simulé/);
 run(`snap.sides[${i}].active=false;snap.desk.plans[${i}].eligible=false;overview(snap)`);
 assert.equal(els.verdict.textContent,'Attendre');
 assert.equal(els.simplePlan.innerHTML,'');
}
run("snap.closes['15m']-=900000");
assert.throws(()=>run('overview(snap)'),/Incomplete/);
console.log('Overview OK');
