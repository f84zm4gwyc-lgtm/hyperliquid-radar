import unittest,lab,parallele as p
from unittest.mock import patch
class TestEF(unittest.TestCase):
    def test_compare(self):
        start=p.START
        data={}
        for tf in ('15m','1h','4h'):
            step=lab.TF_MS[tf]
            data[tf]=[dict(t=t,T=t+step-1,o=50000,c=50000,h=50010,l=49990,v=10,s='BTC',i=tf) for t in range(start//step*step-200*step,start+12*p.Q,step)]
        data['15m'][200].update(h=50400,c=50350)
        data['15m'][201].update(o=50350,h=50350,l=50000)
        s=dict(side='LONG',reason='test',confirm='hour',active=True,level=49990,stop=49900)
        plan=dict(checks=[True]*7,label='test',eligible=True,early=False,stop=49800,targets=[50500,50800])
        old=lab.trail
        with patch.object(lab.ref,'decide',return_value=({},[(s,plan)])):
            out=p.simulate(data,start+2*p.Q,{start+2*p.Q:0},start,start+8*p.Q)
            self.assertEqual(len(out),4)
            for bp in (2,5):
                self.assertEqual(out['E',bp][3]['sl'],49800)
                self.assertEqual(out['E',bp][3]['tp'],50800)
                self.assertEqual(out['F',bp][2][0]['reason'],'SL')
            self.assertIs(lab.trail,old)
    def test_short(self):
        x=dict(sign=-1,entry=100,risk=10,qty=1,sl=110,moves=[])
        p.lock(x,dict(c=91),p.START)
        self.assertEqual(x['sl'],110)
        p.lock(x,dict(c=90),p.START)
        self.assertEqual(x['sl'],100)
