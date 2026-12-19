from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paper48 as w
from unittest.mock import patch

def bars(start,count=12):
    result={}
    for tf in ('15m','1h','4h'):
        step=w.TF_MS[tf]
        result[tf]=[dict(t=t,T=t+step-1,o=50000,c=50000,h=50010,l=49990,v=10,s='BTC',i=tf)
                    for t in range(start//step*step-200*step,start+count*w.Q,step)]
    return result

def signal(sign):
    return {},[(dict(side='LONG' if sign==1 else 'SHORT',reason='test',confirm='hour',
                     active=True,level=50000-sign*10,stop=50000-sign*100),
                dict(checks=[True]*7,label='test',eligible=True,early=False,stop=50000-sign*200,targets=[50000+sign*500]))]

class PaperTests(unittest.TestCase):
    def test_alignment(self):
        src=bars(w.START)
        x=src['15m'][:200]
        self.assertEqual(len(w.validated(x,'15m',w.START-200*w.Q,w.START)),200)
        for v in [x[:-1],x+[x[0]],x[1:]+[dict(x[0],s='ETH')]]:
            with self.assertRaises(ValueError):w.validated(v,'15m',w.START-200*w.Q,w.START)
        src['1h'].pop(12)
        with self.assertRaises(ValueError):w.simulate(src,w.START,{})
    def test_no_future_and_no_overlap(self):
        src=bars(w.START)
        with patch.object(w,'decide',return_value=signal(1)):
            a=w.simulate(src,w.START,{})[2]
            src['15m'][200].update(h=52000,l=46000)
            self.assertEqual(a,w.simulate(src,w.START,{})[2])
            rows,trades,pos,s=w.simulate(src,w.START+2*w.Q,{})
            self.assertEqual(len(trades),1)
            self.assertIsNone(pos)
            self.assertEqual(trades[0]['reason'],'SL prioritaire')
            self.assertEqual(rows[-1]['action'],'PAUSE')
            self.assertTrue(9990<=s['balance']<9990.01)
    def test_funding_and_end(self):
        for sign in (-1,1):
            with patch.object(w,'decide',return_value=signal(sign)):
                src=bars(w.START)
                end=w.START+w.H
                with self.assertRaises(ValueError):w.simulate(src,end,{},end=end)
                rows,trades,pos,s=w.simulate(src,end,{end:.0001},end=end)
                self.assertIsNone(pos)
                self.assertTrue(s['complete'])
                x=trades[0]
                self.assertAlmostEqual(x['funding'],x['qty']*5*sign)
                self.assertEqual(x['reason'],'fin 48 h')
                self.assertAlmostEqual(s['balance'],10000+x['gross']-x['fees']-x['funding'])
                self.assertLessEqual(x['notional'],5000)
    def test_loss_cap_gap(self):
        with patch.object(w,'decide',return_value=signal(-1)):
            src=bars(w.START)
            for i in [201,207]:src['15m'][i].update(h=50400,o=50300)
            rows,trades,pos,s=w.simulate(src,w.START+11*w.Q,{w.START+w.H:0,w.START+2*w.H:0})
            self.assertTrue(trades[0]['exit']>50300)
            self.assertEqual(rows[-1]['action'],'LIMITE')
    def test_rates(self):
        r=dict(coin='BTC',time=w.START+76,fundingRate='-0.00002')
        self.assertEqual(w.rates_from([r]),{w.START:-.00002})
        with self.assertRaises(ValueError):w.rates_from([r,r])
        with self.assertRaises(ValueError):w.rates_from([dict(r,fundingRate='nan')])
if __name__=='__main__':unittest.main()
