import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import lab,lab_live,lab_history
from unittest.mock import patch
import paper48 as w

class LabTests(unittest.TestCase):
    def test_strict(self):
        self.assertIsNone(lab.gate('B',1,dict(checks=[1,1,0]),{}))
        self.assertTrue(lab.gate('B',1,dict(checks=[1,1,1]),{}))
    def test_gates(self):
        info=dict(buy=.52,hourly=.00002,sweep_high=False,sweep_low=False)
        self.assertTrue(lab.gate('D',1,{},info))
        self.assertFalse(lab.gate('D',-1,{},info))
        for bad in [{},dict(info,hourly=.0002),dict(info,sweep_high=True),dict(info,buy=.51)]:
            self.assertIsNone(lab.gate('D',1,{},bad))
        self.assertTrue(lab.gate('D',-1,{},dict(info,buy=.45)))
    def test_missing_data(self):
        self.assertFalse(lab_live.flow([1,1],dict(v=3),{'open_interest':4}))
        self.assertFalse(lab_live.flow([1,1],dict(v=2),None))
        self.assertEqual(lab_live.flow([3,1],dict(v=4),dict(open_interest=4,funding_rate=0))['buy'],.25)
    def test_calendar(self):
        e=lab_live.calendar('BEGIN:VEVENT\nSUMMARY:Employment Situation\nDTSTART;TZID=America/New_York:20270108T083000\nEND:VEVENT',w.START/1000)
        self.assertEqual(e[0],['2027-01-08T14:30+01:00','Emploi US'])
    def test_variants(self):
        start=w.START
        data={}
        for tf in ('15m','1h','4h'):
            step=w.TF_MS[tf]
            data[tf]=[dict(t=t,T=t+step-1,o=50000,c=50000,h=50010,l=49990,v=10,s='BTC',i=tf)
                    for t in range(start//step*step-200*step,start+12*w.Q,step)]
        data['15m'][200].update(h=50400,c=50350)
        data['15m'][201].update(o=50350,h=50350,l=50000)
        s=dict(side='LONG',reason='test',confirm='hour',active=True,level=49990,stop=49900)
        p=dict(checks=[True]*7,label='test',eligible=True,early=False,stop=49800,targets=[50500,50800])
        with patch.object(w,'decide',return_value=({},[(s,p)])):
            args=(data,start+2*w.Q,{},start,start+8*w.Q)
            out=lab.compare(*args,{})
            self.assertEqual(out['A'],w.simulate(*args))
            self.assertIsNone(out['D'][2])
            self.assertEqual(out['C'][1][0]['reason'],'SL')
            self.assertGreater(out['C'][1][0]['sl'],50000)
            self.assertEqual(out['B'][2]['sl'],49800)
            self.assertTrue(lab.compare(*args,{start:dict(buy=.55,hourly=0)})['D'][2])
    def test_metrics(self):
        m=lab.metrics([dict(net=x,fees=1,funding=0,slip_cost=1) for x in (10,-5)],[10010,10005])
        self.assertEqual((m['net'],m['gain_loss'],m['drawdown'],m['win_pct']),(5,2,5,50))
    def test_binance(self):
        t=lab_history.month(6)
        bars=[dict(t=t+i*w.Q,T=t+(i+1)*w.Q-1,o=100,c=100+i,h=110,l=90,v=1) for i in range(4)]
        self.assertEqual(lab_history.aggregate(bars,4,'1h')[0]['c'],103)
        with self.assertRaises(ValueError):lab_history.aggregate(bars[:3],4,'1h')
if __name__=='__main__':unittest.main()
