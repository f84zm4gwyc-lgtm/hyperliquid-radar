import short_watch as w,asyncio
b=lambda l,h,c:dict(t=0,T=299999,l=l+900,h=h+900,c=c+900)
m=[b(100,105,103)]*24+[b(98,102,99),b(98,101,99)]
bars={'15m':m,'1h':[b(96,100,98),b(100,103,101),b(90,99,95),b(99,101,100),b(96,99,98)],'5m':[m[-1]],'4h':m}
stats={'1h':{'hist':1,'previous':0}}
s=w.setup(bars,999,stats)
assert s and s['level']==1000
assert not w.setup(bars,1001,stats)
m[-4]=b(99,103,102)
m[-2:]=[b(100,105.1,101),b(97,101,98)]
bars['5m']=m[-1:]
assert w.setup(bars,998,stats)
bars['1h'][-1]=b(97,102,101)
assert not w.setup(bars,998,stats)
assert w.indicators(m*8)['macd']
class Req: app={'short_state':{'checked':0,'ok':True}}
assert asyncio.run(w.status(Req())).text=='{"ok": false}'
from types import SimpleNamespace
def rejects(op):
    try: op()
    except ValueError: return
    raise AssertionError("was not rejected")
e=SimpleNamespace(connected=True,mark={'BTC':{'_ts':100,'mark':1000}},book={'BTC':{'_ts':100,'ask':1000.1,'bid':1000}})
assert w.verified_bid(e,101)==1000
rejects(lambda:w.verified_bid(e,131))
e.book['BTC']['ask']=1001
rejects(lambda:w.verified_bid(e,102))
e.book['BTC']['ask']=1000.1
e.mark['BTC']['mark']=990
rejects(lambda:w.verified_bid(e,103))
stats['1h']={'hist':-2,'previous':-1}
assert w.setup(bars,998,stats)
bars['5m']=[dict(t=300000,h=1010,c=998)]
assert not w.setup(bars,998,stats)

# Only consecutive closed BTC bars, including the latest, are admissible.
class Snapshot:
    def post(self,*args,**kwargs): return self
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    def raise_for_status(self): pass
    async def json(self): return self.rows

snap = Snapshot()
end = 1797667200000
for tf in ['5m','15m','1h','4h']:
    step = w.TF_MS[tf]
    edge = end//step*step
    rows = [dict(t=t,T=t+step-1,s='BTC',i=tf,o=100,h=101,l=99,c=100,v=10)
            for t in range(edge-200*step,edge+step,step)]
    snap.rows = rows
    run = lambda: asyncio.run(w.closed(snap,tf,edge+5000,{}))
    assert len(run())==200 and run()[-1]['T']==edge-1
    snap.rows = rows[:-2]
    rejects(run)
    snap.rows = rows[:80]+rows[81:]
    rejects(run)
    snap.rows = rows
    snap.rows[-2]['s']='ETH'
    rejects(run)
print("BTC short regressions passed")
