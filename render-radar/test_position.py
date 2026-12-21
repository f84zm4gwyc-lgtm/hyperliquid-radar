import unittest
from datetime import datetime
import position as p
import macro_context as m


class Observation(unittest.TestCase):
    def setUp(self):
        self.bars = {'15m':[dict(h=110, l=90, c=100) for _ in range(26)]}
        self.stats = {k:dict(close=100, ema20=99, ema50=98, atr=15) for k in ('15m','1h','4h')}
        self.monitor = p.Monitor()

    def sample(self, i, lag=25):
        d = dict(closes={'15m':i*p.Q},checked=i*900+lag,stats=self.stats,sides=[])
        self.monitor.observe(d,self.bars)
        return d['observation']

    def test_traps(self):
        first = self.bars['15m'][-2]
        first['c'] = 111
        self.assertEqual(self.sample(1)['trap'],'hausse')
        first['c'] = 89
        self.assertEqual(self.sample(2)['trap'],'baisse')
        self.bars['15m'][-1]['c'] = 88
        self.assertIsNone(self.sample(3)['trap'])

    def test_regimes(self):
        self.assertEqual(self.sample(1)['regime'],'Hausse alignée')
        self.stats['4h']['close'] = 80
        self.assertEqual(self.sample(2)['regime'],'Mixte ou latéral')
        for k in ('4h','1h'):
            self.stats[k].update(close=96,ema20=97)
        self.assertEqual(self.sample(3)['regime'],'Baisse alignée')
        self.stats['15m']['atr'] = 10
        self.assertEqual(self.sample(4)['regime'],'Volatilité élevée')

    def test_delays(self):
        self.assertIsNone(self.sample(1)['gap'])
        self.assertEqual(self.sample(1,250)['lag'],25)
        self.assertEqual(self.sample(3,180)['gap'],1)
        self.assertEqual(self.sample(4)['gap'],0)

    def test_outcome(self):
        self.bars['15m'][-2]['c'] = 111
        self.sample(1)
        self.bars['15m'][-2]['c'] = 100
        with self.assertLogs('observation',level='INFO') as logs:
            for i in range(2,6):self.sample(i)
        self.assertEqual(sum('OUTCOME' in x for x in logs.output),1)

    def test_no_outcome_on_gap_or_late(self):
        self.bars['15m'][-2]['c'] = 111
        with self.assertLogs('observation',level='INFO') as logs:
            self.sample(1)
            self.sample(3,180)
            self.bars['15m'][-2]['c'] = 100
            for i in range(4,8):self.sample(i)
        self.assertFalse(any('OUTCOME' in x for x in logs.output))

    def test_flow(self):
        self.sample(1)
        with self.assertLogs('observation',level='INFO') as logs:
            for t in (0,p.Q,p.Q):
                self.monitor.flow(dict(asof=t,buy=.4,delta=.1,hourly=0))
        self.assertEqual(len(logs.output),1)

    def test_ical(self):
        text = b'BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Consumer Price\r\n  Index\r\nDTSTART;TZID=America/New_York:20270319T083000\r\nEND:VEVENT\r\nEND:VCALENDAR'
        row, = m.ical(text)
        self.assertEqual(datetime.fromtimestamp(row['at'],m.PARIS).hour,13)
        for bad in (text[:-5],text.replace(b'SUMMARY:',b'STATUS:CANCELLED\nSUMMARY:'),b'403'):
            with self.assertRaises(ValueError):m.ical(bad)


class Restart(unittest.IsolatedAsyncioTestCase):
    async def test_gap_and_replay(self):
        class Store:
            db={}
            def pipeline(self,transaction):return self
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def set(self,k,v,ex,nx):
                assert nx and ex==172800
                self.db.setdefault(k,v)
            def mget(self,keys):self.keys=keys
            async def execute(self):return True,[self.db.get(k) for k in self.keys]
        store=Store()
        for i,lag in [(101,30),(103,150),(103,350)]:
            monitor=p.Monitor()
            monitor.previous=i*p.Q
            monitor.record=dict(lag=lag)
            await monitor.coverage(store)
        self.assertEqual(monitor.record,dict(lag=350,first=150,span=3,missing=1,late=1))
