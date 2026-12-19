import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import short_watch as w
import desk
class DeskChecks(unittest.TestCase):
 def test_sequences(self):
    rows=[dict(t=i,T=i+1,c=100+i%7,l=98,h=110,v=50) for i in range(200)]
    bars={x:rows for x in ('5m','15m','1h','4h')}
    stats={x:w.indicators(rows) for x in bars}
    sides=[w.assess(bars,103,stats,b) for b in (True,False)]
    cache={}
    panel=desk.panel(bars,stats,sides,102,103,cache,w.indicators)
    for k,v in panel['series'].items():
        self.assertEqual(len(v),72)
        self.assertEqual(v[-1][1:3],[stats[k]['k'],stats[k]['d']])
    self.assertEqual(panel,desk.panel(bars,stats,sides,102,103,cache,None))
    self.assertFalse(any(s['active'] for s in sides))
 def test_net_direction(self):
    def bar(lo,hi,c):return dict(t=0,T=299999,l=lo+900,h=hi+900,c=c+900)
    m=[bar(100,105,103)]*24+[bar(98,102,99),bar(98,101,99)]
    base={'15m':m,'1h':[bar(96,100,98),bar(100,103,101),bar(90,99,95),bar(99,101,100),bar(96,99,98)],'5m':[m[-1]],'4h':m}
    for side in (-1,1):
        bars=base if side==-1 else {tf:[dict(b,h=2000-b['l'],l=2000-b['h'],c=2000-b['c']) for b in rows] for tf,rows in base.items()}
        s=w.assess(bars,1000+side,{'1h':{'hist':side,'previous':0}},side==1)
        self.assertTrue(s['active'])
        self.assertLess(s['net_stop'],0)
        self.assertGreater(s['net_target'],0)
        entry=s['price']*(1+side*.0002)
        for key,x in [('net_stop',s['stop']),('net_target',s['levels'][0])]:
            exit_price=x*(1-side*.0002)
            self.assertAlmostEqual(s[key],10000/entry*(side*(exit_price-entry)-.00045*(entry+exit_price)),delta=.0051)
 def test_rss(self):
    doc=b'<rss><channel><item><title>Bitcoin</title><link>https://coindesk.com/news</link><pubDate>Sat, 19 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
    ts=desk.parsedate_to_datetime('Sat, 19 Dec 2026 10:00:00 GMT').timestamp()
    self.assertEqual(len(desk.parse(doc,'coindesk.com',ts)),1)
    for other in (ts-1,ts+73*3600):self.assertFalse(desk.parse(doc,'coindesk.com',other))
    self.assertFalse(desk.parse(doc,'fake.com',ts))
    with self.assertRaises(ValueError):desk.parse(b'<!DOCTYPE test>'+doc,'coindesk.com',ts)

class WatchlistChecks(unittest.IsolatedAsyncioTestCase):
    async def test_quota_and_stale(self):
        import time,sqlite3,focus
        from radar_store import Journal
        db=sqlite3.connect(':memory:')
        j=Journal(db)
        self.assertTrue(await focus.reserve(j,'2026-12-19',100000))
        self.assertFalse(await focus.reserve(j,'2026-12-19',140000))
        self.assertFalse(await focus.reserve(j,'2026-12-20',100001))
        self.assertTrue(await focus.reserve(j,'2026-12-20',140000))
        db.close()

    async def test_preview_and_targets(self):
        import focus
        bars={'15m':[dict(c=100,h=101,l=99,v=1)]*25+[dict(c=102,h=103,l=99,v=2)]}
        stats={'15m':dict(rvol=1.3,k=90,d=80),'1h':dict(atr=3),'4h':dict(close=102,ema20=100)}
        s=dict(active=False,confirm='ok',side='LONG')
        self.assertTrue(focus.profile(bars,stats,s,102)['early'])
        self.assertFalse(focus.profile(bars,stats,dict(s,confirm=None),102)['early'])
        self.assertFalse(focus.profile(bars,stats,s,107)['early'])
        for sign in (-1,1):
            p=focus.profile(bars,stats,dict(s,side='LONG' if sign==1 else 'SHORT',active=True,stop=102-2*sign,reason='test',note='test'),102)
            self.assertFalse(p['early'])
            self.assertEqual(p['stop'],102-3*sign)
            def value(t):
                x=t*(1-sign*.0002)
                e=102*(1+sign*.0002)
                return sign*(x-e)-.00045*(x+e)
            for x,r in zip(p['targets'],[1.5,2.5]):
                self.assertAlmostEqual(value(x),-r*value(p['stop']))
if __name__=='__main__':unittest.main()
