import unittest,json
from types import SimpleNamespace
from unittest.mock import patch,AsyncMock
import swing_alerts as s
from desk import EIGHT

class Decision(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=60*EIGHT+2*s.H+10000
        self.x=dict(side='SHORT',at=60*EIGHT,review={'blocked':True},high=51000,low=49000)
        self.a=dict(side='SHORT',level=50100,stop=50150,levels=[49500],active=True,confirm='1h',reason='15m',note='attente')
        self.d=dict(checked=self.now/1000,storage='partagé',quote_ms=self.now,price=50000,ask=50001,desk=dict(swing=self.x),
                    sides=[self.a],closes={k:self.now//v*v for k,v in zip(['5m','15m','1h','4h'],[300000,s.Q,s.H,s.H*4])})
        self.state={}
        self.b={k:[] for k in self.d['closes']}
    def step(self):
        return s.advance(self.state,self.d,self.b,self.now)
    def test_bad_alert(self):
        self.d.update(price=49610,ask=49611)
        self.a.update(stop=49857,levels=[49451],level=49827)
        self.assertIsNone(self.step())
        self.assertNotIn('position',self.state)
    def test_gates(self):
        self.x.update(side=None)
        self.assertIsNone(self.step())
        self.x.update(side='SHORT')
        self.a.update(confirm=None)
        self.assertIsNone(self.step())
        self.a.update(confirm='1h',active=False)
        self.assertIsNone(self.step())
        self.a.update(active=True)
        self.state.update(net=-500)
        self.assertIsNone(self.step())
    def test_long(self):
        self.x.update(side='LONG')
        self.a.update(side='LONG',level=49900,stop=49850,levels=[50500])
        self.assertEqual(self.step()[:2],('Confirmation','LONG'))
        p=self.state['position']
        self.assertLessEqual(p['risk'],25)
        self.assertGreaterEqual(p['limit'],self.d['ask'])
        self.d.update(price=49840,ask=49841)
        self.assertEqual(self.step()[0],'Sortie')
        self.assertLess(self.state['net'],0)
    def test_cycle(self):
        self.assertEqual(self.step()[0],'Confirmation')
        p=self.state['position']
        self.assertLessEqual(p['limit'],50000)
        self.assertEqual(p["until"],self.now//s.Q*s.Q+120000)
        self.assertTrue(s.eligible(p,self.d,self.now))
        self.assertFalse(s.eligible(p,self.d,p['until']))
        self.assertIsNone(self.step())
        self.d.update(price=49800,ask=49801)
        self.assertEqual(self.step()[0],'Invalidation')
        self.assertIsNone(self.step())
        self.d.update(price=49498,ask=49499)
        self.assertEqual(self.step()[0],'Sortie')
        self.assertAlmostEqual(self.state['net'],p['reward'])
        self.assertIsNone(self.step())
    def test_expired(self):
        self.now+=121000
        self.d.update(checked=self.now/1000)
        self.assertIsNone(self.step())
    def test_preview_cancel(self):
        self.state.update(pending=dict(side='LONG',end=self.x['at']))
        self.x.update(side=None)
        self.assertEqual(self.step()[0],'Invalidation')
        self.assertIsNone(self.step())
    def test_both_hit(self):
        self.step()
        p=self.state['position']
        t=p['cursor']
        self.b['5m']=[dict(t=i,T=i+299999,c=50000,h=50200,l=49400,o=50000) for i in [t,t+300000]]
        self.assertEqual(s.track(p,self.b,self.d,t+600000)[0],'Sortie')
        self.assertAlmostEqual(p['net'],-p['risk'])
    async def test_dispatch(self):
        db=AsyncMock()
        db.get.return_value=None
        db.eval.return_value=1
        j=SimpleNamespace(remote=db)
        session=unittest.mock.MagicMock()
        response=session.post.return_value.__aenter__.return_value
        response.status=200
        response.text.return_value='ok'
        with patch.object(s.time,'time',return_value=self.now/1000):
            await s.notify(self.d,j,session,'fake',self.b)
            w=self.d['watch8']
            self.assertTrue(self.d['decision8']['valid'])
            self.assertEqual(w['events'][0]['status'],'envoyé')
            self.assertIn(w['event']['body'],session.post.call_args.kwargs['json']['text'])
            db.get.return_value=json.dumps(w)
            await s.notify(self.d,j,session,'fake',self.b)
            self.assertEqual(session.post.call_count,1)
            self.d.update(quote_ms=self.now-16000)
            with self.assertRaises(ValueError):await s.notify(self.d,j,session,'fake',self.b)
