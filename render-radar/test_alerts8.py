import unittest, json, inspect
from unittest.mock import patch
from types import SimpleNamespace
import swing_alerts as a
import short_watch

T=1798329600000
T-=T%a.EIGHT
def sample(now,side='LONG'):
    x=dict(side=side,at=now//a.EIGHT*a.EIGHT,low=49500,high=50500,distance=500,
           review=dict(end=now//(4*a.H)*4*a.H,blocked=False))
    return dict(storage='partagé',price=50000,ask=50001,mark=50000,checked=now/1000,desk=dict(swing=x),
                closes={'4h':x['review']['end'],'5m':now//300000*300000})
def candles(t):
    return {tf:[dict(t=u,T=u+step-1,o=50000,h=50100,l=49900,v=10,c=50000) for u in range(t//step*step-200*step,t//step*step,step)]
            for tf,step in [('5m',300000),('15m',900000),('1h',a.H),('4h',4*a.H)]}

class MockStore:
    value=None
    async def get(self,k):return self.value
    async def eval(self,script,n,k,old,new):
        if (self.value or '')!=old:return 0
        self.value=new
        return 1
class Session:
    def __init__(self): self.messages=[]
    def post(self,url,json,allow_redirects):
        self.messages.append(json['text'])
        return self
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    status=200
    async def text(self):return 'ok'

class Alerts(unittest.IsolatedAsyncioTestCase):
    def test_isolation(self):
        src=inspect.getsource(short_watch.watch)
        self.assertNotIn('session.post(hook',src)
        self.assertNotIn('focus.notify',src)
        self.assertIn('swing_alerts.notify',src)
    def test_preview(self):
        for side in ['LONG','SHORT']:
            now=T+7*a.H
            d=sample(now,None);b=candles(now);state={}
            b['5m'][-1].update(l=49450,h=50550)
            d['mark']+=10 if side=='LONG' else -10
            self.assertEqual(a.advance(state,d,b,now)[:2],('Préalerte',side))
            self.assertIsNone(a.advance(state,d,b,now))
            self.assertNotIn('position',state)
    def test_safety(self):
        d=sample(T);d['desk']['swing']['review']['blocked']=True
        self.assertIsNone(a.advance({},d,{},T))
        self.assertIsNone(a.advance({},sample(T+120000),{},T+120000))
        with self.assertRaises(ValueError):a.advance({},sample(T),{},T+31000)
    def test_trailing_and_exit(self):
        for side,s in [('SHORT',-1),('LONG',1)]:
            state={}
            self.assertEqual(a.advance(state,sample(T,side),{},T)[0],'Confirmation')
            p=state['position'];stop=p['stop']
            self.assertLessEqual(p['risk'],25)
            t=T+a.EIGHT
            d=sample(t,None);b=candles(t)
            b['4h'][-1]['c']+=s*100
            self.assertEqual(a.advance(state,d,b,t)[0],'Stop suiveur')
            self.assertGreater((p['stop']-stop)*s,0)
            self.assertIsNone(a.advance(state,d,b,t))
            d.update(price=50000-s*600,ask=50001-s*600)
            self.assertEqual(a.advance(state,d,b,t)[0],'Sortie')
            self.assertNotIn('position',state)
            self.assertIsNone(a.advance(state,sample(t,side),b,t))
    def test_recovery(self):
        for expiry in [True,False]:
            state={};a.advance(state,sample(T),{},T)
            now=T+(21 if expiry else 4)*a.EIGHT
            b=candles(now)
            if not expiry:b['5m'][-50]['l']=48000
            msg=a.advance(state,sample(now),b,now)
            self.assertEqual(msg[0],'Sortie')
            self.assertIn('7 jours' if expiry else 'touché',msg[2])
    async def test_restart(self):
        with patch.object(a.time,'time',return_value=T/1000+5):
            for status in [200,500]:
                session=Session();session.status=status
                journal=SimpleNamespace(remote=MockStore())
                for i in range(2):
                    d=sample(T+5000)
                    await a.notify(d,journal,session,'fake',candles(T))
                self.assertEqual(len(session.messages),1)
                self.assertIn('×5',session.messages[0])
                self.assertEqual(bool(d['failure']),status!=200)
                self.assertEqual(d['watch8'],json.loads(journal.remote.value))
    async def test_timeout_not_retried(self):
        class Timeout(Session):
            async def __aenter__(self):raise TimeoutError()
        session=Timeout()
        journal=SimpleNamespace(remote=MockStore())
        with patch.object(a.time,'time',return_value=T/1000+5):
            with self.assertRaises(TimeoutError):
                await a.notify(sample(T+5000),journal,session,'fake',candles(T))
            d=sample(T+5000)
            await a.notify(d,journal,session,'fake',candles(T))
            self.assertTrue(d['failure'])
            self.assertEqual(len(session.messages),1)
    async def test_concurrent(self):
        class LostRace(MockStore):
            async def eval(self,*args):return 0
        session=Session()
        with patch.object(a.time,'time',return_value=T/1000+5):
            with self.assertRaises(ValueError):
                await a.notify(sample(T+5000),SimpleNamespace(remote=LostRace()),session,'fake',candles(T))
            self.assertFalse(session.messages)
