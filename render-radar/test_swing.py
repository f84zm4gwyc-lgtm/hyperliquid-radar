import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import desk,short_watch

class Swing(unittest.TestCase):
    def setUp(self):
        step=desk.EIGHT//2
        self.rows=[dict(t=i*step,T=(i+1)*step-1,o=100,h=102,l=98,c=100,v=1) for i in range(200)]
    def snap(self):
        return desk.swing_snapshot(self.rows,short_watch.indicators)
    def test_alignment(self):
        self.assertEqual(self.snap()['distance'],6)
        self.assertEqual(self.snap()['series'][-1][7],2)
        self.rows=self.rows[1:]
        self.rows.append(dict(self.rows[-1],t=100*desk.EIGHT,T=100*desk.EIGHT+desk.EIGHT//2-1,l=80,c=101))
        self.assertIsNone(self.snap()['side'])
        self.assertEqual(self.snap()['at'],100*desk.EIGHT)
        self.rows.pop(100)
        self.assertIsNone(self.snap())
    def test_rejections(self):
        last=self.rows[-1]
        last.update(l=97,c=101)
        self.assertEqual(self.snap()['side'],'LONG')
        last.update(c=100)
        self.assertIsNone(self.snap()['side'])
        last.update(l=99,h=103,c=99)
        self.assertEqual(self.snap()['side'],'SHORT')
        last.update(c=97,l=96,h=102)
        self.assertIsNone(self.snap()['side'])
    def test_review(self):
        for b in self.rows: b.update(o=100,h=101,l=99,c=100)
        self.assertEqual(self.snap()['review']['net'],0)
        self.rows[-3].update(l=97,c=101)
        self.assertEqual(self.snap()['review']['active'],'LONG')
        self.rows[-1].update(l=80)
        r=self.snap()['review']
        self.assertEqual(len(r['trades']),1)
        self.assertTrue(r['blocked'])
        self.assertAlmostEqual(r['dd'],-r['net'])
        self.rows[-3].update(l=99,h=103,c=99)
        self.rows[-1].update(h=130,l=98)
        r=self.snap()['review']
        self.assertEqual(r['trades'][0]['side'],'SHORT')
        self.assertLess(r['net'],0)
        self.assertGreaterEqual(r['net'],-25)
