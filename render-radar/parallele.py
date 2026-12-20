"""Private EF simulation. Public HTTP surface exposes only collection health."""
import asyncio,json,os,time
from pathlib import Path
from datetime import datetime
import aiohttp
from aiohttp import web
import lab,lab_live,collecte
from lab import Q,H,stamp
START=int(datetime.fromisoformat('2026-12-19T21:30:00+01:00').timestamp()*1000)
END=START+48*H
status={}
def lock(p,b,t):
    s=p['sign']
    level=p['entry']
    if s*(b['c']-level)>=p['risk']/p['qty'] and s*(level-p['sl'])>0:
        p['sl']=level
        p['moves'].append([stamp(t),level])

def simulate(data,until,rates,start=START,end=END):
    # This process has one simulation thread and no other users of lab.
    old=lab.trail
    cache={}
    out={}
    try:
        for mode,fn in [('E',lambda *args:None),('F',lock)]:
            lab.trail=fn
            for bp in (2,5):
                rows,trades,pos,s=lab.variant('C',{},cache,data,until,rates,start,end,bp/10000,True)
                for x in trades+([pos] if pos else []):
                    x['rationale'][0]='TP2 fixe' if mode=='E' else 'TP2 et stop au prix initial après 1R'
                    if x.get('reason')=='TP1':x['reason']='TP2'
                out[mode,bp]=(s,lab.metrics(trades,[r['equity'] for r in rows]),trades,pos)
    finally:lab.trail=old
    return out

async def run():
    last=None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=18)) as session:
        while True:
            cut=min(END,(collecte.now()-45000)//Q*Q)
            if cut>=START and cut!=last:
                try:
                    data,rates=await lab_live.load(session,START,cut,END)
                    out=await asyncio.to_thread(simulate,data,cut,rates)
                    for (mode,bp),(s,m,trades,pos) in out.items():
                        print('EF SUMMARY',mode,bp,json.dumps(dict(**s,metrics=m),separators=(',',':')),flush=True)
                        for x in trades+([pos] if pos else []):
                            print('EF TRADE',mode,bp,json.dumps(x,separators=(',',':')),flush=True)
                    last=cut
                    status.update(cloture=stamp(cut),termine=cut==END,erreur=False)
                    if cut==END:return
                except Exception as e:
                    status.update(erreur=True)
                    print('EF RETRY',type(e).__name__,str(e)[:120],flush=True)
                    await asyncio.sleep(40)
            await asyncio.sleep(5)

async def collector(db):
    while collecte.now()<END+120000:
        try:
            await asyncio.wait_for(collecte.run(db),(END+120000-collecte.now())/1000)
        except asyncio.TimeoutError:return
        except Exception as e:
            print('EF COLLECT RETRY',type(e).__name__,flush=True)
            await asyncio.sleep(10)

async def context(app):
    db=collecte.init(Path(__file__).with_name('btc.sqlite'))
    app['db']=db
    tasks=[asyncio.create_task(run()),asyncio.create_task(collector(db))]
    try:yield
    finally:
        for t in tasks:t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        db.close()

async def health(req):
    state=dict(status)
    now=collecte.now()
    for k in ('context','trade'):
        state[k]=round((now-collecte.LIVE[k])/1000,1) if k in collecte.LIVE else None
    state['volume']=collecte.LIVE.get('volume')
    state['premier']=stamp(collecte.LIVE['debut']+Q) if 'debut' in collecte.LIVE else None
    state['flux']=dict(req.app['db'].execute('select etat,count(*) from flux group by etat'))
    return web.json_response(state,headers={'Cache-Control':'no-store'})

async def page(req):
    return web.Response(content_type='text/html',text="""<!doctype html><html lang="fr"><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1"><title>LAB E/F · Suivi</title>
<style>body{background:#091820;color:#edf9fb;font:17px/1.6 system-ui;margin:9vh auto;max-width:620px;padding:20px}
small,b{color:#5cebc6}article{padding:18px;background:#102832;border-radius:12px;margin:12px 0}p{color:#a6bac5}</style>
<small>HYPERLIQUID · BTC / SIMULATION</small><h1>Collecte E et F</h1>
<article>Dernière clôture traitée · Paris<br><b id=c>…</b></article>
<article>Dernier échange / contexte<br><b id=t>…</b><br>Volume observé sur le quart d’heure en cours<br><b id=v>…</b></article>
<article>Quarts d’heure depuis le démarrage<br><b id=f>…</b></article>
<p id=s>Chargement</p><p>Fin le 21 décembre 2026 à 21 h 30, heure de Paris. Les résultats restent privés. Aucun ordre.</p>
<script>
const put=(id,v)=>document.getElementById(id).textContent=v;
async function refresh(){try{const d=await (await fetch('/etat',{signal:AbortSignal.timeout(8000)})).json();
put('c',d.cloture?new Date(d.cloture).toLocaleString('fr-FR',{timeZone:'Europe/Paris'}):'En attente');
put('t',[d.trade,d.context].map(x=>x==null?'indisponible':x+' s').join(' / '));
put('v',d.volume==null||d.termine?'—':d.volume+' BTC');
put('f',Object.entries(d.flux).map(([k,n])=>n+' '+k).join(' · ')||'En attente du premier quart d’heure');
put('s',d.termine?'Simulation terminée':d.erreur?'Nouvelle tentative en cours':d.trade==null||d.context==null||Math.max(d.trade,d.context)>20?'Flux à vérifier':'Flux reçu · actualisation toutes les 10 s');
if(d.termine)return}catch{put('s','Hors ligne · valeurs précédentes')}setTimeout(refresh,10000)}refresh()</script></html>""")

if __name__=='__main__':
    app=web.Application()
    app.cleanup_ctx.append(context)
    app.router.add_get('/',page)
    app.router.add_get('/etat',health)
    web.run_app(app,host='0.0.0.0',port=int(os.getenv('PORT','10000')),access_log=None)
